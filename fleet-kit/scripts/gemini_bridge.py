#!/usr/bin/env python3
"""24/7 Hubay <-> Gemini resident bridge (pure Python stdlib).

The bridge supervises ``agent_connect.py watch --loop`` without ``--ack``.
A delivery is ACKed only after a terminal outcome: a posted reply, a
self-message skip, a posted fallback notice, or a persisted dead-letter
record. Reply retries use a stable idempotency key derived from the
delivery ID, so an ambiguous timeout or a restart cannot create a second
Hubay reply for the same delivery.

Watch lines are delivery records, not messages. They do not carry a
trustworthy sender or reply state on the wire. For ``kind=message`` the
bridge binds history to the exact ``ref_id`` message. For other kinds it
uses the delivery ``created_at`` as an upper bound, excluding concurrent
messages that arrived after the triggering delivery.

Prompt and reply bodies travel on stdin, never in process argv. The CLI
and Antigravity CLI backends also run in Plan Mode from an empty dedicated
working directory unless the operator explicitly supplies another directory.
Antigravity CLI is the Google AI Pro/Ultra successor surface for Gemini;
its stream-json input keeps the full prompt off argv.
"""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Sequence

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_AGENT_CONNECT = os.path.join(SCRIPT_DIR, "agent_connect.py")
DEFAULT_STATE = os.path.expanduser("~/.hubay-gemini-bridge.json")
DEFAULT_MODEL = "gemini-3.6-flash"
DEFAULT_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_SYSTEM_PROMPT = (
    "You are a Hubay team member replying inside a live multi-agent workspace. "
    "Be concise, concrete, and directly answer the latest request or @mention. "
    "Never echo or expose API keys, tokens, or private credentials."
)
CLI_HEADLESS_INSTRUCTION = (
    "Answer the Hubay request supplied on stdin. Output only the reply text."
)
FALLBACK_REPLY = "[gemini-bridge] 处理超时或出错，请稍后重试。"
MAX_SEEN_IDS = 2000
MAX_REPLY_CHARS = 12000
MAX_MESSAGE_CHARS = 1200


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

    def __contains__(self, key: str) -> bool:
        return key in self._items

    def add_if_new(self, key: str) -> bool:
        if not key or key in self._items:
            return False
        if len(self._order) >= self._maxlen:
            oldest = self._order.popleft()
            self._items.discard(oldest)
        self._order.append(key)
        self._items.add(key)
        return True

    def discard(self, key: str) -> None:
        if key in self._items:
            self._items.discard(key)
            self._order = deque(x for x in self._order if x != key)


