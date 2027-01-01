# --- tasks router split part (move-only, 2026-12-31): tasks_manage.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 671-985); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
# --- #wff3cu: task archive / delete (tenant credential only) ---

class TaskBatchIn(BaseModel):
    task_ids: list[str]


def _archive_one(task_id: str, tenant_id: str, archived: bool) -> bool:
    task = db.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        return False
    if bool(task.get("archived_at")) == archived:
        return True  # idempotent: no state change, no audit row
    db.set_task_archived(task_id, db.now_iso() if archived else None)
    audit.record(tenant_id, "task.archive" if archived else "task.unarchive",
                 task_id, {"title": task["title"], "status": task["status"]})
    return True


def _delete_one(task_id: str, tenant_id: str) -> bool:
    task = db.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        return False
    if not db.delete_task(task_id):
        return False
    audit.record(tenant_id, "task.delete", task_id,
                 {"title": task["title"], "status": task["status"],
                  "agent_id": task["agent_id"]})
    return True


@router.post("/tasks/{task_id}/archive")
def archive_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _archive_one(task_id, auth["tenant_id"], True):
        raise HTTPException(status_code=404, detail="task not found")
    return db.get_task(task_id)


@router.post("/tasks/{task_id}/unarchive")
def unarchive_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _archive_one(task_id, auth["tenant_id"], False):
        raise HTTPException(status_code=404, detail="task not found")
    return db.get_task(task_id)


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _delete_one(task_id, auth["tenant_id"]):
        raise HTTPException(status_code=404, detail="task not found")
    return {"deleted": task_id}


# --- Task edit / assign (audit S1 + section2 dedupe, #474 merge) ---
# One survivor each: PATCH /tasks/{id} (title/body/acceptance) and
# POST /tasks/{id}/assign (reassign semantics: status reset,
# ledger + delivery in one transaction). Permission is the stricter
# side: tenant (owner) key, or the agent who created the task. A
# participant who is not the creator (incl. the assignee) gets 403;
# a non-participant agent and any cross-tenant id get the same 404
# as GET /tasks/{id}, so existence never leaks. Archived or
# terminal (completed/failed/cancelled) tasks are 409.

class TaskPatchIn(BaseModel):
    title: str | None = Field(default=None, max_length=512)
    body: str | None = Field(default=None, max_length=20000)
    acceptance_criteria: str | None = Field(default=None, max_length=5000)


class TaskAssignIn(BaseModel):
    agent_id: str = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=2000)
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")


def _task_for_edit(auth, task_id: str) -> dict:
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        if not _is_task_participant(task, agent_id):
            raise HTTPException(status_code=404, detail="task not found")
        if task.get("created_by_agent_id") != agent_id:
            raise HTTPException(
                status_code=403,
                detail="only the owner or the task creator may edit "
                       "or reassign this task")
    if task.get("archived_at"):
        raise HTTPException(status_code=409, detail="task archived")
    if str(task["status"]).lower() in db.TERMINAL_TASK_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"task is {task['status']} (terminal); completed "
                   "tasks move on via relay, terminal tasks cannot "
                   "be edited or reassigned")
    return task


@router.patch("/tasks/{task_id}")
def edit_task(task_id: str, body: TaskPatchIn,
              auth=Depends(require_api_key)):
    """Edit title/acceptance (row) and/or body (appended task.body
    message; original stays in history) of a non-terminal task."""
    task = _task_for_edit(auth, task_id)
    title = mcp_policy.clean_surrogates(body.title).strip() \
        if body.title is not None else None
    text = mcp_policy.clean_surrogates(body.body).strip() \
        if body.body is not None else None
    acceptance = mcp_policy.clean_surrogates(
        body.acceptance_criteria) \
        if body.acceptance_criteria is not None else None
    fields = {}
    if title:
        fields["title"] = title
    if acceptance is not None:
        fields["acceptance_criteria"] = acceptance
    if not fields and not text:
        raise HTTPException(
            status_code=400,
            detail="nothing to update: pass a non-empty title, "
                   "body or acceptance_criteria")
    changed = []
    if fields:
        updated, err = db.update_task_fields(
            auth["tenant_id"], task_id, fields)
        if err == "terminal":
            raise HTTPException(status_code=409,
                                detail="task became terminal")
        if updated is None:
            raise HTTPException(status_code=404, detail="task not found")
        task = updated
        changed.extend(sorted(fields))
    if text:
        sender = auth.get("agent_id") or "console"
        result = bus.send(
            tenant_id=auth["tenant_id"],
            sender_agent_id=sender,
            recipient_agent_id=task["agent_id"],
            task_id=task_id,
            event_type="task.body",
            payload={"text": text, "body_edited": True},
            trace_id=task.get("trace_id"),
            level=_resolve_wake_level(None, sender),
            credential_tenant_id=auth["tenant_id"],
            credential_agent_id=auth.get("agent_id"),
            allow_tenant_sender=auth.get("agent_id") is None,
        )
        changed.append("body")
        if result["stored"] and task["agent_id"] != sender:
            wake_notify.notify(
                auth["tenant_id"], task["agent_id"], "message",
                task_id=task_id, sender_agent_id=sender,
                level=_resolve_wake_level(None, sender))
            adapter_service.maybe_auto_invoke(
                auth["tenant_id"], task["agent_id"], reason="message",
                prompt=text, task_id=task_id, sender_agent_id=sender,
                level=_resolve_wake_level(None, sender))
    audit.record(auth["tenant_id"], "task.edit", task_id, {
        "task_id": task_id, "changed_fields": changed,
        "fields": changed,
        "principal": audit.principal(auth),
    })
    return _with_participants(db.get_task(task_id))


