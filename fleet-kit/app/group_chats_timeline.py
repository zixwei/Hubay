# --- timeline & files -------------------------------------------------------


_ORDER = {"message": 0, "reply": 1, "system": 2}


def _entry_key(e):
    # Tie-break by build order (mapping/message index), preserving the
    # pinned last-mapping-wins preview semantics; entry_id tie-break
    # broke it. Cursor carries the tie, deletion cannot truncate.
    return (e["created_at"], _ORDER[e["kind"]], e.get("_tie") or [0, 0])


def _encode_entry_cursor(e):
    raw = json.dumps(list(_entry_key(e)), separators=(",", ":")).encode()
    return "v1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_entry_cursor(cursor):
    """Composite cursor carries sort keys (deleted entry cannot silently
    truncate, B4); legacy bare entry_id returns None for in-list resolve;
    garbage v1 raises GroupChatInvalidCursor (422)."""
    if isinstance(cursor, str) and cursor.startswith("v1."):
        try:
            raw = base64.urlsafe_b64decode(cursor[3:] + "=" * (-len(cursor[3:]) % 4))
            created_at, order, tie = json.loads(raw)
            if not isinstance(created_at, str) or order not in (0, 1, 2) \
                    or not isinstance(tie, list) or len(tie) != 2 \
                    or not all(isinstance(x, int) and -(2**63) <= x < 2**63 for x in tie):
                raise ValueError
            return (created_at, order, tie)
        except Exception:
            raise GroupChatInvalidCursor("invalid cursor") from None
    return None


def _timeline_entries(chat, tail_limit=None, before_entry_id=None):
    """Merged timeline, oldest first (spec §3.4). Three kinds only:
    - message: a group message (owner or member; once, not its per-task
      copies), carrying sender_agent_id (None for the owner);
    - reply: a message on a MAPPED task whose sender is that task's
      assignee, attributed to the latest group message delivered to that
      task before it (handoff tasks have none);
    - system: a mapped task that is failed/cancelled (with failure_reason).
    Not included: the task.body copies on mapped tasks,
    and messages other agents post on someone else's group task. A reply
    of a member removed since stays, flagged member_removed.

    Returns (entries, total_count). With tail_limit, only the last
    tail_limit entries are materialized (reply payloads parsed) while
    total_count still counts the whole timeline, so callers keep exact
    has_more / preview semantics without paying full-history parse.

    Latency root fix (2026-12-20): this used to borrow a pool
    connection per mapped task twice (get_task + list_messages) plus
    per agent, parsing every payload + receipt, then slice the tail
    in Python -- a 55-task chat took 6-36s live and starved the board
    pane sharing the pool. Now O(1) borrows: members, group messages,
    mappings, tasks_for, assignee replies_for, agents_for.
    """
    chat_id = chat["chat_id"]
    members = {m["agent_id"]: m for m in db.list_group_chat_members(chat_id)}
    group_messages = db.list_group_messages(chat_id)
    mappings = db.list_group_chat_tasks(chat_id)
    delivered = {}
    for gm in group_messages:
        for d in gm["deliveries"] or []:
            if d.get("task_id") and d.get("mode") in (MODE_DISPATCHED, MODE_APPENDED):
                delivered.setdefault(d["task_id"], []).append(
                    (gm["created_at"], gm["group_message_id"]))
    tasks = db.get_tasks_for([m["task_id"] for m in mappings])
    replies_by_task = db.list_assignee_reply_messages_for(
        [m["task_id"] for m in mappings if m["task_id"] in tasks])
    agent_ids = {t["agent_id"] for t in tasks.values()}
    agent_ids.update(gm["sender_agent_id"] for gm in group_messages
                     if gm.get("sender_agent_id"))
    agents = db.get_agents_for(sorted(agent_ids))

    def name_of(agent_id):
        agent = agents.get(agent_id)
        if agent and agent.get("name"):
            return agent["name"]
        return agent_id

    entries = []
    replied = set()
    acked = set()
    for map_idx, mapping in enumerate(mappings):
        task = tasks.get(mapping["task_id"])
        if not task:
            continue
        assignee = task["agent_id"]
        removed = members.get(assignee, {}).get("status") == "removed"
        targets = sorted(delivered.get(task["task_id"], []))
        for reply_idx, msg in enumerate(replies_by_task.get(task["task_id"], [])):
            in_reply_to = None
            for created_at, gm_id in targets:
                if created_at <= msg["created_at"]:
                    in_reply_to = gm_id
            # Auto-ack is status, not a reply: it moves the member from
            # awaiting to acked on the original message, never counts as
            # replied, and a later substantive reply clears both.
            msg_is_ack = _reply_is_ack(msg["payload_raw"])
            if in_reply_to:
                if msg_is_ack:
                    acked.add((in_reply_to, task["task_id"]))
                else:
                    replied.add((in_reply_to, task["task_id"]))
            entries.append({
                "_tie": [map_idx, reply_idx],
                "kind": "reply",
                "is_ack": msg_is_ack,
                "entry_id": msg["message_id"],
                "created_at": msg["created_at"],
                "agent_id": assignee,
                "agent_name": name_of(assignee),
                "member_removed": removed,
                "task_id": task["task_id"],
                "task_kind": mapping["kind"],
                "task_status": task["status"],
                "event_type": msg["event_type"],
                "_payload_raw": msg["payload_raw"],
                "in_reply_to": in_reply_to,
            })
        if task["status"] in SYSTEM_ROW_STATUSES:
            entries.append({
                "_tie": [map_idx, len(replies_by_task.get(task["task_id"], []))],
                "kind": "system",
                "is_ack": False,
                "entry_id": f"{task['task_id']}:{task['status']}",
                "created_at": task["updated_at"],
                "agent_id": assignee,
                "agent_name": name_of(assignee),
                "member_removed": removed,
                "task_id": task["task_id"],
                "task_kind": mapping["kind"],
                "status": task["status"],
                "failure_reason": task.get("failure_reason"),
                "in_reply_to": targets[-1][1] if targets else None,
            })
    for gm_idx, gm in enumerate(group_messages):
        gm_is_ack = is_ack_text(gm["text"])
        awaiting = []
        acked_ids = []
        # An ack posted as a group message (owner-relayed or member script)
        # must not start its own awaiting cycle in the UI.
        if not gm_is_ack:
            for d in gm["deliveries"] or []:
                task = tasks.get(d.get("task_id"))
                if d.get("mode") not in (MODE_DISPATCHED, MODE_APPENDED) or task is None:
                    continue
                key = (gm["group_message_id"], task["task_id"])
                if key in replied:
                    continue
                if task["status"] in SYSTEM_ROW_STATUSES:
                    continue
                if key in acked:
                    acked_ids.append(d["agent_id"])
                else:
                    awaiting.append(d["agent_id"])
        sender_agent_id = gm.get("sender_agent_id")
        entries.append({
            "_tie": [gm_idx, 0],
            "kind": "message",
            "is_ack": gm_is_ack,
            "entry_id": gm["group_message_id"],
            "group_message_id": gm["group_message_id"],
            # 客户端乐观气泡对账 (#pbluyv): 回声带回发送时的 client key,
            # 前端按它撤本地气泡, 不靠文案猜, 同文案连发不双显。
            "client_idempotency_key": gm.get("client_idempotency_key"),
            "sender_agent_id": sender_agent_id,
            "sender_name": name_of(sender_agent_id) if sender_agent_id else None,
            "created_at": gm["created_at"],
            "text": gm["text"],
            "mentions": gm["mentions"],
            "deliveries": gm["deliveries"],
            # "delivered, no reply yet" (never a forged reply, spec §3.3).
            "awaiting_reply_agent_ids": awaiting,
            # Delivered, auto-acked, no substantive reply yet. Disjoint
            # from awaiting; a substantive reply removes the member
            # from both.
            "acked_agent_ids": acked_ids,
        })
    entries.sort(key=_entry_key)
    total = len(entries)
    if before_entry_id is not None:
        key = _decode_entry_cursor(before_entry_id)
        if key is None:  # legacy bare entry_id, resolve in-list
            match = next((e for e in entries
                          if e.get("entry_id") == before_entry_id), None)
            if match is None:
                raise GroupChatInvalidCursor("invalid cursor")
            key = _entry_key(match)
        entries = [e for e in entries if _entry_key(e) < key]
    remaining = len(entries)
    # Window slice BEFORE payload parse (B7): cursor pages parse only
    # their window, never full history.
    if tail_limit is not None:
        entries = entries[-tail_limit:] if tail_limit > 0 else []
    for e in entries:
        raw = e.pop("_payload_raw", None)
        if e["kind"] == "reply":
            e["payload"] = db.parse_message_payload(raw)
            e["text"] = _message_text(e["payload"])
    return entries, total, remaining


