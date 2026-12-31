# --- tasks router split part (move-only, 2026-12-31): tasks_create.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 59-489); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
def _rest_confirm(auth, tenant_id, tool, operation, target, reason,
                  approval_id):
    """CONFIRM gate for agent-credential REST variants (F3 parity with
    MCP): consume a granted approval bound to the exact payload and
    exact requester, or 403 with the pending approval id. Tenant and
    operator credentials are the human authority and are not gated
    here; callers only invoke this for agent credentials."""
    # #dr55ju: track this CONFIRM request (4h reminders, 24h timeout)
    # before the real gate. Tracking failure is fail-closed: a write
    # we cannot track for timeout/reminder does not proceed.
    try:
        _req = _CARDS_CONFIRM.confirm_gate(
            tenant_id=tenant_id, operation=operation, target=target,
            # approval_id excluded: pending and granted calls for the
            # same payload must resolve to the same tracked req.
            args={"tool": tool, "operation": operation, "target": target, "reason": reason, "requester": auth["agent_id"]},
            requester=auth["agent_id"], assignee=tenant_id,
            approval_id=approval_id)
        if approval_id:
            # R-01 fail-closed decide before the grant is consumed:
            # hook verifies the real approval row is granted to this
            # tenant/requester; rejection leaves the grant untouched.
            _decided = _CARDS_CONFIRM.decide_confirm(
                _req["req_id"], tenant_id)
            if _decided.get("state") != "confirmed":
                raise HTTPException(
                    status_code=403,
                    detail={"error": "r01_rejected",
                            "cards_req_id": _req["req_id"]})
    except HTTPException:
        raise
    except Exception:
        logger.exception("cards confirm_gate failed")
        raise HTTPException(status_code=403,
                            detail={"error": "cards_confirm_unavailable"})
    try:
        return policy_gate.enforce_confirm(
            tenant_id=tenant_id, requested_by=auth["agent_id"], tool=tool,
            operation=operation, target=target, reason=reason,
            approval_id=approval_id)
    except policy_gate.PolicyRefusal as exc:
        raise HTTPException(status_code=403, detail=exc.payload)




class TaskIn(BaseModel):
    agent_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    # T10: task class fixed at creation (REQUIRED / NON_ESSENTIAL). Default
    # REQUIRED so task bodies written before T10 keep working unchanged.
    task_class: str = "REQUIRED"
    work_kind: str | None = None
    project_id: str | None = None
    # #k0v13z (whitepaper v1.1 §7.3, design §2.2): atomic dispatch. When
    # body is set, the task body message (event_type task.body) is written
    # in the same transaction as the task, so there is never a task
    # without its body. Empty/omitted = previous behaviour exactly.
    body: str | None = None
    # #k0v13z (design §2.4): the dispatcher's stable retry key. A retry
    # with the same key in the same tenant (7 days) returns the original
    # task with stored=false instead of creating a duplicate. Use a NEW key
    # for a new dispatch (including re-dispatching a failed task).
    client_idempotency_key: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$"
    )
    # Realtime step 2 wake level: urgent wakes now, normal batches to
    # the assignee's next heartbeat / long-poll watch, notice is
    # ledger-only and never pushed. None (omitted) resolves by sender
    # in _resolve_wake_level: console/owner urgent, agent normal.
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    # #qsbm6z: what the dispatcher will accept as done, stored on the
    # task and visible to the assignee; parent_task_id links a chain
    # dispatch (depth-capped) to the task it was dispatched from.
    acceptance_criteria: str = Field(default="", max_length=4000)
    parent_task_id: str | None = Field(default=None, max_length=128)
    # Granted CONFIRM approval id; required for agent-credential
    # urgent dispatch (policy tiers, docs/mcp-approval-tiers.md).
    approval_id: str | None = None


class BatchTaskIn(BaseModel):
    group_id: str | None = None
    tasks: list[TaskIn] = Field(min_length=1)
    approval_id: str | None = None


class RelayTaskIn(BaseModel):
    agent_id: str = Field(min_length=1)
    title: str | None = None
    task_class: str | None = None
    # None (omitted) resolves by sender in _resolve_wake_level:
    # owner/console urgent, agent normal (gap 3, same as TaskIn).
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    approval_id: str | None = None