@router.post("/tasks/{task_id}/assign")
def assign_task(task_id: str, body: TaskAssignIn,
                auth=Depends(require_api_key)):
    """Move a non-terminal task to another Active agent in the same
    tenant: status resets to submitted, ledger + dispatch delivery
    land with the flip, the new assignee is woken. Completed tasks
    use relay instead (409 here)."""
    task = _task_for_edit(auth, task_id)
    new_agent_id = mcp_policy.clean_surrogates(body.agent_id).strip()
    agent = db.get_agent(new_agent_id, tenant_id=auth["tenant_id"])
    if not agent or agent.get("status") != "Active":
        raise HTTPException(
            status_code=400,
            detail="agent not found or not Active")
    _assert_member_can_accept(auth["tenant_id"], new_agent_id)
    if task.get("project_id"):
        proj = db.get_project(auth["tenant_id"], task["project_id"])
        if proj is not None and \
                new_agent_id not in proj["member_agent_ids"]:
            raise HTTPException(
                status_code=403,
                detail="new assignee is not a member of this "
                       "task's project")
    actor = auth.get("agent_id") or "console"
    level = _resolve_wake_level(body.level, actor)
    updated, previous = db.reassign_task(
        auth["tenant_id"], task_id, new_agent_id, actor=actor,
        reason=mcp_policy.clean_surrogates(body.reason) or "",
        level=level)
    if updated is None:
        if previous == "same_agent":
            raise HTTPException(
                status_code=400,
                detail="task is already assigned to this agent")
        if previous == "terminal":
            raise HTTPException(status_code=409,
                                detail="task became terminal")
        raise HTTPException(status_code=404, detail="task not found")
    audit.record(auth["tenant_id"], "task.assign", task_id, {
        "task_id": task_id, "from": previous, "to": new_agent_id,
        "from_agent_id": previous, "to_agent_id": new_agent_id,
        "principal": audit.principal(auth),
    })
    wake_notify.notify(auth["tenant_id"], new_agent_id, "task_assigned",
                       task_id=task_id, sender_agent_id=actor,
                       level=level)
    adapter_service.maybe_auto_invoke(
        auth["tenant_id"], new_agent_id, reason="task_assigned",
        prompt=f"Task reassigned to you: {updated['title']}",
        task_id=task_id, sender_agent_id=actor, level=level)
    return _with_participants(updated)


@router.post("/tasks/{task_id}/copy")
def copy_task(task_id: str, auth=Depends(require_tenant_auth)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    _assert_member_can_accept(auth["tenant_id"], task["agent_id"])
    body_text = None
    for message in db.list_messages(task_id):
        payload = message.get("payload")
        if message.get("event_type") == "task.body" \
                and isinstance(payload, dict) \
                and isinstance(payload.get("text"), str):
            body_text = payload["text"]
            break
    copied = orchestration.create_task(
        auth["tenant_id"], task["agent_id"], task["title"],
        body=body_text,
        task_class=task.get("task_class") or "REQUIRED",
        acceptance_criteria=task.get("acceptance_criteria") or "",
        project_id=task.get("project_id"))
    audit.record(auth["tenant_id"], "task.copy", copied["task_id"],
                 {"source_task_id": task_id, "principal": audit.principal(auth)})
    wake_notify.notify(auth["tenant_id"], task["agent_id"], "task_assigned",
                       task_id=copied["task_id"])
    return copied


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, auth=Depends(require_tenant_auth)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if task.get("archived_at"):
        raise HTTPException(status_code=409, detail="task archived")
    if task.get("status") != "failed":
        raise HTTPException(status_code=409, detail="only failed tasks retry")
    _assert_member_can_accept(auth["tenant_id"], task["agent_id"])
    try:
        previous, updated = orchestration.transition(
            task_id, "submitted", reason="retry", acting_agent_id="console")
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    audit.record(auth["tenant_id"], "task.retry", task_id,
                 {"from": previous, "attempt_count": updated.get("attempt_count"),
                  "principal": audit.principal(auth)})
    wake_notify.notify(auth["tenant_id"], task["agent_id"], "task_assigned",
                       task_id=task_id)
    return updated


@router.post("/tasks/batch-archive")
def batch_archive_tasks(body: TaskBatchIn, archived: bool = True,
                        auth=Depends(require_tenant_auth)):
    done = [tid for tid in body.task_ids
            if _archive_one(tid, auth["tenant_id"], archived)]
    return {"archived" if archived else "unarchived": done,
            "skipped": [t for t in body.task_ids if t not in done]}


@router.post("/tasks/batch-delete")
def batch_delete_tasks(body: TaskBatchIn, auth=Depends(require_tenant_auth)):
    done = [tid for tid in body.task_ids
            if _delete_one(tid, auth["tenant_id"])]
    return {"deleted": done,
            "skipped": [t for t in body.task_ids if t not in done]}



# --- Realtime step 1: task ledger + delivery ACK ---

@router.get("/tasks/{task_id}/ledger")
def task_ledger(task_id: str, auth=Depends(require_api_key)):
    """The one chain for a hub task. Same visibility as GET /tasks/{id}:
    tenant sees its own, an agent only tasks it participates in."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return {"task_id": task_id,
            "ledger": db.list_task_ledger(auth["tenant_id"], task_id),
            "deliveries": db.list_deliveries(auth["tenant_id"],
                                             task_id=task_id)}


@router.get("/fleet/tasks/{task_id}/ledger")
def fleet_task_ledger(task_id: str, auth=Depends(require_api_key)):
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return {"task_id": task_id,
            "ledger": db.list_task_ledger(auth["tenant_id"], task_id),
            "deliveries": db.list_deliveries(auth["tenant_id"],
                                             task_id=task_id)}


