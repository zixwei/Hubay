# --- tasks router split part (move-only, 2026-12-31): tasks_lifecycle.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 1511-1674); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
class ReturnTaskIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value):
        # F6r-residual: the length constraints make pydantic reject
        # lone surrogates (string_unicode) before the handler can
        # clean them, and the echoed input then 500d the 422 render.
        # Degrade first; constraints apply to the cleaned form.
        return mcp_policy.clean_surrogates(value)


@router.post("/tasks/{task_id}/return")
def return_task(task_id: str, body: ReturnTaskIn,
                auth=Depends(require_agent_auth)):
    """#qsbm6z: the assignee returns a dispatched task, reason required.

    Lands as cancelled with the reason in failure_reason, a task.return
    audit entry and a ledger row, so the dispatcher sees why on the
    timeline. Only the assignee may return; a terminal task is a 409."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if task["agent_id"] != auth["agent_id"]:
        raise HTTPException(
            status_code=403,
            detail="only the assignee may return this task")
    if task["status"] not in ("submitted", "working"):
        raise HTTPException(
            status_code=409,
            detail=f"task is {task['status']}; only a submitted or "
                   f"working task can be returned")
    reason = mcp_policy.clean_surrogates(body.reason).strip()
    if not reason:
        raise HTTPException(status_code=400, detail="reason is required")
    try:
        previous, updated = orchestration.transition(
            task_id, "cancelled", reason=reason,
            acting_agent_id=auth["agent_id"])
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    from app import dispatch_score as _ds
    _ds.record_task_event(updated, "returned")
    db.record_ledger(
        tenant_id=auth["tenant_id"], task_id=task_id,
        event_type="returned", actor=auth["agent_id"],
        recipient=task.get("created_by_agent_id") or "console",
        detail={"reason": reason, "from": previous},
        idempotency_key=f"return:{auth['tenant_id']}:{task_id}",
        created_at=datetime.now(timezone.utc).isoformat())
    audit.record(auth["tenant_id"], "task.return", task_id, {
        "task_id": task_id, "from": previous, "reason": reason,
        "created_by_agent_id": task.get("created_by_agent_id"),
        "principal": audit.principal(auth),
    })
    if task.get("created_by_agent_id") and \
            task["created_by_agent_id"] != auth["agent_id"]:
        wake_notify.notify(auth["tenant_id"], task["created_by_agent_id"],
                           "task_returned", task_id=task_id,
                           sender_agent_id=auth["agent_id"])
    return updated


class SessionEndedIn(BaseModel):
    outcome: str = Field(min_length=1)


def _audit_derived(auth, task_id, previous, task, outcome, rejected=False):
    """Audit a session-derived transition. Action task.status.derived
    (or .rejected for a late event on a terminal task) keeps derived
    transitions distinguishable from manual task.status overrides in
    the log; correlate_task accepts both as the task's last status."""
    audit.record(
        auth["tenant_id"],
        "task.status.derived.rejected" if rejected else "task.status.derived",
        task_id,
        {
            "task_id": task_id,
            "from": previous,
            "to": None if rejected else task["status"],
            "outcome": outcome,
            "report_message_id": None if rejected else task.get("report_message_id"),
            "rejected": rejected,
            "source": "derived",
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
        },
    )


def _session_auth(task, auth, target_status):
    """Session events use the same key split as manual status moves:
    the assigned agent (or a tenant/admin key) may report them."""
    if not orchestration.can_request_status(task, auth, target_status):
        raise HTTPException(
            status_code=403,
            detail="this credential may not report session events for this task",
        )


@router.post("/tasks/{task_id}/session/started")
def session_started(task_id: str, auth=Depends(require_api_key)):
    """#y8q360 (§7.3): a session starting counts as in progress.

    Called by the agent when its session starts; the Hub derives
    submitted -> working (idempotent when already working). The Hub
    never probes for sessions; the agent reports its own lifecycle.
    """
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    _session_auth(task, auth, "working")
    try:
        from_status, task = orchestration.session_started(
            task_id, acting_agent_id=auth.get("agent_id")
        )
    except orchestration.SessionEventRejected as e:
        _audit_derived(auth, task_id, e.current, task, "started", rejected=True)
        raise HTTPException(status_code=409, detail=str(e))
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Audit only a transition this call actually performed, with the
    # from-state the CAS moved from (#y8q360 rework, issues 2 and 4).
    if from_status is not None:
        _audit_derived(auth, task_id, from_status, task, "started")
    return task


@router.post("/tasks/{task_id}/session/ended")
def session_ended(task_id: str, body: SessionEndedIn, auth=Depends(require_api_key)):
    """#y8q360 (§7.3): a normal session end counts as done, its last
    reply is the report; failed/cancelled ends count as failed/
    cancelled and record no report. Called by the agent when its
    session ends; the Hub only derives, it never probes."""
    if body.outcome not in orchestration.SESSION_OUTCOMES:
        raise HTTPException(status_code=400, detail=f"unknown session outcome {body.outcome}")
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    target = orchestration.SESSION_OUTCOMES[body.outcome]
    _session_auth(task, auth, target)
    try:
        from_status, task = orchestration.session_ended(
            task_id, body.outcome, acting_agent_id=auth.get("agent_id")
        )
    except orchestration.SessionEventRejected as e:
        _audit_derived(auth, task_id, e.current, task, body.outcome, rejected=True)
        raise HTTPException(status_code=409, detail=str(e))
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Audit the from-state the CAS actually moved from, not the snapshot
    # taken before the call (#y8q360 rework, issue 2).
    _audit_derived(auth, task_id, from_status, task, body.outcome)
    # Workflow v0.1: same hook as the manual status route.
    _advance_workflow(task)
    return task


# Opaque ids (UUIDs, W3C trace ids, message ids): bounded, no spaces or
# separators that could be confused with the idempotency-key format.
TRACE_ID_PATTERN = r"^[A-Za-z0-9._-]{1,128}$"


