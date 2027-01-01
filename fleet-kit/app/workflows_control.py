class RunConflict(ValueError):
    pass


def _owned_run(run_id, tenant_id):
    run = db.get_workflow_run(run_id)
    if run is None or run["tenant_id"] != tenant_id:
        return None
    return run


def control_run(run_id, tenant_id, action):
    """cancel/pause/resume/retry/delete a run. Returns public run or
    {"deleted": run_id}; None = unknown/cross-tenant; RunConflict = 409."""
    run = _owned_run(run_id, tenant_id)
    if run is None:
        return None
    status = run["status"]
    if action == "delete":
        if status in (RUN_RUNNING, RUN_NEEDS_APPROVAL):
            raise RunConflict("cancel the run before deleting it")
        live = [t for t in db.list_tasks(tenant_id=tenant_id, group_id=run_id)
                if t["status"] not in orchestration.TERMINAL_STATUSES]
        if live:
            raise RunConflict("run still has live tasks; cancel it first")
        if not db.delete_workflow_run(run_id, tenant_id):
            raise RunConflict("run changed concurrently")
        return {"deleted": run_id}
    if action == "cancel":
        if status == RUN_CANCELLED:
            return get_run(run_id, tenant_id)
        if status in (RUN_COMPLETED, RUN_FAILED):
            raise RunConflict(f"run is {status}")
        # CAS the run first so task/approval hooks see a final run and
        # cannot flip it to failed; then stop its live work.
        if not _set_run(run, RUN_CANCELLED, "已取消"):
            raise RunConflict("run changed concurrently")
        for step in db.list_workflow_steps(run_id):
            if step.get("approval_id"):
                db.set_approval_decision(
                    step["approval_id"], "denied", "system:workflow-cancel",
                    db.now_iso(), "workflow run cancelled",
                    tenant_id=tenant_id)
        for task in db.list_tasks(tenant_id=tenant_id, group_id=run_id):
            if task["status"] in orchestration.TERMINAL_STATUSES:
                continue
            try:
                orchestration.transition(
                    task["task_id"], "cancelled",
                    reason="workflow run cancelled",
                    acting_agent_id="console")
            except (ValueError, orchestration.TransitionConflict):
                pass
        return get_run(run_id, tenant_id)
    if action == "pause":
        if status == RUN_PAUSED:
            if run.get("status_reason") == USER_PAUSE_REASON:
                return get_run(run_id, tenant_id)
            raise RunConflict(
                "run was handed to a human (已转人工), not user-paused")
        if status != RUN_RUNNING:
            raise RunConflict(f"only running runs pause (now {status})")
        if not _set_run(run, RUN_PAUSED, USER_PAUSE_REASON):
            raise RunConflict("run changed concurrently")
        return get_run(run_id, tenant_id)
    if action == "resume":
        if status != RUN_PAUSED:
            raise RunConflict(f"only paused runs resume (now {status})")
        if run.get("status_reason") != USER_PAUSE_REASON:
            # Escalate-paused (转人工), not a user pause: the step
            # failed for good and advance() would strand the run in
            # running forever. Human takeover is not resumable.
            raise RunConflict(
                "run was handed to a human after a failed step; "
                "retry or cancel it instead")
        if _run_workflow(run) is None:
            raise RunConflict("workflow template is gone; cannot resume")
        steps = db.list_workflow_steps(run_id)
        index = _safe_int(run.get("current_step_index"), 0)
        if 0 <= index < len(steps) and steps[index]["status"] == STEP_FAILED:
            raise RunConflict(
                "current step failed; retry or cancel it instead")
        if not _set_run(run, RUN_RUNNING, None):
            raise RunConflict("run changed concurrently")
        advance(run_id)
        return get_run(run_id, tenant_id)
    if action == "retry":
        if status != RUN_FAILED:
            raise RunConflict(f"only failed runs retry (now {status})")
        if _run_workflow(run) is None:
            raise RunConflict("workflow template is gone; cannot retry")
        steps = db.list_workflow_steps(run_id)
        index = _safe_int(run.get("current_step_index"), 0)
        if not 0 <= index < len(steps):
            raise RunConflict("run has no current step")
        step = steps[index]
        if step["status"] != STEP_FAILED:
            raise RunConflict(
                f"only a failed step retries (now {step['status']})")
        # Run CAS first: a concurrent retry loses here before touching
        # the step. failure_reason is kept: the next attempt's body
        # carries it (G-11, change something). attempt is kept too:
        # the dispatch idempotency key embeds it.
        if not _set_run(run, RUN_RUNNING, None):
            raise RunConflict("run changed concurrently")
        if not db.update_workflow_step(
                run_id, step["step_order"],
                expect={"status": STEP_FAILED},
                changes={"status": STEP_PENDING, "approval_id": None,
                         "current_task_id": None}):
            _set_run({**run, "status": RUN_RUNNING}, RUN_FAILED,
                     run.get("status_reason"))
            raise RunConflict("step changed concurrently")
        advance(run_id)
        return get_run(run_id, tenant_id)
    raise RunConflict(f"unknown action {action}")