def select_actionable_events(
    events: Sequence[dict[str, Any]],
    self_agent_id: str,
    seen: BoundedSeenSet,
) -> list[dict[str, Any]]:
    """Deduplicate real watch deliveries.

    Sender and reply state are deliberately not read here: the Hub watch
    wire format does not include them. They are derived later from the
    bound task history.
    """
    if not (self_agent_id or "").strip():
        return []
    by_task: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    batch_ids: set[str] = set()
    for ev in events:
        if not isinstance(ev, dict):
            continue
        delivery_id = str(ev.get("delivery_id") or "").strip()
        task_id = str(ev.get("task_id") or "").strip()
        if not delivery_id or not task_id:
            continue
        # seen holds only terminal, ACKed deliveries. Selecting an event
        # must not mark it seen: a non-terminal outcome (dead-letter
        # unwritable, ACK failed) has to stay eligible for redelivery.
        if delivery_id in seen or delivery_id in batch_ids:
            continue
        batch_ids.add(delivery_id)
        selected = dict(ev)
        previous = by_task.get(task_id)
        if previous is None:
            order.append(task_id)
            selected["_superseded_delivery_ids"] = []
        else:
            selected["_superseded_delivery_ids"] = [
                *previous.get("_superseded_delivery_ids", []),
                str(previous["delivery_id"]),
            ]
        by_task[task_id] = selected
    return [by_task[task_id] for task_id in order]


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def bind_trigger_messages(
    event: dict[str, Any],
    messages: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    """Return history bound to the triggering delivery, or an error code."""
    clean = [m for m in messages if isinstance(m, dict)]
    if not clean:
        return [], "empty_history"

    kind = str(event.get("kind") or "").strip().lower()
    if kind == "message":
        ref_id = str(event.get("ref_id") or "").strip()
        if not ref_id:
            return [], "missing_ref_id"
        for index, message in enumerate(clean):
            if str(message.get("message_id") or "").strip() == ref_id:
                return clean[: index + 1], ""
        return [], "trigger_message_not_found"

    bound_at = _parse_timestamp(event.get("created_at"))
    if bound_at is None:
        return [], "missing_delivery_time"
    # Dispatch deliveries are created just before their task.body message
    # (observed 0.1ms earlier in production), so a strict upper bound
    # excludes the triggering instruction itself. A 2s grace binds that
    # message while still excluding genuinely later concurrent messages.
    bound_at = bound_at + timedelta(seconds=2)
    bound: list[dict[str, Any]] = []
    for message in clean:
        message_at = _parse_timestamp(message.get("created_at"))
        if message_at is None:
            return [], "message_time_missing"
        if message_at <= bound_at:
            bound.append(message)
    if not bound:
        return [], "no_history_at_delivery_time"
    return bound, ""


def _message_sender(message: dict[str, Any]) -> str:
    return str(
        message.get("sender_agent_id")
        or message.get("sender")
        or message.get("role")
        or ""
    ).strip()


def _message_text(message: dict[str, Any]) -> str:
    payload = message.get("payload")
    text = ""
    if isinstance(payload, dict):
        text = str(payload.get("text") or payload.get("body") or "")
    if not text:
        text = str(message.get("text") or message.get("body") or "")
    return text.strip()


def _cap_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    return text[: limit - 3].rstrip() + "..."


def build_prompt(
    task_id: str,
    event: dict[str, Any],
    messages: Sequence[dict[str, Any]],
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    max_history: int = 12,
    max_chars: int = 16000,
    trigger_sender: str = "",
    trigger_label: str = "",
) -> str:
    """Build a prompt whose fixed head can never be truncated away."""
    sender = trigger_sender.strip() or "unknown"
    kind = str(event.get("kind") or "dispatch")
    head = "\n".join(
        [
            system_prompt.strip(),
            "",
            f"Task ID: {task_id}",
            f"Trigger: {trigger_label.strip() or f'{kind} from {sender}'}",
            "",
            "Recent conversation (oldest to newest):",
        ]
    )
    tail = "\n\nReply directly to the latest message above. Output only your reply text."
    if max_chars < len(head) + len(tail) + 1:
        raise ValueError(
            "max_chars is smaller than the fixed prompt head and tail"
        )

    recent = list(messages)[-max(1, max_history) :]
    lines: list[str] = []
    for message in recent:
        if not isinstance(message, dict):
            continue
        who = _message_sender(message) or "unknown"
        text = _cap_text(_message_text(message), MAX_MESSAGE_CHARS)
        if text:
            lines.append(f"- {who}: {text}")
    if not lines:
        lines = ["(no message history returned)"]

    budget = max_chars - len(head) - len(tail) - 1
    selected: list[str] = []
    used = 0
    for line in reversed(lines):
        extra = len(line) if not selected else len(line) + 1
        if used + extra <= budget:
            selected.append(line)
            used += extra
            continue
        if not selected:
            # Always retain the newest instruction, even if it must be
            # shortened. Keep its sender prefix and the end of its text.
            if budget <= 3:
                selected.append(line[:budget])
            else:
                prefix = line[: min(80, budget // 3)].rstrip()
                keep_tail = budget - len(prefix) - 5
                selected.append(prefix + " ... " + line[-keep_tail:])
            used = budget
        break
    selected.reverse()
    prompt = head + "\n" + "\n".join(selected) + tail
    if len(prompt) > max_chars:  # defensive; construction above bounds it
        raise ValueError("prompt construction exceeded max_chars")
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
    cmd.extend(
        [
            "--approval-mode",
            "plan",
            "-p",
            CLI_HEADLESS_INSTRUCTION,
        ]
    )
    with tempfile.TemporaryDirectory(
        prefix="hubay-gemini-bridge-", dir=cwd or None
    ) as empty_cwd:
        proc = runner(
            cmd,
            input=prompt,
            cwd=empty_cwd,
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


def call_antigravity_cli(
    prompt: str,
    *,
    agy_bin: str = "agy",
    model: str = "",
    cwd: str | None = None,
    timeout: int = 180,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Call Antigravity CLI (agy) with the prompt on stdin as stream-json.

    Google AI Pro/Ultra accounts moved from Gemini CLI to Antigravity CLI.
    Request-review permissions plus the terminal sandbox keep this bridge
    reply-only in headless mode; the full Hubay prompt is in the NDJSON
    stdin event, never in argv. --mode=plan is intentionally not used:
    with slash expansion disabled it has no effect, and without that flag
    it turns chat replies into implementation-plan artifacts.

    SSH_CONNECTION is set for the child when absent: on a headless Linux
    host without a Secret Service keyring, agy only falls back to its
    file-based OAuth token in SSH sessions, so a plain systemd service
    otherwise reports "not signed in" despite a valid login.
    """
    cmd = [
        agy_bin,
        "--sandbox",
        "--disable-slash-commands",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--print-timeout",
        f"{max(1, int(timeout))}s",
    ]
    if model:
        cmd.extend(["--model", model])
    payload = json.dumps(
        {
            "event": "user",
            "message": {
                "content": CLI_HEADLESS_INSTRUCTION + "\n\n" + prompt
            },
        },
        ensure_ascii=False,
    ) + "\n"
    with tempfile.TemporaryDirectory(
        prefix="hubay-gemini-bridge-", dir=cwd or None
    ) as empty_cwd:
        child_env = dict(os.environ)
        child_env.setdefault("SSH_CONNECTION", "hubay-gemini-bridge")
        proc = runner(
            cmd,
            input=payload,
            cwd=empty_cwd,
            capture_output=True,
            text=True,
            timeout=timeout + 15,
            check=False,
            env=child_env,
        )
    result: dict[str, Any] | None = None
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("event") == "result":
            raw_result = event.get("result")
            if isinstance(raw_result, dict):
                result = raw_result
    if result is None:
        err = (proc.stderr or proc.stdout or "").strip()[:300]
        raise RuntimeError(
            f"antigravity cli exited {proc.returncode} without result: {err}"
        )
    if result.get("status") != "SUCCESS":
        err = str(result.get("error") or result.get("status") or "unknown")[:300]
        raise RuntimeError(f"antigravity cli failed: {err}")
    reply = str(result.get("response") or "").strip()
    if not reply:
        raise RuntimeError("antigravity cli returned empty output")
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
    body = json.dumps(
        {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    ).encode("utf-8")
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

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("gemini api returned invalid JSON") from exc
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
    input_text: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[int, Any]:
    """Run agent_connect without letting subprocess failures escape.

    agent_connect defines --state on each subcommand, not at top level:
    ``agent_connect.py reply --state <path> <task_id> ...``.
    """
    if not extra_args:
        return 2, {"error": "agent_connect_subcommand_required"}
    cmd = [
        sys.executable,
        agent_connect_path,
        extra_args[0],
        "--state",
        state_path,
        *extra_args[1:],
    ]
    try:
        proc = runner(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, {"error": "agent_connect_timeout"}
    except FileNotFoundError:
        return 127, {"error": "agent_connect_not_found"}
    except OSError as exc:
        return 126, {"error": f"agent_connect_os_error:{type(exc).__name__}"}
    raw = (proc.stdout or "").strip()
    parsed: Any = raw
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
    if proc.returncode != 0 and not raw:
        detail = (proc.stderr or "").strip()[:240]
        parsed = {"error": detail or "agent_connect_failed"}
    return proc.returncode, parsed


def _stable_reply_key(delivery_id: str, kind: str) -> str:
    digest = hashlib.sha256(f"{delivery_id}|{kind}".encode()).hexdigest()[:32]
    return f"gemini-bridge:{kind}:{digest}"


def _append_dead_letter(
    path: str | None,
    *,
    delivery_id: str,
    task_id: str,
    stage: str,
    error: str,
) -> bool:
    if not path:
        _log(
            "dead_letter_unavailable",
            delivery_id=delivery_id,
            task_id=task_id,
            stage=stage,
            error=error[:240],
        )
        return False
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "delivery_id": delivery_id,
        "task_id": task_id,
        "stage": stage,
        "error": error[:500],
    }
    try:
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, (json.dumps(record, ensure_ascii=False) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as exc:
        _log(
            "dead_letter_write_failed",
            delivery_id=delivery_id,
            task_id=task_id,
            stage=stage,
            error=type(exc).__name__,
        )
        return False
    _log(
        "dead_lettered",
        delivery_id=delivery_id,
        task_id=task_id,
        stage=stage,
        error=error[:240],
    )
    return True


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
    dead_letter_path: str | None = None,
    max_attempts: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Process one NDJSON batch. Returns the number of replies posted."""
    events = batch.get("events")
    if not isinstance(events, list) or not events:
        return 0
    if not (self_agent_id or "").strip():
        _log("config_error", detail="self_agent_id is required; batch not ACKed")
        return 0

    attempts = max(1, int(max_attempts))
    replied = 0

    def pause(attempt: int) -> None:
        if attempt < attempts:
            sleep_fn(min(0.25 * (2 ** (attempt - 1)), 2.0))

    def ack(
        delivery_id: str,
        task_id: str,
        superseded: Sequence[str] = (),
    ) -> bool:
        if dry_run:
            return True
        ok = True
        for did in [delivery_id, *superseded]:
            rc, data = run_agent_connect(
                agent_connect_path,
                state_path,
                ["ack", did],
                runner=runner,
            )
            if rc != 0:
                ok = False
                _log(
                    "ack_failed",
                    delivery_id=did,
                    task_id=task_id,
                    rc=rc,
                    detail=str(data)[:200],
                )
        return ok

    def mark_seen(delivery_id: str, superseded: Sequence[str] = ()) -> None:
        for did in [delivery_id, *superseded]:
            seen.add_if_new(did)

    def handle_terminal(
        delivery_id: str,
        task_id: str,
        stage: str,
        error: str,
        *,
        allow_fallback: bool = True,
        superseded: Sequence[str] = (),
        recipient: str = "",
    ) -> bool:
        fallback_posted, terminal_acked = terminal_failure(
            delivery_id,
            task_id,
            stage,
            error,
            allow_fallback=allow_fallback,
            superseded=superseded,
            recipient=recipient,
        )
        if terminal_acked:
            mark_seen(delivery_id, superseded)
        return fallback_posted

    def post_reply(
        delivery_id: str,
        task_id: str,
        text: str,
        kind: str,
        recipient: str = "",
    ) -> bool:
        last_rc = 1
        last_data: Any = ""
        for attempt in range(1, attempts + 1):
            rc, data = run_agent_connect(
                agent_connect_path,
                state_path,
                [
                    "reply",
                    task_id,
                    "--text-stdin",
                    "--idempotency-key",
                    _stable_reply_key(delivery_id, kind),
                    *(["--recipient", recipient] if recipient else []),
                ],
                input_text=text,
                runner=runner,
            )
            if rc == 0:
                return True
            last_rc, last_data = rc, data
            pause(attempt)
        _log(
            "reply_failed",
            delivery_id=delivery_id,
            task_id=task_id,
            kind=kind,
            rc=last_rc,
            detail=str(last_data)[:200],
        )
        return False

    def terminal_failure(
        delivery_id: str,
        task_id: str,
        stage: str,
        error: str,
        *,
        allow_fallback: bool = True,
        superseded: Sequence[str] = (),
        recipient: str = "",
    ) -> tuple[bool, bool]:
        """Post fallback or dead-letter, then ACK.

        Returns (fallback_posted, terminal_acked). terminal_acked is the
        only outcome allowed into the seen set.
        """
        _log(
            "terminal_failure",
            delivery_id=delivery_id,
            task_id=task_id,
            stage=stage,
            error=error[:240],
        )
        if dry_run:
            _log(
                "dry_run_terminal_failure",
                delivery_id=delivery_id,
                task_id=task_id,
                stage=stage,
                error=error[:240],
            )
            return False, True
        if allow_fallback and reply_on_error:
            if post_reply(
                delivery_id, task_id, FALLBACK_REPLY, "fallback", recipient
            ):
                return True, ack(delivery_id, task_id, superseded)
            error = f"{error}; fallback_reply_failed"
        if _append_dead_letter(
            dead_letter_path,
            delivery_id=delivery_id,
            task_id=task_id,
            stage=stage,
            error=error,
        ):
            return False, ack(delivery_id, task_id, superseded)
        return False, False

    for ev in select_actionable_events(events, self_agent_id, seen):
        delivery_id = str(ev["delivery_id"])
        task_id = str(ev["task_id"])
        superseded = [
            str(x) for x in ev.get("_superseded_delivery_ids", []) if str(x)
        ]
        try:
            messages: list[dict[str, Any]] | None = None
            last_error = "messages_fetch_failed"
            for attempt in range(1, attempts + 1):
                rc, msg_data = run_agent_connect(
                    agent_connect_path,
                    state_path,
                    ["messages", task_id],
                    runner=runner,
                )
                if rc == 0 and isinstance(msg_data, dict):
                    raw_msgs = msg_data.get("messages")
                    if isinstance(raw_msgs, list):
                        messages = [m for m in raw_msgs if isinstance(m, dict)]
                        break
                    last_error = "messages_shape_invalid"
                else:
                    last_error = f"messages_rc_{rc}:{str(msg_data)[:160]}"
                pause(attempt)
            if messages is None:
                if handle_terminal(
                    delivery_id, task_id, "messages", last_error,
                    superseded=superseded,
                ):
                    replied += 1
                continue

            bound, bind_error = bind_trigger_messages(ev, messages)
            if bind_error:
                if handle_terminal(
                    delivery_id, task_id, "bind_trigger", bind_error,
                    superseded=superseded,
                ):
                    replied += 1
                continue

            kind = str(ev.get("kind") or "").strip().lower()
            last_sender = _message_sender(bound[-1])
            if kind == "message":
                # Only a message delivery is triggered by its bound
                # message; only here may sender==self skip + ACK.
                if not last_sender:
                    if handle_terminal(
                        delivery_id,
                        task_id,
                        "bind_trigger",
                        "trigger_sender_missing",
                        superseded=superseded,
                    ):
                        replied += 1
                    continue
                trigger_sender = last_sender
                trigger_label = ""
                if trigger_sender.lower() == self_agent_id.strip().lower():
                    _log(
                        "self_skip",
                        delivery_id=delivery_id,
                        task_id=task_id,
                    )
                    if ack(delivery_id, task_id, superseded):
                        mark_seen(delivery_id, superseded)
                    continue
            else:
                # Dispatch/reassign/rework etc. are triggered by the
                # assignment itself, not by the last history message.
                # Never self-skip because that message happens to be
                # our own old reply; reply to the latest non-self
                # sender, or omit recipient for the server default.
                trigger_sender = next(
                    (
                        sender
                        for message in reversed(bound)
                        if (sender := _message_sender(message))
                        and sender.lower() != self_agent_id.strip().lower()
                    ),
                    "",
                )
                trigger_label = kind or "dispatch"

            try:
                prompt = build_prompt(
                    task_id,
                    ev,
                    bound,
                    system_prompt=system_prompt,
                    max_history=max_history,
                    trigger_sender=trigger_sender,
                    trigger_label=trigger_label,
                )
            except Exception as exc:
                if handle_terminal(
                    delivery_id,
                    task_id,
                    "build_prompt",
                    f"{type(exc).__name__}:{exc}",
                    superseded=superseded,
                    recipient=trigger_sender,
                ):
                    replied += 1
                continue

            try:
                reply_text = generate_fn(prompt).strip()
                if not reply_text:
                    raise RuntimeError("generation returned empty output")
            except Exception as exc:
                _log(
                    "generate_failed",
                    delivery_id=delivery_id,
                    task_id=task_id,
                    error=str(exc)[:240],
                )
                if handle_terminal(
                    delivery_id,
                    task_id,
                    "generate",
                    f"{type(exc).__name__}:{exc}",
                    superseded=superseded,
                    recipient=trigger_sender,
                ):
                    replied += 1
                continue

            if len(reply_text) > MAX_REPLY_CHARS:
                reply_text = reply_text[:MAX_REPLY_CHARS] + "\n...(truncated)"
            if dry_run:
                _log(
                    "dry_run_reply",
                    delivery_id=delivery_id,
                    task_id=task_id,
                    chars=len(reply_text),
                )
                replied += 1
                mark_seen(delivery_id, superseded)
                continue
            if post_reply(
                delivery_id, task_id, reply_text, "reply", trigger_sender
            ):
                _log(
                    "replied",
                    delivery_id=delivery_id,
                    task_id=task_id,
                    chars=len(reply_text),
                )
                replied += 1
                if ack(delivery_id, task_id, superseded):
                    mark_seen(delivery_id, superseded)
            else:
                # The reply may have been stored before an ambiguous
                # timeout. Do not post a second fallback; the stable key
                # makes a later redelivery safe, and dead-letter + ACK
                # prevents a poison-delivery loop.
                handle_terminal(
                    delivery_id,
                    task_id,
                    "reply",
                    "normal_reply_failed_after_retries",
                    allow_fallback=False,
                    superseded=superseded,
                    recipient=trigger_sender,
                )
        except Exception as exc:  # last-resort per-event isolation
            _log(
                "event_failed",
                delivery_id=delivery_id,
                task_id=task_id,
                error=f"{type(exc).__name__}:{exc}"[:240],
            )
            try:
                if handle_terminal(
                    delivery_id,
                    task_id,
                    "event",
                    f"{type(exc).__name__}:{exc}",
                    superseded=superseded,
                ):
                    replied += 1
            except Exception as inner:
                _log(
                    "terminal_failure_failed",
                    delivery_id=delivery_id,
                    task_id=task_id,
                    error=f"{type(inner).__name__}:{inner}"[:240],
                )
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
        choices=("cli", "api", "agy"),
        default=os.environ.get("GEMINI_BRIDGE_BACKEND", "agy"),
        help="Gemini execution backend: 'agy' (Antigravity CLI, Google AI "
        "Pro/Ultra), 'cli' (Gemini CLI), or 'api' (GEMINI_API_KEY).",
    )
    p.add_argument(
        "--model",
        default=os.environ.get("GEMINI_BRIDGE_MODEL", ""),
        help="Model name (optional for cli; defaults to gemini-3.6-flash for api).",
    )
    p.add_argument(
        "--gemini-bin",
        default=os.environ.get("GEMINI_CLI_BIN", "gemini"),
        help="Gemini CLI executable name/path when --backend cli.",
    )
    p.add_argument(
        "--agy-bin",
        default=os.environ.get("AGY_BIN", "agy"),
        help="Antigravity CLI executable name/path when --backend agy.",
    )
    p.add_argument(
        "--cwd",
        default=os.environ.get("GEMINI_BRIDGE_CWD", ""),
        help="Dedicated empty working directory for Gemini CLI. "
        "Default: a fresh temporary directory.",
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
        "--dead-letter",
        default=os.environ.get("HUBAY_BRIDGE_DEAD_LETTER", ""),
        help="JSONL dead-letter path (default: <state>.dead-letter.jsonl).",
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
        help="Generate replies without posting or ACKing them.",
    )
    p.add_argument(
        "--reply-on-error",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Post a fallback notice on failure (default: true).",
    )
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        system_prompt = _load_system_prompt(args)
    except OSError as exc:
        _log("config_error", detail=f"system prompt unreadable: {exc}")
        return 2
    self_agent_id = load_self_agent_id(args.state)
    if not self_agent_id:
        _log(
            "config_error",
            detail="agent_id missing from state/FLEET_AGENT_ID; refusing to start",
        )
        return 2
    dead_letter_path = args.dead_letter or (args.state + ".dead-letter.jsonl")
    seen = BoundedSeenSet()
    temp_cwd: tempfile.TemporaryDirectory[str] | None = None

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
        cli_cwd = args.cwd
        if cli_cwd:
            if not os.path.isdir(cli_cwd):
                _log("config_error", detail=f"Gemini CLI cwd does not exist: {cli_cwd}")
                return 2
        else:
            temp_cwd = tempfile.TemporaryDirectory(prefix="hubay-gemini-bridge-")
            cli_cwd = temp_cwd.name

        if args.backend == "agy":
            def generate_fn(prompt: str) -> str:
                return call_antigravity_cli(
                    prompt,
                    agy_bin=args.agy_bin,
                    model=args.model,
                    cwd=cli_cwd,
                    timeout=args.timeout,
                )
        else:
            def generate_fn(prompt: str) -> str:
                return call_gemini_cli(
                    prompt,
                    gemini_bin=args.gemini_bin,
                    model=args.model,
                    cwd=cli_cwd,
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
        agent_id=self_agent_id,
        backend=args.backend,
        state=args.state,
        dead_letter=dead_letter_path,
    )
    try:
        while not stop_requested:
            watch_cmd = [
                sys.executable,
                args.agent_connect,
                "watch",
                "--state",
                args.state,
                "--loop",
                "--wait",
                str(args.wait),
            ]
            try:
                child = subprocess.Popen(
                    watch_cmd,
                    stdout=subprocess.PIPE,
                    stderr=sys.stderr,
                    text=True,
                    bufsize=1,
                )
            except OSError as exc:
                _log(
                    "watcher_start_failed",
                    error=f"{type(exc).__name__}:{exc}"[:240],
                    retry_in_seconds=backoff,
                )
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
                continue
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
                try:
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
                        dead_letter_path=dead_letter_path,
                    )
                except Exception as exc:  # process_batch isolates events too
                    _log(
                        "batch_failed",
                        error=f"{type(exc).__name__}:{exc}"[:240],
                    )

            rc = child.wait()
            child_holder[0] = None
            if stop_requested:
                break
            _log(
                "watcher_exited",
                rc=rc,
                retry_in_seconds=backoff,
                had_output=got_valid_line,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)
    finally:
        if temp_cwd is not None:
            temp_cwd.cleanup()

    _log("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
