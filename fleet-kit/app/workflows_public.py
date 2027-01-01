def _normalize_workflow(raw):
    """Workflow definition snapshot -> consumer-safe copy or None
    (round 11 B3-R2 single gate for snapshot/template consumers:
    _run_workflow, get/list_workflows, _roles, run views, advance)."""
    if not isinstance(raw, dict):
        return None
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        return None
    steps = []
    for index, raw_step in enumerate(raw_steps):
        step = _normalize_step_def(raw_step, index)
        if step is None:
            return None
        steps.append(step)
    out = dict(raw)
    out["steps"] = steps
    workflow_id = raw.get("id")
    out["id"] = workflow_id if isinstance(workflow_id, str) else ""
    name = raw.get("name")
    out["name"] = name if isinstance(name, str) and name else (out["id"] or "workflow")
    out["version"] = _safe_int(raw.get("version"), 1, 1, 10 ** 9)
    created_by = raw.get("created_by")
    out["created_by"] = created_by if isinstance(created_by, str) else ""
    return out


def _placeholder_step_def(step):
    """Degraded step definition for a run view whose definition is
    unusable and whose template is gone: renders, never crashes."""
    role = step.get("role") if isinstance(step, dict) else None
    return {
        "order": _safe_int(step.get("step_order"), 1, 1, 10 ** 9)
        if isinstance(step, dict) else 1,
        "name": step.get("name") if isinstance(step, dict)
        and isinstance(step.get("name"), str) else "",
        "role": role if isinstance(role, str) else "",
        "input_from": "user_input",
        "prompt_template": "",
        "acceptance": {"artifact_required": True, "checklist": [],
                       "reviewer": None},
        "retry_max": 1,
        "budget_guard": {"task_class": "NON_ESSENTIAL",
                         "cost_cents": 0, "paid": False},
        "on_fail": "retry",
        "fixed_text": "",
    }


# --- public views -----------------------------------------------------------


def _public_step(step, step_def, bindings):
    reviewer_role = _reviewer_role(step_def)
    if not isinstance(bindings, dict):
        bindings = {}
    return {
        "order": step.get("step_order"),
        "name": step.get("name"),
        "role": step.get("role"),
        "agent_id": step.get("agent_id"),
        "reviewer_role": reviewer_role,
        "reviewer_agent_id": bindings.get(reviewer_role) if reviewer_role else None,
        "status": step.get("status"),
        "attempt": _safe_int(step.get("attempt"), 0, 0, 10 ** 9),
        "max_attempts": _max_attempts(step_def),
        "current_task_id": step.get("current_task_id"),
        "task_ids": _loads(step.get("task_ids"), [], str),
        "approval_id": step.get("approval_id"),
        "acceptance": _loads_acceptance(step.get("acceptance")),
        "artifacts": _loads(step.get("artifacts"), [], _is_artifact),
        "failure_reason": step.get("failure_reason"),
        "updated_at": step.get("updated_at"),
    }


def _public_run(run, steps, workflow):
    bindings = _loads_bindings(run.get("bindings"))
    workflow = _normalize_workflow(workflow)
    step_defs = workflow["steps"] if workflow else []

    def step_def_for(step_row):
        # Round 11 B3-R2: step rows can outnumber/outrange the
        # definition (empty steps, poisoned step_order); degrade to
        # a placeholder definition instead of IndexError 500.
        order = _safe_int(step_row.get("step_order"), 0)
        if 1 <= order <= len(step_defs):
            return step_defs[order - 1]
        return _placeholder_step_def(step_row)

    return {
        "run_id": run.get("run_id"),
        "workflow_id": run.get("workflow_id"),
        "workflow_version": run.get("workflow_version"),
        "workflow_name": workflow["name"] if workflow else run.get("workflow_id"),
        "tenant_id": run.get("tenant_id"),
        "goal": run.get("goal"),
        "status": run.get("status"),
        "status_reason": run.get("status_reason"),
        "current_step_index": run.get("current_step_index"),
        "step_count": len(steps),
        # Spec §2: the run's tasks share group_id = run id, so
        # GET /tasks?group_id=<run_id> lists them.
        "group_id": run.get("run_id"),
        "agents": bindings,
        "created_by": run.get("created_by"),
        "created_at": run.get("created_at"),
        "updated_at": run.get("updated_at"),
        "steps": [
            _public_step(s, step_def_for(s), bindings)
            for s in steps
        ],
    }


def get_run(run_id, tenant_id):
    """The run with its steps, or None when unknown or another tenant's
    (callers map None to 404, never 403)."""
    run = db.get_workflow_run(run_id)
    if run is None or run["tenant_id"] != tenant_id:
        return None
    return _public_run(run, db.list_workflow_steps(run_id), _run_workflow(run))


def list_runs(tenant_id, limit=100):
    out = []
    for run in db.list_workflow_runs(tenant_id, limit=limit):
        out.append(_public_run(
            run, db.list_workflow_steps(run["run_id"]), _run_workflow(run)
        ))
    return out


# --- create -----------------------------------------------------------------


