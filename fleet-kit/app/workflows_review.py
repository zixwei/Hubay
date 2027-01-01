def _advance_past(run, workflow, order):
    """Step `order` passed: complete the run or move to the next step."""
    if order == len(workflow["steps"]):
        _set_run(run, RUN_COMPLETED, None)
        return False
    return _set_run(run, RUN_RUNNING, None,
                    expect_index=run["current_step_index"], index=order)


def _reject(run, step, step_def, expect, task_id, reason, result, retryable,
            extra_changes=None):
    """G-11 for a step attempt that did not pass (mechanical failure, failed
    or cancelled task, or reviewer denial). Returns True when the run
    changed and should be driven again."""
    order = step["step_order"]
    extra = dict(extra_changes or {})
    audit.record(run["tenant_id"], "workflow.step.rejected", run["run_id"], {
        "run_id": run["run_id"], "step_order": order, "task_id": task_id,
        "attempt": step["attempt"], "reason": reason, "principal": ENGINE_PRINCIPAL,
    })
    if retryable and step["attempt"] < _max_attempts(step_def):
        # G-11 retry: back to pending with the reason; the next dispatch
        # carries it in the body, under a new idempotency key (attempt 2).
        if not db.update_workflow_step(
            run["run_id"], order, expect=expect,
            changes={"status": STEP_PENDING, "failure_reason": reason,
                     "acceptance": json.dumps(result), "approval_id": None, **extra},
        ):
            return False
        retry_reason = f"第 {order} 步「{step['name']}」第 {step['attempt']} 次未通过，已自动重试：{reason}"
        if run["status"] != RUN_RUNNING:
            # Parked for review: back to running, keeping the reason visible.
            _set_run(run, RUN_RUNNING, retry_reason)
        else:
            db.update_workflow_run(
                run["run_id"], expect={"status": run["status"]},
                changes={"status_reason": retry_reason},
            )
        return True
    if not db.update_workflow_step(
        run["run_id"], order, expect=expect,
        changes={"status": STEP_FAILED, "failure_reason": reason,
                 "acceptance": json.dumps(result), **extra},
    ):
        return False
    stopped = f"失败（已试 {step['attempt']} 次）：{reason}"
    if retryable and isinstance(step_def, dict) and step_def.get("on_fail") == "escalate":
        approval = approvals_service.request_approval(
            run["tenant_id"], OP_ESCALATE, f"{run['run_id']}:{order}",
            run["created_by"] or run["tenant_id"],
            reason=f"工作流 {run['run_id']} 第 {order} 步「{step['name']}」{stopped}",
        )
        db.update_workflow_step(
            run["run_id"], order, expect={"status": STEP_FAILED},
            changes={"approval_id": approval["approval_id"]},
        )
        _stop_run(run, step, RUN_NEEDS_APPROVAL, stopped + "，等待人工处理")
        return False
    _stop_run(run, step, RUN_FAILED, stopped)
    return False


# --- review (spec §3: reviewer approves via the approvals table) ----------


def _request_review(run, step, step_def, task, result, verified):
    """Mechanical acceptance passed on a step with a reviewer: open a
    workflow.step.review approval that names the bound reviewer agent, and
    park the run until it is decided. The run never moves past the step
    here (returns False)."""
    order = step["step_order"]
    tenant_id = run["tenant_id"]
    reviewer_role = _reviewer_role(step_def)
    # A run created before reviewers existed has no binding for the role:
    # fail closed, the approval then names no agent and only a human
    # authority (tenant admin / operator) can decide it.
    reviewer_agent_id = _loads_bindings(run.get("bindings")).get(reviewer_role) or None
    who = f"复核 Agent {reviewer_agent_id}" if reviewer_agent_id else "未绑定复核 Agent，仅限人工"
    links = "；".join(f"{v['link']} (sha256={v['sha256']})" for v in verified)
    approval = approvals_service.request_approval(
        tenant_id, OP_REVIEW, f"{run['run_id']}:{order}",
        run["created_by"] or tenant_id,
        reason=(f"工作流 {run['run_id']} 第 {order} 步「{step['name']}」第 {step['attempt']} 次"
                f"交付已通过机械验收，等待复核（{who}）：{links}"),
        reviewer_agent_id=reviewer_agent_id,
    )
    pending = dict(result, passed=None, mechanical_passed=True, review={
        "status": "pending",
        "approval_id": approval["approval_id"],
        "reviewer_role": reviewer_role,
        "reviewer_agent_id": reviewer_agent_id,
    })
    if not db.update_workflow_step(
        run["run_id"], order,
        expect={"status": STEP_DISPATCHED, "current_task_id": task["task_id"]},
        changes={"status": STEP_AWAITING_REVIEW, "approval_id": approval["approval_id"],
                 "acceptance": json.dumps(pending), "artifacts": json.dumps(verified),
                 "failure_reason": None},
    ):
        # A concurrent driver settled this attempt first; this approval is
        # never the step's approval_id, so nobody can act on it.
        return False
    audit.record(tenant_id, "approval.request", approval["approval_id"], {
        "tenant_id": tenant_id,
        "operation": OP_REVIEW,
        "target": approval["target"],
        "workflow_run_id": run["run_id"],
        "step_order": order,
        "task_id": task["task_id"],
        "reviewer_agent_id": reviewer_agent_id,
        "principal": ENGINE_PRINCIPAL,
    })
    _set_run(run, RUN_NEEDS_APPROVAL,
             f"第 {order} 步「{step['name']}」机械验收通过，等待复核（{who}）")
    return False


