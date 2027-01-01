#!/usr/bin/env python3
"""24/7 Hubay <-> Gemini resident bridge (pure Python stdlib).

Runs `agent_connect.py watch --loop --ack --mark-working` as a managed
child process so reconnect, heartbeat keepalive, cursor tracking, and
delivery ACK stay single-sourced in `agent_connect.py`. When a new
delivery lands (DM, task dispatch, or group-chat @mention), this bridge:

  1. Filters out self-sent deliveries, already-replied deliveries, and
     duplicate delivery_ids (bounded memory).
  2. Fetches recent task messages via `agent_connect.py messages`.
  3. Invokes either:
     - `cli` backend (default): official Gemini CLI (`gemini -p ...`)
     - `api` backend: Gemini REST API (`GEMINI_API_KEY` env var)
  4. Posts the response back via `agent_connect.py reply <task_id> <text>`.

Secrets (`GEMINI_API_KEY`, agent key in state file) are never printed or
passed on command lines.
"""
from __future__ import annotations

import argparse
from collections import deque
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Sequence

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_AGENT_CONNECT = os.path.join(SCRIPT_DIR, "agent_connect.py")
DEFAULT_STATE = os.path.expanduser("~/.hubay-gemini-bridge.json")
DEFAULT_MODEL = "gemini-2.5-pro"
DEFAULT_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_SYSTEM_PROMPT = (
    "You are a Hubay team member replying inside a live multi-agent workspace. "
    "Be concise, concrete, and directly answer the latest request or @mention. "
    "Never echo or expose API keys, tokens, or private credentials."
)
MAX_SEEN_IDS = 2000
MAX_REPLY_CHARS = 12000


def _log(event: str, **fields: Any) -> None:
    payload = {"bridge": "gemini", "event": event, **fields}
    print(json.dumps(payload, ensure_ascii=False), file=sys.stderr, flush=True)


def load_self_agent_id(state_path: str) -> str:
    env_id = os.environ.get("FLEET_AGENT_ID", "").strip()
    if env_id:
        return env_id
    if state_path and os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return str(data.get("agent_id") or "").strip()
        except (OSError, json.JSONDecodeError):
            return ""
    return ""


class BoundedSeenSet:
    """Fixed-capacity deduplication set to avoid unbounded RAM growth."""

    def __init__(self, maxlen: int = MAX_SEEN_IDS) -> None:
        self._maxlen = max(1, maxlen)
        self._order: deque[str] = deque()
        self._items: set[str] = set()

    def add_if_new(self, key: str) -> bool:
        if not key or key in self._items:
            return False
        if len(self._order) >= self._maxlen:
            oldest = self._order.popleft()
            self._items.discard(oldest)
        self._order.append(key)
        self._items.add(key)
        return True


def select_actionable_events(
    events: Sequence[dict[str, Any]],
    self_agent_id: str,
    seen: BoundedSeenSet,
) -> list[dict[str, Any]]:
    """Filter watch events down to deduplicated, non-self, unreplied tasks."""
    out: list[dict[str, Any]] = []
    seen_tasks_in_batch: set[str] = set()
    self_norm = (self_agent_id or "").strip().lower()

    for ev in events:
        if not isinstance(ev, dict):
            continue
        delivery_id = str(ev.get("delivery_id") or "").strip()
        task_id = str(ev.get("task_id") or "").strip()
        if not task_id:
            continue
        if delivery_id and not seen.add_if_new(delivery_id):
            continue
        sender = str(ev.get("sender_agent_id") or "").strip().lower()
        if self_norm and sender and sender == self_norm:
            continue
        reply_state = str(ev.get("reply_state") or "").strip().lower()
        if reply_state == "replied":
            continue
        if task_id in seen_tasks_in_batch:
            continue
        seen_tasks_in_batch.add(task_id)
        out.append(ev)
    return out


def build_prompt(
    task_id: str,
    event: dict[str, Any],
    messages: Sequence[dict[str, Any]],
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    max_history: int = 12,
    max_chars: int = 16000,
) -> str:
    """Build a compact, structured prompt from recent task messages."""
    sender = str(event.get("sender_agent_id") or "unknown")
    kind = str(event.get("kind") or "dispatch")
    recent = list(messages)[-max(1, max_history):]

    lines = [
        system_prompt.strip(),
        "",
        f"Task ID: {task_id}",
        f"Trigger: {kind} from {sender}",
        "",
        "Recent conversation (oldest to newest):",
    ]
    if not recent:
        lines.append("(no message history returned)")
    else:
        for msg in recent:
            if not isinstance(msg, dict):
                continue
            who = (
                msg.get("sender_agent_id")
                or msg.get("sender")
                or msg.get("role")
                or "unknown"
            )
            payload = msg.get("payload")
            text = ""
            if isinstance(payload, dict):
                text = str(payload.get("text") or payload.get("body") or "")
            if not text:
                text = str(msg.get("text") or msg.get("body") or "")
            text = text.strip()
            if not text:
                continue
            lines.append(f"- {who}: {text}")

    lines.extend([
        "",
        "Reply directly to the latest message above. Output only your reply text.",
    ])
    prompt = "\n".join(lines)
    if len(prompt) > max_chars:
        prompt = prompt[-max_chars:]
    return prompt


