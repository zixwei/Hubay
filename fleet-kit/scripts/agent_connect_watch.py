# Part of agent_connect.py (inbox/watch/messages/dm/group/wake/reply); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def cmd_inbox(args) -> int:
    # #jty691 错峰: 全队 patrol 同一分钟齐发 inbox 会叠成突发
    # 打满 token bucket。启动随机错开 0-1s (env
    # OCTOPUS_INBOX_JITTER_MAX 可调, 0 关闭)。
    try:
        jitter_max = float(os.environ.get(
            "OCTOPUS_INBOX_JITTER_MAX", "1.0"))
    except ValueError:
        jitter_max = 1.0
    if jitter_max > 0:
        time.sleep(random.uniform(0, jitter_max))
    status, tasks = _fetch_tasks_paged()
    if status != 200:
        return emit(status, tasks)
    status, chats = request("GET", "/group-chats")
    if status != 200:
        return emit(status, chats)
    mine, sent, seen, degraded = [], [], set(), []
    for t in tasks:
        if t.get("status") not in OPEN_STATUSES:
            continue
        # Assigned to me -> inbox; created by me -> sent, so the sender
        # can read the reply. A task that is both (self-DM) appears
        # once, in open_tasks.
        if t.get("agent_id") == AGENT_ID:
            bucket = mine
        elif t.get("created_by_agent_id") == AGENT_ID:
            bucket = sent
        else:
            continue
        if t.get("task_id") in seen:
            continue
        seen.add(t.get("task_id"))
        # Per-task degradation: one task's messages failing
        # (truncation, 403, 5xx) must not fail the whole inbox;
        # the entry carries cached/partial messages and the
        # failure is recorded under degraded[] + stderr.
        m_status, entry = _task_with_messages(t, incremental=True)
        if m_status != 200:
            degraded.append({
                "task_id": t.get("task_id"),
                "endpoint": f"/tasks/{t.get('task_id')}/messages",
                "status": m_status,
                "detail": (entry.get("detail")
                           if isinstance(entry, dict)
                           else str(entry))})
            entry = {**t, "messages": [],
                     "messages_error": degraded[-1]}
        elif isinstance(entry, dict) and entry.get("messages_error"):
            degraded.append(entry["messages_error"])
        bucket.append(entry)
    acked = []
    # B-ACK-ON-DEGRADED: if any task's messages failed to load,
    # its pending delivery was never read -- acking would swallow
    # the wake/retry. Skip ack entirely while degraded is
    # non-empty (old fail-fast returned before ack); the next
    # clean run acks. ack_skipped_degraded makes it explicit.
    ack_skipped = bool(getattr(args, "ack", False) and degraded)
    if getattr(args, "ack", False) and not degraded:
        acked, error = _ack_pending_deliveries()
        if error is not None:
            return emit(*error)
    return emit(200, {
        "agent_id": AGENT_ID,
        "acked_deliveries": acked,
        "ack_skipped_degraded": ack_skipped,
        "open_tasks": mine,
        "sent_tasks": sent,
        "degraded": degraded,
        "group_chats": [
            {
                "chat_id": c.get("chat_id"),
                "name": c.get("name"),
                "members": [m.get("agent_id") for m in c.get("members", [])],
                "open_task_count": c.get("open_task_count"),
                "last_activity_at": c.get("last_activity_at"),
                "last_message_preview": c.get("last_message_preview"),
            }
            for c in chats
        ],
    })


_TRANSIENT_WATCH_STATUSES = frozenset({0, 408, 429, 500, 502, 503, 504})

# Heartbeat keepalive cadence: in --loop mode each long-poll segment is
# capped at this many seconds and a heartbeat fires every segment, so
# presence (Hub ONLINE_THRESHOLD_SECONDS=360) never flickers offline
# while the watcher is alive, whatever --wait the caller asked for.
HEARTBEAT_INTERVAL_SECONDS = 30


