# --- views -----------------------------------------------------------------


def _member_view(row, agent):
    return {
        "agent_id": row["agent_id"],
        "name": _display_name(row["agent_id"], agent),
        "product": (agent.get("product") or "") if agent else "",
        "status": row["status"],
        "agent_status": agent["status"] if agent else None,
        "added_at": row["added_at"],
        "removed_at": row["removed_at"],
    }


def chat_view(chat, timeline=None):
    """The chat as returned by every chat route: members (current, in join
    order), removed members, the mapped task ids (how clients attribute
    task.* events to the chat), the open mapped task count (the delete
    dialog shows it), last activity and a preview of the latest entry."""
    chat_id = chat["chat_id"]
    rows = db.list_group_chat_members(chat_id)
    agents = db.get_agents_for([r["agent_id"] for r in rows])
    members, removed = [], []
    for row in rows:
        view = _member_view(row, agents.get(row["agent_id"]))
        (members if row["status"] == "member" else removed).append(view)
    mappings = db.list_group_chat_tasks(chat_id)
    tasks = db.get_tasks_for([m["task_id"] for m in mappings])
    open_count = sum(
        1 for m in mappings
        if (t := tasks.get(m["task_id"])) and t["status"] in OPEN_STATUSES)
    if timeline is None:
        # Preview needs only the latest entry; never materialize the
        # whole history for it (2026-12-20 latency root fix).
        timeline, _total, _rem = _timeline_entries(chat, tail_limit=1)
    last_activity_at = chat["created_at"]
    preview = None
    if timeline:
        last = timeline[-1]
        if last["created_at"] > last_activity_at:
            last_activity_at = last["created_at"]
        preview = _preview(last)
    return {
        "chat_id": chat_id,
        "name": chat["name"],
        "status": chat["status"],
        "pinned_at": chat["pinned_at"],
        "created_by": chat["created_by"],
        "created_at": chat["created_at"],
        "updated_at": chat["updated_at"],
        "members": members,
        "removed_members": removed,
        "task_ids": [m["task_id"] for m in mappings],
        "open_task_count": open_count,
        "last_activity_at": last_activity_at,
        "last_message_preview": preview,
    }


def _chat_views_batch(chats):
    """chat_view for many chats with O(1) queries. Output dicts
    identical to [chat_view(c) for c in chats]."""
    if not chats:
        return []

    chat_ids = [c["chat_id"] for c in chats]

    members_by_chat = {}
    for row in db.list_group_chat_members_for(chat_ids):
        members_by_chat.setdefault(row["chat_id"], []).append(row)
    mappings_by_chat = {}
    for row in db.list_group_chat_tasks_for(chat_ids):
        mappings_by_chat.setdefault(row["chat_id"], []).append(row)
    entries_by_chat = db.last_group_entries_for(chat_ids)

    # Collect every agent id we will need: member rows + preview entries.
    agent_ids = set()
    for rows in members_by_chat.values():
        for row in rows:
            aid = row.get("agent_id")
            if aid is not None:
                agent_ids.add(aid)
    for chat_id in chat_ids:
        entry = entries_by_chat.get(chat_id)
        if entry:
            kind = entry.get("kind")
            if kind == "message":
                sid = entry.get("sender_agent_id")
                if sid is not None:
                    agent_ids.add(sid)
            elif kind in ("reply", "system"):
                aid = entry.get("agent_id")
                if aid is not None:
                    agent_ids.add(aid)

    agents = db.get_agents_for(list(agent_ids)) if agent_ids else {}

    # Collect every task id referenced by a mapping.
    task_ids = set()
    for mappings in mappings_by_chat.values():
        for m in mappings:
            tid = m.get("task_id")
            if tid is not None:
                task_ids.add(tid)

    tasks = db.get_tasks_for(list(task_ids)) if task_ids else {}

    views = []
    for chat in chats:
        chat_id = chat["chat_id"]
        member_rows = members_by_chat.get(chat_id, [])
        mappings = mappings_by_chat.get(chat_id, [])
        entry = entries_by_chat.get(chat_id)

        members = []
        removed_members = []
        for row in member_rows:
            agent = agents.get(row.get("agent_id"))
            view = _member_view(row, agent or {"name": row.get("agent_id"),
                                              "product": "", "status": None})
            if row.get("status") == "member":
                members.append(view)
            else:
                removed_members.append(view)

        chat_task_ids = []
        open_count = 0
        for m in mappings:
            tid = m.get("task_id")
            chat_task_ids.append(tid)
            task = tasks.get(tid)
            if task is not None and task.get("status") in OPEN_STATUSES:
                open_count += 1

        last_activity_at = chat["created_at"]
        preview = None
        if entry:
            kind = entry.get("kind")
            if kind == "message":
                sender = entry.get("sender_agent_id")
                sender_agent = agents.get(sender) if sender else None
                sender_name = (
                    _display_name(sender, sender_agent)
                    if sender_agent else sender
                )
                preview = _preview({
                    "kind": "message",
                    "sender_name": sender_name,
                    "text": entry.get("text") or "",
                    "created_at": entry.get("created_at"),
                })
            elif kind == "reply":
                aid = entry.get("agent_id")
                agent = agents.get(aid)
                agent_name = _display_name(aid, agent) if agent else aid
                preview = _preview({
                    "kind": "reply",
                    "agent_name": agent_name,
                    "text": _message_text(entry.get("payload")),
                    "created_at": entry.get("created_at"),
                })
            elif kind == "system":
                aid = entry.get("agent_id")
                agent = agents.get(aid)
                agent_name = _display_name(aid, agent) if agent else aid
                preview = _preview({
                    "kind": "system",
                    "agent_name": agent_name,
                    "status": entry.get("status"),
                    "created_at": entry.get("created_at"),
                })
            entry_created = entry.get("created_at")
            if entry_created and entry_created > last_activity_at:
                last_activity_at = entry_created

        views.append({
            "chat_id": chat["chat_id"],
            "name": chat["name"],
            "status": chat["status"],
            "pinned_at": chat["pinned_at"],
            "created_by": chat["created_by"],
            "created_at": chat["created_at"],
            "updated_at": chat["updated_at"],
            "members": members,
            "removed_members": removed_members,
            "task_ids": chat_task_ids,
            "open_task_count": open_count,
            "last_activity_at": last_activity_at,
            "last_message_preview": preview,
        })

    return views


def _preview(entry):
    if entry["kind"] == "message":
        who = entry.get("sender_name") or "我"
        text = entry["text"]
    elif entry["kind"] == "reply":
        who = entry["agent_name"]
        text = entry["text"]
    else:
        who = entry["agent_name"]
        text = "任务失败" if entry["status"] == "failed" else "任务已取消"
    if is_ack_text(text):
        text = "已接"
    text = " ".join(text.split())
    if len(text) > 80:
        text = text[:80] + "…"
    return {"kind": entry["kind"], "who": who, "text": text,
            "created_at": entry["created_at"]}


def _message_view(row):
    # Tolerate stored poison in JSON columns on the read path.
    row = clean_surrogates_deep(row)
    return {
        "group_message_id": row["group_message_id"],
        "chat_id": row["chat_id"],
        "sender_agent_id": row.get("sender_agent_id"),
        "text": row["text"],
        "mentions": row["mentions"],
        "deliveries": row["deliveries"],
        "created_at": row["created_at"],
    }


