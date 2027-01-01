def _run_workflow(run):
    """Template for a run: the snapshot taken at create time wins, so
    deleting a user template never breaks a running run. Round 11
    B3-R2: the snapshot is shape-validated/normalized before use
    (steps list[dict], required keys, retry_max clamped); a snapshot
    that cannot be normalized falls back to the stored/built-in
    template, and if that is gone too, callers degrade (view) or
    no-op (advance) instead of crashing on inner poison."""
    snapshot = _normalize_workflow(_loads(run.get("definition") or "", None))
    if snapshot is not None:
        return snapshot
    return get_workflow(run.get("workflow_id"), run.get("tenant_id"))


def _roles(workflow):
    """Every role a run must bind: executor roles first, then reviewer roles."""
    workflow = _normalize_workflow(workflow)
    if workflow is None:
        return []
    roles = [s["role"] for s in workflow["steps"]]
    roles += [_reviewer_role(s) for s in workflow["steps"] if _reviewer_role(s)]
    return list(dict.fromkeys(roles))


def _reviewer_role(step_def):
    """The role that reviews this step after mechanical acceptance, or None."""
    if not isinstance(step_def, dict):
        return None
    acceptance = step_def.get("acceptance")
    if not isinstance(acceptance, dict):
        return None
    reviewer = acceptance.get("reviewer")
    return reviewer if isinstance(reviewer, str) and reviewer else None


def _approval_step_ref(approval):
    """(run_id, step_order) from an engine approval's target
    "<run_id>:<order>", or (None, None)."""
    run_id, _, order_text = (approval.get("target") or "").rpartition(":")
    if not run_id or not order_text.isdigit():
        return None, None
    return run_id, int(order_text)


def _max_attempts(step_def):
    if not isinstance(step_def, dict):
        return 1
    if step_def.get("on_fail") == "stop":
        return 1
    return min(1 + _safe_int(step_def.get("retry_max"), 1, 0, MAX_ATTEMPTS),
               MAX_ATTEMPTS)


def _is_artifact(item):
    # Stored workflow artifacts are consumed as a["link"] etc.; a
    # dict missing those keys is element poison, filtered at loads.
    # Round 11 B3-R1 sibling: inner value types are checked too, not
    # just key presence (link/sha as dict/int is the same class).
    # Round 12 B1-R2: magnitude is bounded BEFORE math.isfinite --
    # isfinite(10**400) raises OverflowError converting the int to
    # float, and that escaped the loader predicate and 500ed the
    # run view. Same paradigm as dispatch_score._duration_ok: the
    # chained comparison rejects huge/negative ints and NaN first,
    # so isfinite only ever sees a bounded int or a float.
    if not isinstance(item, dict):
        return False
    size = item.get("total_size")
    return (all(isinstance(item.get(k), str) for k in
                ("artifact_id", "link", "sha256", "content_type"))
            and isinstance(size, (int, float))
            and not isinstance(size, bool)
            and 0 <= size <= 10 ** 18
            and math.isfinite(size))


def _loads(value, default, element_type=None):
    # Round 10 B1/B3 sibling: stored workflow JSON goes through the
    # one tolerant loader (surrogate-escape cleaning + element types
    # live there), not a local raw json.loads. Round 11: the loader
    # also degrades non-finite floats (B1-R1).
    return loads_stored_json(value, default, element_type)


def _safe_int(value, default, lo=None, hi=None):
    """Stored numeric -> int, clamped; poison (str/bool/NaN/dict)
    degrades to ``default`` instead of ValueError/TypeError."""
    if isinstance(value, bool):
        result = default
    elif isinstance(value, int):
        result = value
    elif isinstance(value, float) and math.isfinite(value):
        result = int(value)
    elif isinstance(value, str):
        try:
            result = int(value.strip())
        except ValueError:
            try:
                as_float = float(value.strip())
            except ValueError:
                result = default
            else:
                result = int(as_float) if math.isfinite(as_float) else default
    else:
        result = default
    if lo is not None:
        result = max(lo, result)
    if hi is not None:
        result = min(hi, result)
    return result


