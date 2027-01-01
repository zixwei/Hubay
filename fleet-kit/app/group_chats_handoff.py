# --- handoff ---------------------------------------------------------------


def handoff(tenant_id, chat_id, from_task_id, to_agent_id, note, client_key, auth):
    """POST /group-chats/{id}/handoffs (spec §3.4). Only the owner starts a
    handoff, inside the chat. Rules follow /tasks/{id}/relay: the source
    must be one of this chat's mapped tasks and completed; the target must
    be a current, Active member other than the source's agent; budget is
    checked before anything is created. The new task carries group_id =
    chat_id and relayed_from_task_id = source (so task.relayed fires as for
    a relay), body = note + the source report + its COMPLETED artifacts.
    The existing /relay route is untouched (it still writes group_id=None).
    The receiving member is the new task's main chat (§1 unchanged)."""
    chat = _get_chat_or_404(tenant_id, chat_id)
    key = _derived_handoff_key(chat_id, client_key)
    existing = orchestration.find_dispatched_task(tenant_id, key)
    if existing is not None and db.get_group_chat_task(chat_id, existing["task_id"]):
        task = dict(existing)
        task["stored"] = False
        _audit_dispatch(tenant_id, task, task["agent_id"], auth, chat_id, None,
                        kind="handoff", extra={"relayed_from_task_id": from_task_id})
        audit.record(tenant_id, "group.handoff", chat_id, {
            "chat_id": chat_id, "from_task_id": task.get("relayed_from_task_id"),
            "task_id": task["task_id"], "to_agent_id": task["agent_id"],
            "stored": False, "principal": audit.principal(auth),
        })
        return {"task": task, "relayed_from": task.get("relayed_from_task_id"),
                "artifacts": [], "stored": False}
    if note is not None and len(note) > TEXT_MAX_LENGTH:
        raise ValueError(f"note must be at most {TEXT_MAX_LENGTH} characters")
    mapping = db.get_group_chat_task(chat_id, from_task_id)
    source = db.get_task(from_task_id) if mapping else None
    if source is None or source["tenant_id"] != tenant_id:
        raise ValueError("source task is not a task of this group chat")
    if source["status"] != "completed":
        raise ValueError("task not completed")
    if to_agent_id not in _current_member_ids(chat_id):
        raise ValueError(f"agent {to_agent_id} is not a member of this group chat")
    if to_agent_id == source["agent_id"]:
        raise ValueError("handoff target must differ from the source task's agent")
    agent = db.get_agent(to_agent_id, tenant_id=tenant_id)
    if not agent or agent["status"] != "Active":
        status = agent["status"] if agent else "missing"
        raise ValueError(f"agent {to_agent_id} is {status}, not Active")
    task_class = source["task_class"] if source["task_class"] in (
        "REQUIRED", "NON_ESSENTIAL") else GROUP_TASK_CLASS
    task_id = str(uuid.uuid4())
    completed = [a for a in artifact_service.list_artifacts(source)
                 if a["status"] == "COMPLETED"]
    body = render_handoff_body(chat, source, completed, note)
    task = orchestration.create_task(
        tenant_id, to_agent_id,
        f"{chat['name']} · 转交: {source['title']}"[:200],
        created_by_agent_id=None,
        task_class=task_class,
        task_id=task_id,
        group_id=chat_id,
        relayed_from_task_id=source["task_id"],
        body=body,
        client_idempotency_key=key,
    )
    # The mapping row and the group.handoff event share one transaction and
    # are written only once: a retry after a crash between create_task and
    # here still lands both, a later retry lands neither again.
    envelope = _envelope(tenant_id, chat_id, "group.handoff", {
        "chat_id": chat_id, "from_task_id": source["task_id"],
        "task_id": task["task_id"], "to_agent_id": to_agent_id,
    })
    db.insert_group_chat_task(chat_id, task["task_id"], to_agent_id, "handoff", None,
                              db.now_iso(), envelope=envelope)
    stored = task.get("stored", True)
    _audit_dispatch(tenant_id, task, to_agent_id, auth, chat_id, None, kind="handoff",
                    extra={"relayed_from_task_id": source["task_id"]})
    audit.record(tenant_id, "group.handoff", chat_id, {
        "chat_id": chat_id, "from_task_id": source["task_id"],
        "task_id": task["task_id"], "to_agent_id": to_agent_id,
        "artifact_count": len(completed), "stored": stored,
        "principal": audit.principal(auth),
    })
    return {"task": task, "relayed_from": source["task_id"], "artifacts": completed,
            "stored": stored}


def render_handoff_body(chat, source, completed_artifacts, note):
    report = None
    if source.get("report_message_id"):
        msg = db.get_message_by_id(source["report_message_id"])
        if msg:
            report = _message_text(msg["payload"])
    lines = [f"[群聊转交] {chat['name']} ({chat['chat_id']})"]
    if note:
        lines.append("主人附言:")
        lines.append(note)
    lines.append(f"源任务: {source['title']} ({source['task_id']}) · 执行成员 "
                 f"{_display_name(source['agent_id'])} ({source['agent_id']})")
    lines.append("源任务报告:")
    lines.append(report if report else "(源任务没有报告)")
    if completed_artifacts:
        lines.append("源任务产物 (COMPLETED):")
        for a in completed_artifacts:
            lines.append(
                f"- {a['artifact_id']} · {a['content_type']} · {a['total_size']} B · "
                f"/tasks/{source['task_id']}/artifacts/{a['artifact_id']}"
            )
    else:
        lines.append("源任务产物: 无")
    return "\n".join(lines)