def timeline(tenant_id, chat_id, limit=TIMELINE_DEFAULT_LIMIT, agent_id=None,
             before_entry_id=None):
    chat = _get_chat_or_404(tenant_id, chat_id, agent_id)
    limit = max(1, min(int(limit), TIMELINE_MAX_LIMIT))
    entries, total, remaining = _timeline_entries(
        chat, tail_limit=limit, before_entry_id=before_entry_id)
    has_more = remaining > len(entries)
    next_cursor = _encode_entry_cursor(entries[0]) \
        if has_more and entries else None
    for e in entries:
        e.pop("_tie", None)
    return {
        "chat_id": chat_id,
        "entries": entries,
        "total": total,
        "total_count": total,
        "has_more": has_more,
        "next_cursor": next_cursor,
    }

def files(tenant_id, chat_id):
    """COMPLETED artifacts of the chat's MAPPED tasks only (tasks put into
    the chat's group_id through /tasks/batch never show up). Download stays
    GET /tasks/{task_id}/artifacts/{artifact_id}."""
    _get_chat_or_404(tenant_id, chat_id)
    out = []
    for mapping in db.list_group_chat_tasks(chat_id):
        task = db.get_task(mapping["task_id"])
        if not task:
            continue
        for artifact in artifact_service.list_artifacts(task):
            if artifact["status"] != "COMPLETED":
                continue
            out.append({
                **artifact,
                "agent_id": task["agent_id"],
                "agent_name": _display_name(task["agent_id"]),
                "task_kind": mapping["kind"],
                "link": f"/tasks/{task['task_id']}/artifacts/{artifact['artifact_id']}",
            })
    out.sort(key=lambda a: a["created_at"])
    return out


