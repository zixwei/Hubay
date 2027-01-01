def advance(run_id):
    """Drive a run as far as it can go right now. Idempotent and safe to
    call at any time: every state change is a compare-and-set, and every
    dispatch carries a per-attempt idempotency key."""
    # Each pass either changes state or returns; a 4-step run needs at
    # most a handful of passes. The bound only guards against a bug.
    for _ in range(32):
        run = db.get_workflow_run(run_id)
        if run is None or run["status"] in RUN_FINAL:
            return
        workflow = _run_workflow(run)
        steps = db.list_workflow_steps(run_id)
        index = _safe_int(run.get("current_step_index"), -1)
        if workflow is None or not 0 <= index < len(steps) \
                or index >= len(workflow["steps"]):
            return
        step = steps[index]
        if _safe_int(step.get("step_order"), 0) != index + 1:
            return
        step_def = workflow["steps"][index]
        if step["status"] in (STEP_PENDING, STEP_NEEDS_APPROVAL):
            _try_dispatch(run, workflow, steps, step, step_def)
            return
        if step["status"] == STEP_AWAITING_REVIEW:
            if not _settle_review(run, workflow, step, step_def):
                return
            continue
        if step["status"] != STEP_DISPATCHED:
            return
        task = db.get_task(step["current_task_id"]) if step["current_task_id"] else None
        if task is None or task["status"] not in orchestration.TERMINAL_STATUSES:
            return
        if not _settle(run, workflow, step, step_def, task):
            return


def _set_run(run, status, reason, expect_index=None, index=None):
    expect = {"status": run["status"]}
    changes = {"status": status, "status_reason": reason}
    if expect_index is not None:
        expect["current_step_index"] = expect_index
        changes["current_step_index"] = index
    moved = db.update_workflow_run(run["run_id"], expect=expect, changes=changes)
    if moved and status != run["status"]:
        audit.record(run["tenant_id"], "workflow.run.status", run["run_id"], {
            "run_id": run["run_id"],
            "from": run["status"],
            "to": status,
            "reason": reason,
            "principal": ENGINE_PRINCIPAL,
        })
    return moved


def _stop_run(run, step, status, reason):
    _set_run(run, status, f"第 {step['step_order']} 步「{step['name']}」{reason}")


def _guard_reason(run, step_def):
    """Why this step may not be dispatched without an approval, or None."""
    guard = step_def.get("budget_guard") if isinstance(step_def, dict) else None
    guard = guard if isinstance(guard, dict) else {}
    if guard.get("paid"):
        return "付费步骤，派发前需要审批", False
    return None, False


def _try_dispatch(run, workflow, steps, step, step_def):
    order = step["step_order"]
    attempt = step["attempt"] + 1
    reason, over_budget = _guard_reason(run, step_def)
    if reason is not None:
        approval = None
        if step["approval_id"]:
            approval = db.get_approval(step["approval_id"], tenant_id=run["tenant_id"])
        usable = (
            approval is not None
            and approval["operation"] == OP_DISPATCH
            and approval["status"] == "granted"
            and not approval["used"]
        )
        if usable:
            # Single use: the grant authorizes exactly this dispatch. A
            # concurrent caller that loses the consume does nothing.
            if not approvals_service.consume_approval(approval["approval_id"]):
                return
        elif approval is not None and approval["status"] == "pending":
            return
        elif approval is not None and approval["status"] == "denied" and not approval["used"]:
            if db.update_workflow_step(
                run["run_id"], order,
                expect={"status": step["status"], "approval_id": approval["approval_id"]},
                changes={"status": STEP_FAILED, "failure_reason": "派发审批被拒绝"},
            ):
                _stop_run(run, step, RUN_FAILED, "派发审批被拒绝")
            return
        else:
            _request_dispatch_approval(run, step, attempt, reason, over_budget)
            return
    body = _render_body(run, workflow, steps, step, step_def, attempt)
    key = f"wf:{run['run_id']}:{order}:{attempt}"
    try:
        task = orchestration.create_task(
            run["tenant_id"], step["agent_id"],
            f"[工作流] {workflow.get('name')} · 第 {order}/{len(steps)} 步 {step['name']}",
            created_by_agent_id=None,
            task_class=(step_def.get("budget_guard") or {}).get("task_class")
            if isinstance(step_def.get("budget_guard"), dict)
            else "NON_ESSENTIAL",
            group_id=run["run_id"],
            body=body,
            client_idempotency_key=key,
        )
    except ValueError as exc:
        reason = f"派发失败：{exc}"
        if db.update_workflow_step(
            run["run_id"], order,
            expect={"status": step["status"], "attempt": step["attempt"]},
            changes={"status": STEP_FAILED, "failure_reason": reason},
        ):
            _stop_run(run, step, RUN_FAILED, reason)
        return
    task_ids = _loads(step["task_ids"], [], str)
    if task["task_id"] not in task_ids:
        task_ids.append(task["task_id"])
    if not db.update_workflow_step(
        run["run_id"], order,
        expect={"status": step["status"], "attempt": step["attempt"]},
        changes={
            "status": STEP_DISPATCHED,
            "attempt": attempt,
            "current_task_id": task["task_id"],
            "task_ids": json.dumps(task_ids),
        },
    ):
        # A concurrent driver dispatched this attempt first; the key above
        # made both calls resolve to the same task.
        return
    stored = task.get("stored", True)
    audit.record(run["tenant_id"], "task.create" if stored else "task.create.duplicate",
                 task["task_id"], {
                     "task_id": task["task_id"],
                     "agent_id": step["agent_id"],
                     "created_by_agent_id": None,
                     "trace_id": task["trace_id"],
                     "principal": ENGINE_PRINCIPAL,
                     "stored": stored,
                     "workflow_run_id": run["run_id"],
                     "step_order": order,
                     "attempt": attempt,
                 })
    if run["status"] != RUN_RUNNING:
        _set_run(run, RUN_RUNNING, None)
    elif attempt == 1:
        db.update_workflow_run(
            run["run_id"], expect={"status": RUN_RUNNING}, changes={"status_reason": None}
        )


def _request_dispatch_approval(run, step, attempt, reason, over_budget):
    order = step["step_order"]
    tenant_id = run["tenant_id"]
    approval = approvals_service.request_approval(
        tenant_id, OP_DISPATCH, f"{run['run_id']}:{order}",
        run["created_by"] or tenant_id,
        reason=f"工作流 {run['run_id']} 第 {order} 步「{step['name']}」第 {attempt} 次派发：{reason}",
    )
    if not db.update_workflow_step(
        run["run_id"], order,
        expect={"status": step["status"], "attempt": step["attempt"],
                "approval_id": step["approval_id"]},
        changes={"status": STEP_NEEDS_APPROVAL, "approval_id": approval["approval_id"]},
    ):
        return
    audit.record(tenant_id, "approval.request", approval["approval_id"], {
        "tenant_id": tenant_id,
        "operation": OP_DISPATCH,
        "target": approval["target"],
        "workflow_run_id": run["run_id"],
        "step_order": order,
        "principal": ENGINE_PRINCIPAL,
    })
    _set_run(run, RUN_NEEDS_APPROVAL, f"第 {order} 步「{step['name']}」等待审批：{reason}")


