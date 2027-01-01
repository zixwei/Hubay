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


