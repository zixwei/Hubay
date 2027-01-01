def create_run(tenant_id, workflow_id, goal, agents, client_idempotency_key, created_by):
    """POST /workflows/{id}/runs. Returns (run, stored).

    A retry with the same key in the same tenant returns the original run
    with stored=False and dispatches nothing (spec §6 idempotency). Every
    role of the template must be bound to an Active agent of this tenant;
    extra roles are refused (no arbitrary combinations in the pilot).
    A reviewer role must be bound to an agent other than the executor of
    every step it reviews: an agent never reviews its own step.
    """
    workflow = get_workflow(workflow_id, tenant_id)
    if workflow is None:
        raise WorkflowNotFound(f"workflow {workflow_id} not found")
    existing = db.get_workflow_run_by_key(tenant_id, client_idempotency_key)
    if existing is not None:
        if existing["workflow_id"] != workflow_id:
            raise WorkflowConflict(
                "client_idempotency_key already used for another workflow run"
            )
        return get_run(existing["run_id"], tenant_id), False
    goal = (goal or "").strip()
    if not goal:
        raise ValueError("goal must not be empty")
    if len(goal) > GOAL_MAX_LENGTH:
        raise ValueError(f"goal longer than {GOAL_MAX_LENGTH} characters")
    if not isinstance(agents, dict):
        raise ValueError("agents must map each role to an agent_id")
    roles = _roles(workflow)
    unknown = sorted(set(agents) - set(roles))
    if unknown:
        raise ValueError(f"unknown roles for {workflow_id}: {', '.join(unknown)}")
    for role in roles:
        agent_id = agents.get(role)
        if not agent_id:
            raise ValueError(f"role {role} has no agent")
        agent = db.get_agent(agent_id, tenant_id=tenant_id)
        if not agent:
            raise ValueError(f"agent {agent_id} not found")
        if agent["status"] != "Active":
            raise ValueError(f"agent {agent_id} is {agent['status']}, not Active")
    for s in workflow["steps"]:
        reviewer_role = _reviewer_role(s)
        if reviewer_role and agents[reviewer_role] == agents[s["role"]]:
            raise ValueError(
                f"role {reviewer_role} reviews role {s['role']} and must be a different agent"
            )
    run_id = str(uuid.uuid4())
    now = db.now_iso()
    run_row = {
        "run_id": run_id,
        "tenant_id": tenant_id,
        "workflow_id": workflow_id,
        "workflow_version": workflow["version"],
        "goal": goal,
        "bindings": json.dumps({r: agents[r] for r in roles}),
        "status": RUN_RUNNING,
        "current_step_index": 0,
        "created_by": created_by or "",
        "client_idempotency_key": client_idempotency_key,
        "created_at": now,
        "updated_at": now,
        "definition": json.dumps(workflow),
    }
    step_rows = [
        {
            "run_id": run_id,
            "step_order": s["order"],
            "name": s["name"],
            "role": s["role"],
            "agent_id": agents[s["role"]],
            "status": STEP_PENDING,
            "updated_at": now,
        }
        for s in workflow["steps"]
    ]
    stored_run_id, stored = db.insert_workflow_run(run_row, step_rows)
    if not stored:
        # Lost a race with a concurrent retry of the same create.
        return get_run(stored_run_id, tenant_id), False
    advance(run_id)
    return get_run(run_id, tenant_id), True


# --- driving a run ----------------------------------------------------------


def on_task_changed(task):
    """Called after a task status change. Only a terminal task that belongs
    to a run (group_id = run id, same tenant) drives that run."""
    if not task or task.get("status") not in orchestration.TERMINAL_STATUSES:
        return
    run_id = task.get("group_id")
    if not run_id:
        return
    run = db.get_workflow_run(run_id)
    if run is None or run["tenant_id"] != task["tenant_id"]:
        return
    advance(run_id)


def on_approval_decided(approval):
    """Called after an approval decision. Only approvals the engine itself
    requested for the step's current attempt are acted on."""
    if not approval or approval.get("operation") not in WORKFLOW_OPERATIONS:
        return
    run_id, order = _approval_step_ref(approval)
    if run_id is None:
        return
    run = db.get_workflow_run(run_id)
    if run is None or run["tenant_id"] != approval["tenant_id"]:
        return
    if run["status"] in (RUN_COMPLETED, RUN_FAILED, RUN_CANCELLED, RUN_PAUSED):
        # Cancelled/terminal: a late decision must not resurrect or
        # overwrite the run. Paused: decision is recorded; resume()
        # re-advances and settles it then.
        return
    step = db.get_workflow_step(run_id, order)
    if step is None or step["approval_id"] != approval["approval_id"]:
        return
    if approval["operation"] == OP_REVIEW:
        # The decision is applied by advance() (_settle_review), so a
        # reconcile after a lost hook applies it the same way.
        advance(run_id)
        return
    _dr = approval.get("decision_reason") or approval.get("reason")
    note = f"：{_dr}" if _dr else ""
    if approval["operation"] == OP_DISPATCH:
        if approval["status"] == "denied":
            reason = f"派发审批被拒绝{note}"
            if db.update_workflow_step(
                run_id, step["step_order"],
                expect={"status": STEP_NEEDS_APPROVAL, "approval_id": approval["approval_id"]},
                changes={"status": STEP_FAILED, "failure_reason": reason},
            ):
                _stop_run(run, step, RUN_FAILED, reason)
            return
        if approval["status"] == "granted":
            advance(run_id)
        return
    # OP_ESCALATE: the step already failed for good (G-11); a human now
    # either takes over (paused) or confirms the failure (failed). The Hub
    # never retries a third time.
    if run["status"] != RUN_NEEDS_APPROVAL:
        return
    if approval["status"] == "granted":
        _set_run(run, RUN_PAUSED, f"第 {step['step_order']} 步「{step['name']}」已转人工处理{note}")
    elif approval["status"] == "denied":
        _set_run(run, RUN_FAILED, f"第 {step['step_order']} 步「{step['name']}」失败：{step['failure_reason']}")