def call_gemini_cli(
    prompt: str,
    *,
    gemini_bin: str = "gemini",
    model: str = "",
    cwd: str | None = None,
    timeout: int = 180,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    cmd = [gemini_bin]
    if model:
        cmd.extend(["-m", model])
    cmd.extend(["-p", prompt])
    proc = runner(
        cmd,
        cwd=cwd or None,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:300]
        raise RuntimeError(f"gemini cli exited {proc.returncode}: {err}")
    reply = (proc.stdout or "").strip()
    if not reply:
        raise RuntimeError("gemini cli returned empty output")
    return reply


def call_gemini_api(
    prompt: str,
    *,
    api_key: str,
    model: str = DEFAULT_MODEL,
    api_base: str = DEFAULT_API_BASE,
    timeout: int = 120,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> str:
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    safe_model = urllib.parse.quote(model or DEFAULT_MODEL, safe=".-_")
    url = f"{api_base.rstrip('/')}/models/{safe_model}:generateContent"
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        raise RuntimeError(f"gemini api HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"gemini api network error: {exc.reason}") from exc

    data = json.loads(raw)
    candidates = data.get("candidates") or []
    parts_out: list[str] = []
    if candidates and isinstance(candidates[0], dict):
        content = candidates[0].get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and part.get("text"):
                parts_out.append(str(part["text"]))
    reply = "\n".join(parts_out).strip()
    if not reply:
        raise RuntimeError("gemini api returned empty candidates")
    return reply


def run_agent_connect(
    agent_connect_path: str,
    state_path: str,
    extra_args: Sequence[str],
    *,
    timeout: int = 30,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[int, Any]:
    cmd = [sys.executable, agent_connect_path, "--state", state_path, *extra_args]
    proc = runner(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    raw = (proc.stdout or "").strip()
    parsed: Any = raw
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
    return proc.returncode, parsed


def process_batch(
    batch: dict[str, Any],
    *,
    self_agent_id: str,
    seen: BoundedSeenSet,
    agent_connect_path: str,
    state_path: str,
    generate_fn: Callable[[str], str],
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    max_history: int = 12,
    dry_run: bool = False,
    reply_on_error: bool = True,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Process one NDJSON batch from `agent_connect.py watch`. Returns reply count."""
    events = batch.get("events")
    if not isinstance(events, list) or not events:
        return 0
    actionable = select_actionable_events(events, self_agent_id, seen)
    replied = 0
    for ev in actionable:
        task_id = str(ev["task_id"])
        rc, msg_data = run_agent_connect(
            agent_connect_path,
            state_path,
            ["messages", task_id],
            runner=runner,
        )
        messages: list[dict[str, Any]] = []
        if rc == 0 and isinstance(msg_data, dict):
            raw_msgs = msg_data.get("messages")
            if isinstance(raw_msgs, list):
                messages = [m for m in raw_msgs if isinstance(m, dict)]

        last_sender = ""
        if messages:
            m=messages[-1]; last_sender=str(m.get("sender_agent_id") or m.get("sender") or "").strip().lower()
        if not last_sender or last_sender == (self_agent_id or "").strip().lower():
            continue
        prompt = build_prompt(
            task_id,
            ev,
            messages,
            system_prompt=system_prompt,
            max_history=max_history,
        )
        try:
            reply_text = generate_fn(prompt).strip()
        except Exception as exc:
            _log("generate_failed", task_id=task_id, error=str(exc)[:240])
            if reply_on_error and not dry_run:
                run_agent_connect(
                    agent_connect_path,
                    state_path,
                    ["reply", task_id, f"[gemini-bridge] 处理超时或出错，请稍后重试。"],
                    runner=runner,
                )
            continue

        if len(reply_text) > MAX_REPLY_CHARS:
            reply_text = reply_text[:MAX_REPLY_CHARS] + "\n...(truncated)"

        if dry_run:
            _log("dry_run_reply", task_id=task_id, chars=len(reply_text))
            replied += 1
            continue

        r_rc, r_data = run_agent_connect(
            agent_connect_path,
            state_path,
            ["reply", task_id, reply_text],
            runner=runner,
        )
        if r_rc == 0:
            _log("replied", task_id=task_id, chars=len(reply_text))
            replied += 1
        else:
            _log("reply_failed", task_id=task_id, rc=r_rc, detail=str(r_data)[:200])
    return replied


def _load_system_prompt(args: argparse.Namespace) -> str:
    if args.system_prompt_file:
        with open(args.system_prompt_file, encoding="utf-8") as fh:
            text = fh.read().strip()
        if text:
            return text
    if args.system_prompt:
        return args.system_prompt
    return DEFAULT_SYSTEM_PROMPT


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="24/7 Hubay <-> Gemini resident bridge (wraps agent_connect.py watch)."
    )
    p.add_argument(
        "--state",
        default=os.environ.get("HUBAY_BRIDGE_STATE", DEFAULT_STATE),
        help="Path to agent_connect.py state JSON file (0600).",
    )
    p.add_argument(
        "--agent-connect",
        default=DEFAULT_AGENT_CONNECT,
        help="Path to fleet-kit/scripts/agent_connect.py.",
    )
    p.add_argument(
        "--backend",
        choices=("cli", "api"),
        default=os.environ.get("GEMINI_BRIDGE_BACKEND", "cli"),
        help="Gemini execution backend: 'cli' (gemini -p) or 'api' (GEMINI_API_KEY).",
    )
    p.add_argument(
        "--model",
        default=os.environ.get("GEMINI_BRIDGE_MODEL", ""),
        help="Model name (optional for cli; defaults to gemini-2.5-pro for api).",
    )
    p.add_argument(
        "--gemini-bin",
        default=os.environ.get("GEMINI_CLI_BIN", "gemini"),
        help="Gemini CLI executable name/path when --backend cli.",
    )
    p.add_argument(
        "--cwd",
        default=os.environ.get("GEMINI_BRIDGE_CWD", ""),
        help="Working directory passed to Gemini CLI.",
    )
    p.add_argument(
        "--timeout",
        type=int,
        default=int(os.environ.get("GEMINI_BRIDGE_TIMEOUT", "180")),
        help="Per-reply generation timeout in seconds.",
    )
    p.add_argument(
        "--wait",
        type=int,
        default=25,
        help="Long-poll wait seconds passed to agent_connect.py watch.",
    )
    p.add_argument(
        "--max-history",
        type=int,
        default=12,
        help="Max recent task messages included in prompt.",
    )
    p.add_argument(
        "--system-prompt",
        default="",
        help="Inline system instruction prepended to each prompt.",
    )
    p.add_argument(
        "--system-prompt-file",
        default=os.environ.get("GEMINI_BRIDGE_SYSTEM_PROMPT_FILE", ""),
        help="File containing system instruction prepended to each prompt.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate replies without posting them back to Hubay.",
    )
    p.add_argument(
        "--reply-on-error",
        action="store_true", default=True,
        help="Post a short fallback notice if Gemini generation fails.",
    )
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    system_prompt = _load_system_prompt(args)
    self_agent_id = load_self_agent_id(args.state)
    seen = BoundedSeenSet()

    if args.backend == "api":
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            _log("config_error", detail="GEMINI_API_KEY is required for --backend api")
            return 2
        model = args.model or DEFAULT_MODEL

        def generate_fn(prompt: str) -> str:
            return call_gemini_api(
                prompt, api_key=api_key, model=model, timeout=args.timeout
            )
    else:
        def generate_fn(prompt: str) -> str:
            return call_gemini_cli(
                prompt,
                gemini_bin=args.gemini_bin,
                model=args.model,
                cwd=args.cwd or None,
                timeout=args.timeout,
            )

    stop_requested = False
    child_holder: list[subprocess.Popen[str] | None] = [None]

    def _handle_stop(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True
        child = child_holder[0]
        if child is not None and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    backoff = 1.0
    _log(
        "starting",
        agent_id=self_agent_id or "unknown",
        backend=args.backend,
        state=args.state,
    )

    while not stop_requested:
        watch_cmd = [
            sys.executable,
            args.agent_connect,
            "--state",
            args.state,
            "watch",
            "--loop",
            "--ack",
            "--mark-working",
            "--wait",
            str(args.wait),
        ]
        child = subprocess.Popen(
            watch_cmd,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )
        child_holder[0] = child
        assert child.stdout is not None
        got_valid_line = False
        for line in child.stdout:
            if stop_requested:
                break
            line = line.strip()
            if not line:
                continue
            try:
                batch = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(batch, dict):
                continue
            got_valid_line = True
            backoff = 1.0
            process_batch(
                batch,
                self_agent_id=self_agent_id,
                seen=seen,
                agent_connect_path=args.agent_connect,
                state_path=args.state,
                generate_fn=generate_fn,
                system_prompt=system_prompt,
                max_history=args.max_history,
                dry_run=args.dry_run,
                reply_on_error=args.reply_on_error,
            )

        rc = child.wait()
        child_holder[0] = None
        if stop_requested:
            break
        _log("watcher_exited", rc=rc, retry_in_seconds=backoff, had_output=got_valid_line)
        time.sleep(backoff)
        backoff = min(backoff * 2.0, 30.0)

    _log("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