def _str_list(value):
    """list[str] or []: a non-list (incl. str, which would iterate
    per-character -- logic poison) and non-str elements degrade."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _loads_acceptance(value):
    """Step acceptance column, inner-shape normalized (round 11
    B3-R1): artifact_shas is list[str] (int/mixed/str/dict poison
    degraded, never sorted() TypeError in _evaluate); problems
    list[str], checklist list[dict], review dict -- the dict-inner
    siblings consumed by _public_step/_settle_review."""
    parsed = _loads(value, {})
    out = dict(parsed) if isinstance(parsed, dict) else {}
    out["artifact_shas"] = _str_list(out.get("artifact_shas"))
    if "problems" in out:
        out["problems"] = _str_list(out.get("problems"))
    if "checklist" in out:
        checklist = out.get("checklist")
        out["checklist"] = [dict(item) for item in checklist
                            if isinstance(item, dict)] \
            if isinstance(checklist, list) else []
    if "review" in out and not isinstance(out.get("review"), dict):
        out["review"] = {}
    return out


def _loads_bindings(value):
    """Run bindings column as dict[str, str]; inner poison values
    (dict/int) are dropped instead of reaching approval inserts."""
    parsed = _loads(value, {})
    if not isinstance(parsed, dict):
        return {}
    return {k: v for k, v in parsed.items()
            if isinstance(k, str) and isinstance(v, str)}


def _normalize_step_def(raw, index):
    """One workflow step definition, consumer-safe or None.

    Structural poison (not a dict, missing/non-str role or prompt)
    rejects the whole definition so _run_workflow falls back to the
    template; field poison with a safe default (on_fail/input_from/
    retry_max/acceptance/budget_guard shapes) is repaired in place.
    Legitimate built-in/imported steps pass through unchanged."""
    if not isinstance(raw, dict):
        return None
    role = raw.get("role")
    prompt = raw.get("prompt_template")
    if not isinstance(prompt, str) or not prompt.strip():
        prompt = raw.get("prompt")
    if not isinstance(role, str) or not role.strip():
        return None
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    step = dict(raw)
    step["order"] = index + 1
    name = raw.get("name")
    step["name"] = name if isinstance(name, str) and name else f"step-{index + 1}"
    step["role"] = role.strip()
    step["prompt_template"] = prompt
    step["input_from"] = raw.get("input_from") if raw.get("input_from") in INPUT_FROM \
        else ("user_input" if index == 0 else "previous_artifact")
    step["on_fail"] = raw.get("on_fail") if raw.get("on_fail") in ON_FAIL else "retry"
    step["retry_max"] = _safe_int(raw.get("retry_max"), 1, 0, MAX_ATTEMPTS)
    acceptance = raw.get("acceptance")
    acceptance = dict(acceptance) if isinstance(acceptance, dict) else {}
    acceptance["checklist"] = _str_list(acceptance.get("checklist"))
    if not isinstance(acceptance.get("artifact_required"), bool):
        acceptance["artifact_required"] = True
    reviewer = acceptance.get("reviewer")
    acceptance["reviewer"] = reviewer.strip() \
        if isinstance(reviewer, str) and reviewer.strip() else None
    step["acceptance"] = acceptance
    guard = raw.get("budget_guard")
    guard = dict(guard) if isinstance(guard, dict) else {}
    guard["paid"] = bool(guard.get("paid"))
    task_class = guard.get("task_class")
    guard["task_class"] = task_class if isinstance(task_class, str) and task_class \
        else "NON_ESSENTIAL"
    guard["cost_cents"] = _safe_int(guard.get("cost_cents"), 0, 0, 10 ** 9)
    step["budget_guard"] = guard
    if "fixed_text" in raw and not isinstance(raw.get("fixed_text"), str):
        step["fixed_text"] = ""
    return step