def _watch_sleep(seconds: float, floor: bool = False) -> None:
    # Full jitter: fleet clients reconnecting after a Hub stall must
    # not retry in lockstep and re-saturate the pool (2026-12-19).
    # floor=True (a server Retry-After is in force): jitter only
    # upward -- sleeping 0.5x of Retry-After is an early retry,
    # the exact hammering #jty691 is killing (wuse self-check:
    # watch second-layer backoff never read Retry-After).
    if floor:
        time.sleep(seconds * random.uniform(1.0, 1.2))
    else:
        time.sleep(seconds * random.uniform(0.5, 1.0))


def _watch_retry_wait(data, backoff: float):
    """(wait, floor) for one transient watch failure: the wait is
    max(local exponential backoff, server retry_after_seconds),
    uncapped; floor=True when Retry-After binds so the sleep
    never lands below it. Garbage retry_after values (bool,
    str, NaN, inf, <=0, non-dict payload) fall back to local
    backoff alone."""
    wait = None
    if isinstance(data, dict):
        raw = data.get("retry_after_seconds")
        if (isinstance(raw, (int, float))
                and not isinstance(raw, bool)
                and raw == raw and raw != float("inf")
                and raw > 0):
            wait = float(raw)
    if wait is None:
        return backoff, False
    return max(backoff, wait), True


_STATUS_FILE_STATUSES = frozenset({"working", "blocked", "idle", "done"})


def _read_status_file(path, max_age_seconds, now=None):
    """Busy/idle self-report from a session-written JSON file.

    {"status": "working", "progress": "one line",
     "attempt_id": "T-001#1", "updated_at": <epoch|ISO8601>}
    Returns a heartbeat payload dict, or None for missing / bad JSON /
    invalid status / expired. Expiry: updated_at when present, else
    file mtime; older than max_age_seconds (default 1800) is stale --
    a crashed session must not keep reporting working forever, so the
    session rewrites/touches the file while it works. Never raises:
    keepalive must survive a broken status file.
    """
    from datetime import datetime
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        mtime = os.path.getmtime(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    status = data.get("status")
    # Normalization layer: non-str (list/dict/int/bool/null) must not
    # reach the frozenset membership test (unhashable -> TypeError
    # would kill the watch loop and keepalive with it).
    if not isinstance(status, str) or status not in _STATUS_FILE_STATUSES:
        return None
    stamp = data.get("updated_at")
    ts = None
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
        ts = float(stamp)
    elif isinstance(stamp, str) and stamp.strip():
        try:
            ts = datetime.fromisoformat(
                stamp.strip().replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):
            ts = None
    current = time.time() if now is None else now
    # Non-finite (NaN/Infinity) or far-future updated_at must not
    # defeat expiry: fall back to file mtime, which then decides.
    # Small clock skew (5 min) is tolerated.
    import math
    if ts is None or not math.isfinite(ts) or ts > current + 300:
        ts = mtime
    if max_age_seconds and max_age_seconds > 0 \
            and current - ts > max_age_seconds:
        return None
    progress = data.get("progress")
    payload = {"status": status,
               "progress": progress[:500] if isinstance(progress, str) else ""}
    attempt = data.get("attempt_id")
    if isinstance(attempt, str) and re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}#[0-9]{1,6}", attempt):
        payload["attempt_id"] = attempt
    return payload