def _validate_task_project(
    tenant_id: str,
    project_id: str | None,
    assignee_agent_id: str,
    auth: dict,
) -> str | None:
    clean_project_id = (project_id or "").strip() or None
    if clean_project_id is None:
        return None
    proj = db.get_project(tenant_id, clean_project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    if proj.get("archived"):
        raise HTTPException(status_code=409, detail="project is archived and read-only")
    if (
        auth.get("auth_kind") == "agent"
        and auth.get("agent_id") not in proj["member_agent_ids"]
    ):
        raise HTTPException(status_code=403, detail="not a member of this project")
    if assignee_agent_id not in proj["member_agent_ids"]:
        raise HTTPException(
            status_code=403,
            detail="assignee agent is not a member of this project",
        )
    return clean_project_id


_OUTBOX_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


@router.post("/tasks")
def create_task(body: TaskIn, request: Request,
                auth=Depends(require_task_auth)):
    # #3 thin-client B1: desktop offline-outbox replay is marked with
    # X-Octopus-Offline-Replay: 1. Only that entrance requires a canonical
    # UUIDv4 client_idempotency_key; internal derived keys are unaffected.
    # Tenant always comes from server auth, never the request body.
    offline_replay = request.headers.get("x-octopus-offline-replay") == "1"
    if offline_replay and not _OUTBOX_UUID_RE.match(
            body.client_idempotency_key or ""):
        raise HTTPException(status_code=400,
                            detail="outbox_key_must_be_uuid_v4")
    # #k0v13z dispatch contract (whitepaper v1.1 §7.3): POST /tasks IS the
    # async dispatch. A 200 means the dispatch was accepted and the task is
    # `submitted`; it returns right after validation + the create
    # transaction and never waits for (or triggers) the assignee's work.
    # Callers must NOT wait for a terminal state: progress messages,
    # completion and failure come back only as Channel C pushes
    # (task.message / task.status.changed, matched by task_id). The only
    # legal read afterwards is a single catch-up at a recovery point
    # (GET /events?since= or one GET /tasks/{id}), never a polling loop.
    # An agent credential may create tasks in its own tenant; that agent is
    # recorded as the creator (it may later cancel the task, nothing more).
    # #qsbm6z (supersedes Q2/P1-1b): same-tenant agents dispatch to each
    # other by default; the AI_FLEET_TASK_DELEGATION whitelist no longer
    # gates this. The gate is check_agent_dispatch below (owner
    # can_dispatch switch + rate limit + chain depth cap, with the
    # parent inferred server-side when parent_task_id is omitted).
    # Tenant and operator credentials are not subject to that gate. A
    # 403 here is recorded as request.denied by the exception handler
    # (no manual audit).
    # Operator (cross-tenant): the task lives in the assignee agent's tenant,
    # resolved with a global registry lookup; no agents live in "sys:operator".
    if auth.get("auth_kind") == "operator":
        agent = registry.get_agent(body.agent_id)
        if not agent:
            raise HTTPException(status_code=400, detail=f"agent {body.agent_id} not found")
        tenant_id = agent["tenant_id"]
    else:
        tenant_id = auth["tenant_id"]
    wake_level = _resolve_wake_level(body.level, auth.get("agent_id"))
    clean_project_id = _validate_task_project(tenant_id, body.project_id, body.agent_id, auth)
    dispatch_depth = 0
    effective_parent_id = body.parent_task_id
    if auth.get("auth_kind") == "agent":
        # #qsbm6z: same-tenant agents dispatch to each other by default
        # (issued key or env key alike); the owner's can_dispatch switch,
        # the rate limit and the chain depth cap are the gate. The gate
        # runs before the idempotency-key lookup below, so a replayed
        # key never bypasses a since-disabled can_dispatch.
        try:
            dispatch_depth, effective_parent_id = \
                orchestration.check_agent_dispatch(
                    tenant_id, auth.get("agent_id"), body.agent_id,
                    parent_task_id=body.parent_task_id)
        except orchestration.DispatchDenied as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
    # T10: over-budget refusal happens BEFORE any side effect (no task, no
    # message, no metering). The task id is generated here so the pause event
    # and the task (when created) share it; the 403 response header echoes
    # the trace id so callers can correlate the pause event.
    if body.task_class not in ("REQUIRED", "NON_ESSENTIAL"):
        raise HTTPException(status_code=400, detail="invalid task_class")
    task_id = str(uuid.uuid4())
    # #k0v13z (design §2.4): a retried dispatch (same tenant + same key)
    # returns the original task with stored=false -- after every gate
    # above has passed, so the gates are never bypassed. Lookup is scoped
    # to this tenant: another tenant's identical key is simply a new key.
    if body.client_idempotency_key:
        existing = orchestration.find_dispatched_task(
            tenant_id, body.client_idempotency_key
        )
        if existing is not None:
            # #3 B1: same key, different content on outbox replay is a
            # visible conflict (failure zone), never a silent drop/merge.
            if offline_replay and (
                    existing.get("agent_id") != body.agent_id
                    or existing.get("title") != body.title):
                raise HTTPException(
                    status_code=409, detail="outbox_key_content_conflict")
            task = dict(existing)
            task["stored"] = False
            _audit_task_create(tenant_id, task, body.agent_id, auth)
            return task
    # Server-side can_accept gate (quota window / suspended / pending):
    # the UI validator is only a hint, API/CLI dispatch is blocked here.
    # Idempotent retries returned above never reach this gate.
    _assert_member_can_accept(tenant_id, body.agent_id)
    consumed_approval = None
    # Auto-skill injection (#311) runs after the CONFIRM gate above so a
    # refused approval never triggers a Skillpedia search; the approval
    # payload binds the caller's original body/title, the injected block
    # is platform-generated from that bound text.
    augmented_body = auto_skill.augment_body(
        body.body or None, body.body or body.title)
    try:
        task = orchestration.create_task(
            tenant_id, body.agent_id, body.title,
            created_by_agent_id=auth.get("agent_id"),
            task_class=body.task_class,
            task_id=task_id,
            body=augmented_body,
            client_idempotency_key=body.client_idempotency_key,
            level=wake_level,
            acceptance_criteria=body.acceptance_criteria,
            parent_task_id=effective_parent_id,
            dispatch_depth=dispatch_depth,
            project_id=clean_project_id,
        )
    except ValueError as e:
        _rest_burn(auth, tenant_id, "send_task", consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    if auth.get("auth_kind") == "agent" and task.get("stored", True):
        orchestration.record_agent_dispatch(
            tenant_id, auth.get("agent_id"), body.agent_id,
            "task", task["task_id"])
    _audit_task_create(tenant_id, task, body.agent_id, auth)
    if body.agent_id != auth.get("agent_id"):
        wake_notify.notify(tenant_id, body.agent_id, "task_assigned",
                           task_id=task["task_id"],
                           sender_agent_id=auth.get("agent_id"),
                           level=wake_level)
        adapter_service.maybe_auto_invoke(
            tenant_id, body.agent_id,
            reason="task_assigned",
            prompt=augmented_body or body.title,
            task_id=task["task_id"],
            sender_agent_id=auth.get("agent_id"),
            level=wake_level,
        )
    return task




def _audit_task_create(tenant_id, task, agent_id, auth):
    """One audit entry per dispatch call. A retry that folded into an
    existing task (stored=false) is audited as task.create.duplicate,
    mirroring message.duplicate."""
    stored = task.get("stored", True)
    detail = {
        "task_id": task["task_id"],
        "agent_id": agent_id,
        "created_by_agent_id": auth.get("agent_id"),
        "trace_id": task["trace_id"],
        # #qsbm6z: full dispatch audit -- who dispatched to whom, the
        # chain depth and a title summary (never the body).
        "dispatch_depth": task.get("dispatch_depth", 0),
        "parent_task_id": task.get("parent_task_id"),
        "project_id": task.get("project_id"),
        "acceptance_criteria": (task.get("acceptance_criteria") or "")[:500],
        "title_summary": (task.get("title") or "")[:200],
        "principal": audit.principal(auth),
    }
    if "stored" in task:
        detail["stored"] = stored
    audit.record(
        tenant_id,
        "task.create" if stored else "task.create.duplicate",
        task["task_id"],
        detail,
    )
    if stored:
        # The dispatch body (task.body) is a real message on the task;
        # without a message.send entry the T09 correlation check counts
        # it unattributed (found by the two-agent real-Hub demo). A
        # folded retry (stored=false) must not re-audit it.
        for msg in bus.list_for_task(task["task_id"]):
            if msg.get("event_type") != "task.body":
                continue
            audit.record(
                tenant_id,
                "message.send",
                task["task_id"],
                {
                    "task_id": task["task_id"],
                    "message_id": msg["message_id"],
                    "event_type": "task.body",
                    "sender_agent_id": msg.get("sender_agent_id"),
                    "recipient_agent_id": msg.get("recipient_agent_id"),
                    "trace_id": msg.get("trace_id"),
                    "correlation_id": msg.get("correlation_id"),
                    "stored": True,
                    "principal": audit.principal(auth),
                    "send_as_sender_agent_id": msg.get("sender_agent_id"),
                },
            )


@router.post("/tasks/batch")
def create_batch(body: BatchTaskIn, auth=Depends(require_task_auth)):
    group_id = body.group_id if body.group_id is not None else str(uuid.uuid4())
    # Phase 1: validate ALL subtasks first; create nothing on any failure.
    # Order per subtask mirrors single POST /tasks: resolve tenant,
    # dispatch gate (before existence), task_class, budget, then
    # existence + Active (same check as orchestration.create_task).
    resolved = []
    for subtask in body.tasks:
        if auth.get("auth_kind") == "operator":
            agent = registry.get_agent(subtask.agent_id)
            if not agent:
                raise HTTPException(status_code=400, detail=f"agent {subtask.agent_id} not found")
            tenant_id = agent["tenant_id"]
        else:
            tenant_id = auth["tenant_id"]
        clean_project_id = _validate_task_project(
            tenant_id, subtask.project_id, subtask.agent_id, auth
        )
        dispatch_depth = 0
        effective_parent_id = subtask.parent_task_id
        if auth.get("auth_kind") == "agent":
            try:
                dispatch_depth, effective_parent_id = \
                    orchestration.check_agent_dispatch(
                        tenant_id, auth.get("agent_id"), subtask.agent_id,
                        parent_task_id=subtask.parent_task_id,
                        extra_pending=len(resolved))
            except orchestration.DispatchDenied as exc:
                raise HTTPException(status_code=exc.status,
                                    detail=exc.detail)
        if subtask.task_class not in ("REQUIRED", "NON_ESSENTIAL"):
            raise HTTPException(status_code=400, detail="invalid task_class")
        task_id = str(uuid.uuid4())
        existing = orchestration.db.get_agent(subtask.agent_id, tenant_id=tenant_id)
        if not existing:
            raise HTTPException(status_code=400, detail=f"agent {subtask.agent_id} not found")
        if existing["status"] != "Active":
            raise HTTPException(
                status_code=400,
                detail=f"agent {subtask.agent_id} is {existing['status']}, not Active",
            )
        # Phase 1 also pre-checks per-subtask cost acceptance (phase 2
        # re-checks at creation), so a cost refusal lands before any
        # subtask is created and before a CONFIRM grant is consumed,
        # instead of mid-batch after earlier subtasks exist. A subtask
        # whose idempotency key already maps to a task creates nothing
        # in phase 2, so it needs no cost check.
        already = (
            orchestration.find_dispatched_task(
                tenant_id, subtask.client_idempotency_key)
            if subtask.client_idempotency_key else None)
        if already is None:
            _assert_member_can_accept(tenant_id, subtask.agent_id)
        resolved.append((tenant_id, subtask, task_id, dispatch_depth,
                         effective_parent_id, clean_project_id))
    consumed_approval = None
    # Phase 2: only now create all, in request order, one audit per subtask.
    # #k0v13z: each subtask may carry body / client_idempotency_key and is
    # dispatched atomically on its own (task + body in one transaction);
    # a subtask whose key already maps to a task in this tenant returns
    # that task with stored=false.
    created = []
    for tenant_id, subtask, task_id, dispatch_depth, effective_parent_id, clean_project_id in resolved:
        existing = None
        if subtask.client_idempotency_key:
            existing = orchestration.find_dispatched_task(
                tenant_id, subtask.client_idempotency_key
            )
        if existing is not None:
            task = dict(existing)
            task["stored"] = False
        else:
            try:
                _assert_member_can_accept(tenant_id, subtask.agent_id)
            except HTTPException:
                _rest_burn(auth, auth["tenant_id"], "send_task_batch",
                             consumed_approval)
                raise
            try:
                task = orchestration.create_task(
                    tenant_id, subtask.agent_id, subtask.title,
                    created_by_agent_id=auth.get("agent_id"),
                    task_class=subtask.task_class,
                    task_id=task_id,
                    group_id=group_id,
                    body=auto_skill.augment_body(subtask.body or None, subtask.body or subtask.title),
                    client_idempotency_key=subtask.client_idempotency_key,
                    level=_resolve_wake_level(subtask.level, auth.get("agent_id")),
                    acceptance_criteria=subtask.acceptance_criteria,
                    parent_task_id=effective_parent_id,
                    dispatch_depth=dispatch_depth,
                    project_id=clean_project_id,
                )
            except ValueError as e:
                _rest_burn(auth, auth["tenant_id"], "send_task_batch",
                             consumed_approval)
                raise HTTPException(status_code=400, detail=str(e))
        if auth.get("auth_kind") == "agent" and task.get("stored", True):
            orchestration.record_agent_dispatch(
                tenant_id, auth.get("agent_id"), subtask.agent_id,
                "task_batch", task["task_id"])
        _audit_task_create(tenant_id, task, subtask.agent_id, auth)
        if task.get("stored", True) and subtask.agent_id != auth.get("agent_id"):
            wake_notify.notify(tenant_id, subtask.agent_id, "task_assigned",
                               task_id=task["task_id"],
                               sender_agent_id=auth.get("agent_id"),
                               level=_resolve_wake_level(subtask.level, auth.get("agent_id")))
        created.append(task)
    return {"group_id": group_id, "tasks": created}


