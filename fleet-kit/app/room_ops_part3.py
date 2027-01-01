def room_strip(tenant_id, chat_id, auth):
    chat = _chat(tenant_id, chat_id, auth)
    goal_view = get_goal(tenant_id, chat_id, auth) or {}
    goal = _s(goal_view.get("goal"))
    final = get_final(tenant_id, chat_id, auth)
    relay_policy = get_relay_policy(tenant_id, chat_id, auth)

    member_rows = [_row_dict(r) for r in (db.list_group_chat_members(chat_id) or [])]
    task_rows = [_row_dict(r) for r in (db.list_group_chat_tasks(chat_id) or [])]

    task_cache = {}
    mappings = []
    for row in task_rows:
        task_id = _s(row.get("task_id"))
        agent_id = _s(row.get("agent_id"))
        kind = _s(row.get("kind"))
        group_message_id = _s(row.get("group_message_id"))
        task = None
        if task_id:
            if task_id not in task_cache:
                raw_task = db.get_task(task_id)
                task_cache[task_id] = (
                    _row_dict(raw_task) if raw_task is not None else None
                )
            task = task_cache[task_id]
        mappings.append({
            "task_id": task_id,
            "agent_id": agent_id,
            "kind": kind,
            "group_message_id": group_message_id,
            "task": task,
        })

    # Blocked state is decided by a targeted query (recipient in
    # this room's members AND task mapped into this room), never by
    # scanning a truncated undelivered list: an old bulk of
    # undelivered rows must not push the blocking row out of view.
    undelivered_by_recipient = {}
    member_ids = sorted({
        _s(r.get("agent_id")) for r in member_rows
        if _s(r.get("status")) == "member" and _s(r.get("agent_id"))
    })
    mapped_task_ids = sorted({
        m["task_id"] for m in mappings if m["task_id"]
    })
    if member_ids and mapped_task_ids:
        with db.connect() as conn:
            for i in range(0, len(member_ids), 400):
                member_chunk = member_ids[i:i + 400]
                for j in range(0, len(mapped_task_ids), 400):
                    task_chunk = mapped_task_ids[j:j + 400]
                    rows = conn.execute(
                        "SELECT DISTINCT recipient_agent_id, task_id "
                        "FROM deliveries WHERE tenant_id = ? "
                        "AND status = 'undelivered' "
                        "AND recipient_agent_id IN (%s) "
                        "AND task_id IN (%s)" % (
                            ",".join("?" for _ in member_chunk),
                            ",".join("?" for _ in task_chunk)),
                        (tenant_id, *member_chunk, *task_chunk),
                    ).fetchall()
                    for row in rows:
                        row = _row_dict(row)
                        recipient = _s(row.get("recipient_agent_id"))
                        task_id = _s(row.get("task_id"))
                        if recipient and task_id:
                            undelivered_by_recipient.setdefault(
                                recipient, set()).add(task_id)
            conn.commit()

    members = []
    counts = {
        "members": 0,
        "working": 0,
        "queued": 0,
        "blocked": 0,
        "artifacts": 0,
    }

    for row in member_rows:
        if _s(row.get("status")) != "member":
            continue
        agent_id = _s(row.get("agent_id"))
        if not agent_id:
            continue
        member_maps = [m for m in mappings if m["agent_id"] == agent_id]
        open_task_ids = []
        statuses = []
        mapped_task_ids = set()
        for m in member_maps:
            mapped_task_ids.add(m["task_id"])
            task = m["task"]
            if task is None:
                continue
            status = _s(task.get("status"))
            statuses.append(status)
            if status in gc.OPEN_STATUSES:
                open_task_ids.append(m["task_id"])
        blocked_ids = undelivered_by_recipient.get(agent_id, set())
        # Blocked = an undelivered delivery addressed to this member
        # about any task mapped into this room (the task itself may
        # belong to another member, e.g. a wake about their step).
        all_mapped_ids = {m["task_id"] for m in mappings}
        is_blocked = bool(blocked_ids & all_mapped_ids)
        if "working" in statuses:
            state = "working"
        elif "submitted" in statuses:
            state = "queued"
        elif is_blocked:
            state = "blocked"
        else:
            state = "idle"
        members.append({
            "agent_id": agent_id,
            "name": _s(gc._display_name(agent_id)),
            "state": state,
            "open_task_ids": open_task_ids,
        })
        counts["members"] += 1
        if state in ("working", "queued", "blocked"):
            counts[state] += 1

    artifacts_out = []
    for m in mappings:
        task = m["task"]
        if task is None:
            continue
        agent_id = m["agent_id"]
        agent_name = _s(gc._display_name(agent_id))
        task_id = m["task_id"]
        kind = m["kind"]
        group_message_id = m["group_message_id"]
        for art in artifact_service.list_artifacts(task) or []:
            a = {
                k: (_s(v) if isinstance(v, str) else v)
                for k, v in _row_dict(art).items()
            }
            status = _s(a.get("status"))
            if (status or "").lower() != "completed":
                continue
            artifact_id = _s(a.get("artifact_id"))
            created_at = _s(a.get("created_at"))
            a["artifact_id"] = artifact_id
            a["status"] = status
            a["created_at"] = created_at
            link = f"/tasks/{task_id}/artifacts/{artifact_id}"
            source_link = (
                f"/group-chats/{chat_id}/timeline#{group_message_id}"
                if group_message_id else link
            )
            a.update({
                "agent_id": agent_id,
                "agent_name": agent_name,
                "task_kind": kind,
                "group_message_id": group_message_id,
                "link": link,
                "source_link": source_link,
            })
            artifacts_out.append(a)

    artifacts_out.sort(
        key=lambda a: (a.get("created_at") or "", a.get("artifact_id") or "")
    )
    counts["artifacts"] = len(artifacts_out)

    return {
        "chat_id": _s(chat_id),
        "name": _s(chat.get("name")),
        "goal": goal,
        "final": final,
        "relay_policy": relay_policy,
        "members": members,
        "artifacts": artifacts_out,
        "counts": counts,
    }