def cmd_watch(args) -> int:
    """One long-poll hang (or --loop forever): the Hub holds the request
    until deliveries land or `wait` seconds pass empty, so an idle agent
    costs one connection, not a polling loop. Prints the merged batch;
    --ack ACKs every delivery in it.

    In --loop mode, transient Hub restart / network errors (0/408/429/5xx)
    never kill the watcher: it retries with exponential backoff (1s..30s)
    and sends a recovery heartbeat once the Hub comes back, so agents stay
    connected across cloud Hub upgrades without manual reconnection.
    """
    since = args.since or 0
    backoff = 1.0
    disconnected = False
    disconnect_reason = None
    reconnect_count = 0
    # Recovery reports retained until their heartbeat lands (F1): one
    # idempotent event id per disconnect, retried verbatim. A queue,
    # not a single slot -- a second disconnect while the first report
    # is still unacked must not overwrite (lose) the first episode.
    pending_recoveries = []
    disconnected_since = None
    # Work-session lease (2026-12-30): a delivery landing in the
    # resident watch auto-marks busy (generic owner-task label, no
    # content) for one lease window; the server lease then expires
    # to UNKNOWN, never idle. An explicit status file always wins,
    # and an explicit idle/done file clears the auto lease. A status
    # file vanishing/expiring after working|blocked sends NOTHING:
    # a crashed session is unknown, not idle -- only an explicit
    # idle/done report releases the session.
    # B2 (wuse #574): dispatch sends exactly ONE working beat;
    # the server 15m lease does the timing. Re-sending every cycle
    # renewed the lease each beat and showed busy ~30m.
    auto_busy_pending = [False]

    def status_payload():
        payload = _read_status_file(
            getattr(args, "status_file", None),
            getattr(args, "status_max_age", 1800))
        if payload is not None:
            # Explicit status file wins; drop any pending auto beat.
            auto_busy_pending[0] = False
            return payload
        if auto_busy_pending[0]:
            auto_busy_pending[0] = False
            return {"status": "working", "progress": "处理主人任务"}
        return {}

    def flush_heartbeats():
        """Best-effort heartbeat; pending recoveries first, in order.

        A report leaves the queue only on a 2xx ack; on failure it
        stays head-of-line and is retried verbatim (same event id, so
        the Hub dedupes an ambiguous commit) on a later cycle.
        """
        q_aid = urllib.parse.quote(AGENT_ID, safe="")
        if not pending_recoveries:
            payload = status_payload()
            hb_status, _ = request(
                "POST", f"/agents/{q_aid}/heartbeat", payload)
            if payload.get("status") and hb_status in (400, 404, 409):
                # A rejected status (e.g. expired attempt) must never
                # couple into keepalive: retry bare once.
                request("POST", f"/agents/{q_aid}/heartbeat", {})
            return
        while pending_recoveries:
            merged = {**pending_recoveries[0], **status_payload()}
            hb_status, _ = request(
                "POST", f"/agents/{q_aid}/heartbeat", merged)
            if merged.get("status") and hb_status in (400, 404, 409):
                # Status rejected: retry the recovery ack without it
                # so pending/batched wakes are not blocked behind a
                # stale status file.
                hb_status, _ = request(
                    "POST", f"/agents/{q_aid}/heartbeat",
                    {k: v for k, v in pending_recoveries[0].items()
                     if k not in ("status", "progress", "attempt_id")})
            if 200 <= hb_status < 300:
                pending_recoveries.pop(0)
            else:
                break
    # Identity/task state survives a disconnect unchanged: same agent
    # key, same `since` cursor (never rewound, so deliveries are not
    # re-dispatched), unacked deliveries stay pending on the Hub and
    # are re-offered, not lost.
    segment_wait = (min(args.wait, HEARTBEAT_INTERVAL_SECONDS)
                    if args.loop else args.wait)
    while True:
        path = (f"/deliveries/watch?wait={segment_wait}&since={since}"
                f"&limit={args.limit}")
        status, data = request("GET", path, timeout=segment_wait + 15)
        # M2: a degraded 200 with a non-dict JSON body (list/str/null
        # from a misbehaving intermediary) is transient, not a crash
        # on data.get(...) below.
        if status != 200 or not isinstance(data, dict):
            if args.loop and (status in _TRANSIENT_WATCH_STATUSES
                              or status == 200):
                if not disconnected:
                    detail = (data.get("detail") if isinstance(data, dict)
                              else "non_dict_body" if status == 200
                              else None)
                    disconnect_reason = f"watch_status_{status}" + (
                        f": {detail}" if detail else "")
                    disconnected_since = time.monotonic()
                disconnected = True
                # F2: while watch keeps failing, still attempt a
                # heartbeat at the keepalive cadence -- if only the
                # watch path is broken, presence must not go offline.
                # A pending recovery report is attempted on every
                # transient cycle (backoff paces retries), not held
                # behind the plain-keepalive cadence.
                if AGENT_ID and (pending_recoveries or (
                        disconnected_since is not None
                        and time.monotonic() - disconnected_since
                        >= HEARTBEAT_INTERVAL_SECONDS)):
                    flush_heartbeats()
                    disconnected_since = time.monotonic()
                wait, floor = _watch_retry_wait(data, backoff)
                print(
                    json.dumps(
                        {
                            "reconnecting": True,
                            "status": status,
                            "retry_in_seconds": wait,
                            "detail": data,
                        },
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                    flush=True,
                )
                if floor:
                    _watch_sleep(wait, floor=True)
                else:
                    _watch_sleep(wait)
                backoff = min(backoff * 2.0, 30.0)
                continue
            return emit(status, data)
        if disconnected:
            disconnected = False
            disconnected_since = None
            backoff = 1.0
            reconnect_count += 1
            pending_recoveries.append({
                "reconnected": True,
                "disconnect_reason": disconnect_reason,
                "reconnect_event_id": uuid.uuid4().hex,
            })
            print(
                json.dumps({"reconnected": True, "agent_id": AGENT_ID,
                            "reconnect_count": reconnect_count,
                            "disconnect_reason":
                                pending_recoveries[-1]["disconnect_reason"]},
                           ensure_ascii=False),
                file=sys.stderr,
                flush=True,
            )
            disconnect_reason = None
        # Presence self-recovery (#n02bww): heartbeat every successful
        # watch cycle (default wait 25s < 60s online threshold), not
        # only after a disconnect -- an idle watcher otherwise goes
        # offline while still listening. Best-effort: a failed
        # heartbeat never kills the watch loop.
        if args.loop and AGENT_ID:
            flush_heartbeats()
        acked = []
        ack_transient_failed = False
        if args.ack:
            for event in data.get("events") or []:
                did = urllib.parse.quote(
                    str(event.get("delivery_id", "")), safe="")
                a_status, a_data = request(
                    "POST", f"/deliveries/{did}/ack")
                if a_status != 200:
                    if args.loop and a_status in _TRANSIENT_WATCH_STATUSES:
                        if not disconnected:
                            disconnect_reason = f"ack_status_{a_status}"
                            disconnected_since = time.monotonic()
                        disconnected = True
                        ack_transient_failed = True
                        break
                    return emit(a_status, a_data)
                acked.append(event.get("delivery_id"))
            if ack_transient_failed:
                wait, floor = _watch_retry_wait(a_data, backoff)
                if floor:
                    _watch_sleep(wait, floor=True)
                else:
                    _watch_sleep(wait)
                backoff = min(backoff * 2.0, 30.0)
                continue
            data = {**data, "acked_deliveries": acked}
        if args.loop and data.get("events"):
            # Dispatch received = one auto-busy beat (server lease
            # 15m); each new batch sends one fresh beat.
            auto_busy_pending[0] = True
        if getattr(args, "mark_working", False):
            marked_working = []
            seen_tasks = set()
            for event in data.get("events") or []:
                tid = event.get("task_id")
                if not tid or tid in seen_tasks:
                    continue
                seen_tasks.add(tid)
                q_tid = urllib.parse.quote(str(tid), safe="")
                t_status, t_data = request("GET", f"/tasks/{q_tid}")
                if t_status == 200 and isinstance(t_data, dict) and t_data.get("status") == "submitted":
                    w_status, _ = request(
                        "POST",
                        f"/tasks/{q_tid}/status",
                        {"status": "working", "reason": "received by agent watcher"},
                    )
                    if w_status == 200:
                        marked_working.append(tid)
            data = {**data, "marked_working": marked_working}
        if not args.loop:
            return emit(200, data)
        print(json.dumps(data, ensure_ascii=False), flush=True)
        since = data.get("next_cursor", since)


def cmd_messages(args) -> int:
    # Paged since+limit pull in the auth_backoff sibling part.
    return _cmd_messages_paged(args)


def cmd_dm(args) -> int:
    title = " ".join(args.text.split())[:80] or "dm"
    body = {
        "agent_id": args.agent,
        "title": title,
        "body": args.text,
        "client_idempotency_key": _key("dm"),
    }
    if getattr(args, "level", None): body["level"] = args.level
    if getattr(args, "recipient", None): body["recipient_agent_id"] = args.recipient  # noqa: E701
    return emit(*request("POST", "/tasks", body))


def cmd_group_send(args) -> int:
    body = {"text": args.text, "client_idempotency_key": _key("grp")}
    if getattr(args, "level", None): body["level"] = args.level
    if getattr(args, "recipient", None): body["recipient_agent_id"] = args.recipient  # noqa: E701
    if args.mention:
        body["mentions"] = [a.strip() for a in args.mention.split(",") if a.strip()]
    chat = urllib.parse.quote(args.chat_id, safe="")
    return emit(*request("POST", f"/group-chats/{chat}/messages", body))


def cmd_group_read(args) -> int:
    chat = urllib.parse.quote(args.chat_id, safe="")
    return emit(*request("GET", f"/group-chats/{chat}/timeline?limit={args.limit}"))


def cmd_wake_show(_args) -> int:
    agent = urllib.parse.quote(AGENT_ID, safe="")
    return emit(*request("GET", f"/agents/{agent}/wake"))


def cmd_wake_register(args) -> int:
    body = {}
    if args.clear_email and args.email:
        print("agent_connect: --email and --clear-email conflict",
              file=sys.stderr)
        return 2
    if args.clear_webhook and args.webhook_url:
        print("agent_connect: --webhook-url and --clear-webhook conflict",
              file=sys.stderr)
        return 2
    if args.email:
        body["email"] = args.email
    elif args.clear_email:
        body["email"] = None
    if args.webhook_url:
        body["webhook_url"] = args.webhook_url
    elif args.clear_webhook:
        body["webhook_url"] = None
    secret = os.environ.get("OCTOPUS_WAKE_SECRET", "")
    if secret:
        if args.clear_webhook:
            print("agent_connect: OCTOPUS_WAKE_SECRET set but "
                  "--clear-webhook given", file=sys.stderr)
            return 2
        body["webhook_secret"] = secret
    if not body:
        print("agent_connect: nothing to register; pass --email and/or "
              "--webhook-url (or a --clear-* flag)", file=sys.stderr)
        return 2
    agent = urllib.parse.quote(AGENT_ID, safe="")
    return emit(*request("PUT", f"/agents/{agent}/wake", body))

def cmd_reply(args) -> int:
    text = getattr(args, "text", None)
    if getattr(args, "text_stdin", False) and text is not None:
        print("agent_connect: pass reply text or --text-stdin, not both", file=sys.stderr); return 2
    text = sys.stdin.read() if getattr(args, "text_stdin", False) else text
    if not str(text or "").strip():
        print("agent_connect: reply text is required", file=sys.stderr); return 2
    task = urllib.parse.quote(args.task_id, safe=""); body = {"sender_agent_id": AGENT_ID, "event_type": "reply", "payload": {"text": str(text)},
            "idempotency_key": getattr(args, "idempotency_key", None) or _key("reply")}
    if getattr(args, "level", None): body["level"] = args.level
    if getattr(args, "recipient", None): body["recipient_agent_id"] = args.recipient  # noqa: E701
    return emit(*request("POST", f"/tasks/{task}/messages", body))