def _settle_review(run, workflow, step, step_def):
    """Apply the decision on the step's review approval, if any yet.
    Returns True when the run changed and should be driven again."""
    approval = None
    if step["approval_id"]:
        approval = db.get_approval(step["approval_id"], tenant_id=run["tenant_id"])
    if (
        approval is None
        or approval["operation"] != OP_REVIEW
        or approval["status"] not in ("granted", "denied")
    ):
        return False
    order = step["step_order"]
    expect = {"status": STEP_AWAITING_REVIEW, "approval_id": approval["approval_id"]}
    note = (approval.get("decision_reason") or approval.get("reason") or "")[:500]
    result = _loads_acceptance(step.get("acceptance"))
    result["review"] = dict(result.get("review") or {}, status=approval["status"],
                            decided_by=approval["decided_by"], note=note)
    if approval["status"] == "granted":
        result["passed"] = True
        if not db.update_workflow_step(
            run["run_id"], order, expect=expect,
            changes={"status": STEP_PASSED, "acceptance": json.dumps(result),
                     "failure_reason": None},
        ):
            return False
        audit.record(run["tenant_id"], "workflow.step.accepted", run["run_id"], {
            "run_id": run["run_id"], "step_order": order,
            "task_id": step["current_task_id"],
            "artifacts": [a["artifact_id"] for a in _loads(step["artifacts"], [], _is_artifact)],
            "review_approval_id": approval["approval_id"],
            "reviewed_by": approval["decided_by"],
            "principal": ENGINE_PRINCIPAL,
        })
        return _advance_past(run, workflow, order)
    reason = f"复核未通过（{approval['decided_by'] or '复核方'}）：{note or '未给出原因'}"
    result["passed"] = False
    result["problems"] = list(result.get("problems") or []) + [reason]
    if step["current_task_id"]:
        # The task itself stays completed; the reason goes on its card.
        db.set_task_failure_reason(step["current_task_id"], reason)
    # Same G-11 path as a mechanical failure. result keeps artifact_shas,
    # so a retry that re-delivers the rejected bytes fails as unchanged.
    # The rejected artifacts no longer count as the step's output.
    return _reject(run, step, step_def, expect, step["current_task_id"], reason,
                   result, True, extra_changes={"artifacts": "[]"})


def is_designated_reviewer(approval, auth):
    """The one bounded exception to "only a human authority decides an
    approval" (spec §3): True only when `auth` is an agent key of the
    approval's tenant, the approval is the pending workflow.step.review of a
    step that is awaiting review right now, the approval names exactly this
    agent as reviewer, the agent is the one bound to the step's reviewer
    role, and it is not the step's executor. Anything else is False, and
    the route answers 403 as before."""
    if not approval or approval.get("operation") != OP_REVIEW:
        return False
    if approval.get("status") != "pending":
        return False
    agent_id = auth.get("agent_id")
    if auth.get("auth_kind") != "agent" or not agent_id:
        return False
    if auth.get("tenant_id") != approval.get("tenant_id"):
        return False
    if approval.get("reviewer_agent_id") != agent_id:
        return False
    run_id, order = _approval_step_ref(approval)
    if run_id is None:
        return False
    run = db.get_workflow_run(run_id)
    if run is None or run["tenant_id"] != approval["tenant_id"] or run["status"] in RUN_FINAL:
        return False
    step = db.get_workflow_step(run_id, order)
    if (
        step is None
        or step["status"] != STEP_AWAITING_REVIEW
        or step["approval_id"] != approval["approval_id"]
    ):
        return False
    # Never self-approval: the executor of the step cannot review it, even
    # if it were somehow also named as the reviewer.
    if step["agent_id"] == agent_id:
        return False
    task = db.get_task(step["current_task_id"]) if step["current_task_id"] else None
    if task is not None and task.get("agent_id") == agent_id:
        return False
    workflow = _run_workflow(run)
    if workflow is None or not 1 <= order <= len(workflow["steps"]):
        return False
    reviewer_role = _reviewer_role(workflow["steps"][order - 1])
    return bool(reviewer_role) and _loads_bindings(run.get("bindings")).get(reviewer_role) == agent_id


# --- audit section2: run controls -------------------------------------------

