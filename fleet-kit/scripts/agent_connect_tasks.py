# Part of agent_connect.py (board/claim/handoff/inbox helpers/ack/ledger); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def cmd_board(_args) -> int:
    return emit(*request("GET", "/fleet/board"))


def cmd_claim(args) -> int:
    task = urllib.parse.quote(args.task_id, safe="")
    body = {}
    if args.lease_minutes is not None:
        body["lease_minutes"] = args.lease_minutes
    return emit(*request("POST", f"/fleet/tasks/{task}/claim", body or None))


def cmd_handoff(args) -> int:
    task = urllib.parse.quote(args.task_id, safe="")
    snapshot = {"goal": args.goal, "acceptance": args.acceptance,
                "next_steps": args.next_steps}
    if args.done:
        snapshot["done"] = args.done
    if args.blocker:
        snapshot["blocker"] = args.blocker
    return emit(*request("POST", f"/fleet/tasks/{task}/handoff",
                         {"to": args.to, "note": args.note or "",
                          "snapshot": snapshot}))


def cmd_deliver(args) -> int:
    body_extra = {}
    if getattr(args, "cost_cents", None) is not None:
        body_extra["cost_cents"] = args.cost_cents
    attempt = urllib.parse.quote(args.attempt_id, safe="")
    return emit(*request("POST", f"/fleet/attempts/{attempt}/deliver",
                         {"output_ref": args.output_ref, **body_extra}))


def cmd_complete(args) -> int:
    task = urllib.parse.quote(args.task_id, safe="")
    return emit(*request("POST", f"/fleet/tasks/{task}/complete",
                         {"reason": args.note or ""}))


def cmd_return_expired(args) -> int:
    task = urllib.parse.quote(args.task_id, safe="")
    return emit(*request("POST", f"/fleet/tasks/{task}/return-expired"))


