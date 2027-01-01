# --- tasks router split part (move-only, 2026-12-31): tasks_dispatch.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 1271-1510); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
@router.post("/tasks/{task_id}/approvals")
def request_sandbox_approval(task_id: str, body: dict = Body(default_factory=dict),
                             auth=Depends(require_api_key)):
    """T15: sandbox approval — policy decision for one operation.

    This is a POLICY-DECISION endpoint only: it evaluates the requested
    operation against the sandbox boundaries and returns whether it is
    allowed. It never runs the operation, and there is no sandbox runner
    here. No runner is NOT a safety pass: the default is deny.

    fs /workspace/<task_id> plus, for grouped tasks, /workspace/shared/<group_id>.
    """
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    operation = body.get("operation") if isinstance(body, dict) else None
    if not isinstance(operation, dict) or not operation.get("kind"):
        raise HTTPException(status_code=400, detail="missing operation")
    try:
        decision = sandbox_service.decide(
            task_id,
            operation,
            limits=body.get("limits") or {},
            tool_allowlist=body.get("tool_allowlist") or [],
            network_allowlist=body.get("network_allowlist") or [],
            group_id=task.get("group_id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not decision["allowed"]:
        # Audit EVERY denial, with the operation and the boundary.
        # Allowed operations are NOT audited. Never echo a credential
        # name: strip "name" for read_env.
        audit_operation = dict(operation)
        if operation.get("kind") == "read_env":
            audit_operation.pop("name", None)
        audit.record(
            auth["tenant_id"],
            "sandbox.denied",
            task_id,
            {
                "task_id": task_id,
                "tenant_id": auth["tenant_id"],
                "operation": audit_operation,
                "boundary": decision["boundary"],
                "reason": decision["reason"],
                "principal": audit.principal(auth),
            },
        )
    return decision


@router.post("/tasks/{task_id}/relay")
def relay_task(task_id: str, body: RelayTaskIn, auth=Depends(require_task_auth)):
    # Resolve the source task. Operator: global lookup (no tenant in the
    # operator credential), tenant = the source task's own tenant.
    # Tenant/agent: tenant-scoped lookup; unknown or cross-tenant id -> 404.
    if auth.get("auth_kind") == "operator":
        source = orchestration.get_task(task_id)
        if not source:
            raise HTTPException(status_code=404, detail="task not found")
        tenant_id = source["tenant_id"]
    else:
        source = _get_task_for_tenant(task_id, auth["tenant_id"])
        tenant_id = source["tenant_id"]
    # Only a completed task may be relayed; nothing is created otherwise.
    if source["status"] != "completed":
        raise HTTPException(status_code=400, detail="task not completed")
    # Resolve the new assignee's tenant. Operator: global registry lookup,
    # mirroring POST /tasks (unknown -> 400). Otherwise the relay stays
    # inside the source task's tenant.
    if auth.get("auth_kind") == "operator":
        agent = registry.get_agent(body.agent_id)
        if not agent:
            raise HTTPException(status_code=400, detail=f"agent {body.agent_id} not found")
        tenant_id = agent["tenant_id"]
    # Agent credential: same dispatch gate as POST /tasks, with the
    # source task as the chain parent (depth cap applies).
    dispatch_depth = int(source.get("dispatch_depth") or 0) + 1
    effective_parent_id = source["task_id"]
    if auth.get("auth_kind") == "agent":
        try:
            dispatch_depth, effective_parent_id = \
                orchestration.check_agent_dispatch(
                    tenant_id, auth.get("agent_id"), body.agent_id,
                    parent_task_id=source["task_id"])
        except orchestration.DispatchDenied as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
    task_class = body.task_class if body.task_class is not None else source["task_class"]
    if task_class not in ("REQUIRED", "NON_ESSENTIAL"):
        raise HTTPException(status_code=400, detail="invalid task_class")
    # Budget check BEFORE any creation. RelayTaskIn carries no work_kind,
    # so none is passed here (work_kind defaults to None).
    follow_up_id = str(uuid.uuid4())
    title = body.title if body.title is not None else f"Relay of {source['title']}"
    wake_level = _resolve_wake_level(body.level, auth.get("agent_id"))
    consumed_approval = None
    # Only COMPLETED artifacts are carried; still-UPLOADING ones are not.
    completed_artifacts = [
        a for a in artifact_service.list_artifacts(source)
        if a["status"] == "COMPLETED"
    ]
    try:
        task = orchestration.create_task(
            tenant_id, body.agent_id, title,
            created_by_agent_id=auth.get("agent_id"),
            task_class=task_class,
            task_id=follow_up_id,
            group_id=None,
            relayed_from_task_id=source["task_id"],
            level=wake_level,
            parent_task_id=effective_parent_id,
            dispatch_depth=dispatch_depth,
        )
    except ValueError as e:
        _rest_burn(auth, tenant_id, "relay_task", consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    audit.record(
        tenant_id,
        "task.create",
        task["task_id"],
        {
            "task_id": task["task_id"],
            "agent_id": body.agent_id,
            "created_by_agent_id": auth.get("agent_id"),
            "trace_id": task["trace_id"],
            "principal": audit.principal(auth),
        },
    )
    if auth.get("auth_kind") == "agent":
        orchestration.record_agent_dispatch(
            tenant_id, auth.get("agent_id"), body.agent_id,
            "task_relay", task["task_id"])
    audit.record(
        tenant_id,
        "task.relay",
        source["task_id"],
        {
            "source_task_id": source["task_id"],
            "follow_up_task_id": task["task_id"],
            "agent_id": body.agent_id,
            "artifact_count": len(completed_artifacts),
            "principal": audit.principal(auth),
        },
    )
    if body.agent_id != auth.get("agent_id"):
        wake_notify.notify(tenant_id, body.agent_id, "task_assigned",
                           task_id=task["task_id"],
                           sender_agent_id=auth.get("agent_id"),
                           level=wake_level)
    return {
        "task": task,
        "relayed_from": source["task_id"],
        "artifacts": completed_artifacts,
    }


class StatusIn(BaseModel):
    status: str = Field(min_length=1)
    reason: str | None = None
    approval_id: str | None = None


@router.post("/tasks/{task_id}/status")
def set_task_status(task_id: str, body: StatusIn, auth=Depends(require_api_key)):
    # F6r-residual: degrade lone surrogates in reason before the
    # approval spend, transition CAS, ledger and audit writes.
    body.reason = mcp_policy.clean_surrogates(body.reason)
    body.status = mcp_policy.clean_surrogates(body.status)
    body.approval_id = mcp_policy.clean_surrogates(body.approval_id)
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if body.status not in orchestration.VALID_TRANSITIONS:
        raise HTTPException(status_code=400, detail=f"unknown status {body.status}")
    # Key split: an agent credential may only move tasks it is assigned to
    # (or cancel tasks it created). See orchestration module docstring.
    if not orchestration.can_request_status(task, auth, body.status):
        raise HTTPException(
            status_code=403,
            detail="this credential may not move this task to that status",
        )
    consumed_approval = None
    if auth.get("agent_id") is not None and body.status == "cancelled":
        if body.status not in orchestration.VALID_TRANSITIONS.get(
                task.get("status"), set()):
            raise HTTPException(
                status_code=400,
                detail=f"cannot move task {task_id} from "
                       f"{task.get('status')} to {body.status}")
        args = {"task_id": task_id, "status": body.status,
                "reason": body.reason or ""}
        consumed_approval = _rest_confirm(
            auth, auth["tenant_id"], "update_task_status",
            "rest.update_task_status",
            mcp_policy.confirm_target("update_task_status", args),
            mcp_policy.confirm_reason("update_task_status", args),
            body.approval_id)
    try:
        # #yrqyzz: acting agent for the push event's sender_agent_id is
        # the caller's own agent id when the credential is an agent key;
        # a tenant/operator key has no acting agent, so it is "console"
        # (legacy issue 3). orchestration.transition() plumbs this through
        # to set_task_status_atomic() so the outbox row lands in the same
        # CAS transaction (legacy issue 2) instead of a second connection.
        acting_agent_id = auth.get("agent_id") or "console"
        previous, task = orchestration.transition(
            task_id, body.status, reason=body.reason, acting_agent_id=acting_agent_id,
        )
    except orchestration.TransitionConflict as e:
        _rest_burn(auth, auth["tenant_id"], "update_task_status",
                     consumed_approval)
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        _rest_burn(auth, auth["tenant_id"], "update_task_status",
                     consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    # Record what this request's compare-and-set wrote (previous ->
    # body.status). task is re-read after the CAS, so a later overlapping
    # transition may already show in task["status"]; that one is audited by
    # its own request.
    detail = {
        "task_id": task_id,
        "from": previous,
        "to": body.status,
        "source": "manual",
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
    }
    if body.reason is not None:
        detail["reason"] = body.reason
    if previous == "failed" and body.status == "submitted":
        detail["attempt_count"] = task.get("attempt_count")
    audit.record(
        auth["tenant_id"],
        "task.status",
        task_id,
        detail,
    )
    # Workflow v0.1: a step task reaching a terminal state drives its run.
    _advance_workflow(task)
    return task


