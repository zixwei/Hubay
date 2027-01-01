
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