def _message_text(payload):
    """Task message payloads arrive as dicts or JSON strings; surface the
    human text either way (the #91 script printed payload text)."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return payload
    if isinstance(payload, dict):
        return payload.get("text", payload)
    return payload


def _normalized_messages(msgs, keep_seq=False):
    out = []
    for m in msgs if isinstance(msgs, list) else []:
        if not isinstance(m, dict):
            continue
        entry = {"message_id": m.get("message_id"),
            "created_at": m.get("created_at"),
            "seq": m.get("seq"), "sender_agent_id": m.get("sender_agent_id"),
            "recipient_agent_id": m.get("recipient_agent_id"),
            "event_type": m.get("event_type"), "text": _message_text(m.get("payload")),
        }
        if keep_seq:
            try:
                entry["_seq"] = int(m.get("seq") or 0)
            except (TypeError, ValueError):
                entry["_seq"] = 0
        out.append(entry)
    return out


def _inbox_scope_key() -> str:
    return "|".join(_etag_cache_key(HUB_URL, "/inbox", AGENT_KEY))


# inbox messages 分页 (2026-12-29 yuse 实测): 首次全量单任务
# messages 约 32KB, 传输中途截断 IncompleteRead 三发全挂
# (partial/expected 28811/32241 等), cursor 未种, 单任务失败
# 整表 fail-fast exit1。修法: limit+since 逐页拉, 每页成功
# 立即原子持久化 cursor+history (部分进度也种 cursor, 下轮
# since 续拉不丢页); 页失败 limit 减半换参数重试至多 2 次
# (20->10->5, 同参数不原样重打), 仍败 per-task 降级。
_INBOX_MESSAGES_PAGE = 20
_INBOX_MESSAGES_MAX_PAGES = 100


def _persist_inbox_task(scope, task_id, cursor, history):
    # Refresh recency so the 256 cap evicts least-recently-used,
    # not a task that is actively paging.
    scope.pop(task_id, None)
    scope[task_id] = {"cursor": cursor, "messages": history}
    while len(scope) > _ETAG_CACHE_MAX:
        scope.pop(next(iter(scope)))
    _persist_cache()


def _fetch_messages_page(task, cursor, limit):
    """One messages page with parameter-change retries.

    Returns (status, data, endpoint). Transport truncation
    (status 0 after request()'s own GET retries) or 5xx: halve
    limit and retry the same page, at most 2 parameter changes
    (G-11: never re-fire the identical request). 400/404/422
    (old Hub rejecting limit): one since-only fallback; its
    failure returns as-is for per-task degradation, cursor
    stays at the last persisted page."""
    page_limit = limit
    for shrink in range(3):
        endpoint = (f"/tasks/{task}/messages"
                    f"?since={cursor}&limit={page_limit}")
        status, data = request("GET", endpoint)
        if status in (400, 404, 422):
            endpoint = f"/tasks/{task}/messages?since={cursor}"
            status, data = request("GET", endpoint)
            return status, data, endpoint
        if status == 200 or not (status == 0 or status >= 500):
            return status, data, endpoint
        if shrink == 2:
            return status, data, endpoint
        page_limit = max(1, page_limit // 2)
    return status, data, endpoint  # pragma: no cover


def _task_with_messages(t, incremental=False):
    """(status, task+messages) -- a DM's text lives in the task.body
    message and a reply in a later message, so listing tasks alone
    cannot show what was said either way.

    incremental=True (#jty691 + truncation fix): page through
    ?since=<seq>&limit=20, merging into persisted history; each
    page persists cursor+history atomically before the next, so
    a truncated run still seeds the cursor and the next run
    resumes. An old Hub answering a bare list degrades to full
    replace. A page that still fails after limit-halving
    degrades this task only: cached/partial messages plus a
    messages_error record, status 200 so cmd_inbox continues
    with the rest and lists the failure under degraded[]."""
    task_id = str(t.get("task_id", ""))
    task = urllib.parse.quote(task_id, safe="")
    if not incremental:
        status, msgs = request("GET", f"/tasks/{task}/messages")
        if status != 200:
            return status, msgs
        return 200, {**t, "messages": _normalized_messages(msgs)}
    _load_persisted_cache()
    scope = _INBOX_CURSORS.setdefault(_inbox_scope_key(), {})
    saved = scope.get(task_id)
    if (isinstance(saved, dict)
            and isinstance(saved.get("cursor"), int)
            and saved["cursor"] >= 0
            and isinstance(saved.get("messages"), list)):
        history = [m for m in saved["messages"]
                   if isinstance(m, dict)]
        cursor = saved["cursor"]
    else:
        history, cursor = [], 0
    seen_seq = {m.get("_seq") for m in history}
    error = None
    for _page in range(_INBOX_MESSAGES_MAX_PAGES):
        status, data, endpoint = _fetch_messages_page(
            task, cursor, _INBOX_MESSAGES_PAGE)
        if status != 200:
            error = {"task_id": task_id, "endpoint": endpoint,
                     "status": status,
                     "detail": (data.get("detail")
                                if isinstance(data, dict)
                                else str(data))}
            break
        if isinstance(data, list):
            # Old Hub ignoring since/limit: full list, replace.
            history = _normalized_messages(data, keep_seq=True)
            cursor = max([m["_seq"] for m in history], default=0)
            _persist_inbox_task(scope, task_id, cursor, history)
            break
        if not (isinstance(data, dict)
                and isinstance(data.get("messages"), list)):
            error = {"task_id": task_id, "endpoint": endpoint,
                     "status": status,
                     "detail": "unexpected messages payload shape"}
            break
        page_seqs = []
        for m in _normalized_messages(data["messages"],
                                      keep_seq=True):
            page_seqs.append(m["_seq"])
            # seq 0 = no seq carried; never dedupe those away.
            if m["_seq"] == 0 or m["_seq"] not in seen_seq:
                history.append(m)
                seen_seq.add(m["_seq"])
        history.sort(key=lambda m: m.get("_seq") or 0)
        try:
            next_cursor = int(data.get("next_cursor") or cursor)
        except (TypeError, ValueError):
            next_cursor = cursor
        prev_cursor = cursor
        cursor = max(next_cursor, cursor)
        _persist_inbox_task(scope, task_id, cursor, history)
        if not data.get("has_more"):
            break
        if not data["messages"]:
            # has_more with an empty page would spin forever.
            error = {"task_id": task_id, "endpoint": endpoint,
                     "status": status,
                     "detail": "has_more with empty page"}
            break
        if (page_seqs and all(seq > 0 for seq in page_seqs)
                and max(page_seqs) <= prev_cursor):
            # Fake progress: cursor advances but the page carries
            # no message past prev_cursor -- same spin, degrade.
            error = {"task_id": task_id, "endpoint": endpoint,
                     "status": status,
                     "detail": "has_more with non-advancing "
                               "messages"}
            break
        if next_cursor <= prev_cursor:
            # B-NOPROGRESS-PAGE-LOOP: has_more but the cursor did
            # not advance -- refetching the same page can never
            # make progress. Degrade now (history already
            # persisted, cursor unmoved) instead of hammering
            # the identical page up to the 100-page cap.
            error = {"task_id": task_id, "endpoint": endpoint,
                     "status": status,
                     "detail": "has_more with non-advancing "
                               "next_cursor"}
            break
    else:
        error = {"task_id": task_id,
                 "endpoint": f"/tasks/{task}/messages",
                 "status": 0,
                 "detail": "messages page cap reached, "
                           "resume next run"}
    public = [{k: v for k, v in m.items() if k != "_seq"}
              for m in history]
    entry = {**t, "messages": public}
    if error is not None:
        entry["messages_error"] = error
        print(f"agent_connect: inbox degraded task {task_id} "
              f"{error['endpoint']} status={error['status']} "
              f"{error['detail']}", file=sys.stderr)
    return 200, entry


def cmd_ack(args) -> int:
    delivery = urllib.parse.quote(args.delivery_id, safe="")
    return emit(*request("POST", f"/deliveries/{delivery}/ack"))


def cmd_ledger(args) -> int:
    task = urllib.parse.quote(args.task_id, safe="")
    path = f"/fleet/tasks/{task}/ledger" if args.fleet else f"/tasks/{task}/ledger"
    return emit(*request("GET", path))


def _ack_pending_deliveries():
    """inbox --ack: ACK every pending delivery addressed to me.
    Returns (acked_ids, error) -- error is (status, data) or None."""
    status, deliveries = request("GET", "/deliveries/mine?status=pending")
    if status != 200:
        return [], (status, deliveries)
    acked = []
    for d in deliveries if isinstance(deliveries, list) else []:
        did = urllib.parse.quote(str(d.get("delivery_id", "")), safe="")
        a_status, a_data = request("POST", f"/deliveries/{did}/ack")
        if a_status != 200:
            return acked, (a_status, a_data)
        acked.append(d.get("delivery_id"))
    return acked, None


def _fetch_tasks_paged(hub=None, key=None, total=50, page_size=10):
    """GET /tasks in small pages (inbox truncation tolerance).

    One 50-row page is ~35KB identity / ~7KB gzip and the live Hub
    path truncates it most attempts (2026-12-29 probe); a 10-row
    page (~2KB gzip) usually lands, and request() retries each page.
    Pages come newest-first, each page ascending; before_task_id
    takes the oldest task_id of the page just read. Returns
    (status, tasks) with tasks ascending like one big page, or the
    first failing (status, payload)."""
    pages = []
    fetched = 0
    cursor = None
    while fetched < total:
        limit = min(page_size, total - fetched)
        path = f"/tasks?limit={limit}"
        if cursor:
            path += "&before_task_id=" + urllib.parse.quote(
                str(cursor), safe="")
        status, page = request("GET", path, hub=hub, key=key)
        if status != 200 or not isinstance(page, list):
            return status, page
        if not page:
            break
        pages.append(page)
        fetched += len(page)
        if len(page) < limit:
            break
        cursor = page[0].get("task_id") if isinstance(page[0], dict) else None
        if not cursor:
            break
    # Dedupe by task_id: concurrent inserts/deletes between pages
    # can overlap rows; inbox display tolerates gaps, not dupes.
    seen, tasks = set(), []
    for page in reversed(pages):
        for t in page:
            tid = t.get("task_id") if isinstance(t, dict) else None
            if tid is not None and tid in seen:
                continue
            if tid is not None:
                seen.add(tid)
            tasks.append(t)
    return 200, tasks


