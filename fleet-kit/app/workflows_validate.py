def validate_template(payload):
    """Normalize an imported template JSON or raise ValueError (bad template
    is refused whole; nothing is stored). Paid steps keep the existing
    approval guard via _step(paid=True)."""
    if not isinstance(payload, dict):
        raise ValueError("template must be a JSON object")
    if payload.get("name") is not None and not isinstance(payload["name"], str):
        raise ValueError("template name must be a string")
    name = str(payload.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("template name required (max 120 chars)")
    raw_steps = payload.get("steps")
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= 20:
        raise ValueError("template steps must be a list of 1-20 steps")
    steps = []
    for i, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"step {i} must be an object")
        for field in ("name", "role", "prompt_template", "prompt"):
            if raw.get(field) is not None and not isinstance(raw[field], str):
                raise ValueError(f"step {i} {field} must be a string")
        acceptance = raw.get("acceptance")
        if acceptance is not None and not isinstance(acceptance, dict):
            raise ValueError(f"step {i} acceptance must be an object")
        budget_guard = raw.get("budget_guard")
        if budget_guard is not None and not isinstance(budget_guard, dict):
            raise ValueError(f"step {i} budget_guard must be an object")
        step_name = str(raw.get("name") or "").strip()
        role = str(raw.get("role") or "").strip()
        prompt = str(raw.get("prompt_template") or raw.get("prompt") or "").strip()
        checklist = raw.get("checklist") or (acceptance or {}).get("checklist")
        if not step_name or len(step_name) > 80:
            raise ValueError(f"step {i} name required (max 80 chars)")
        if not _SLUG.match(role):
            raise ValueError(f"step {i} role must be a slug")
        if not prompt or len(prompt) > 4000:
            raise ValueError(f"step {i} prompt required (max 4000 chars)")
        if (not isinstance(checklist, list) or not checklist
                or not all(isinstance(c, str) and c.strip() for c in checklist)):
            raise ValueError(f"step {i} checklist must be a non-empty string list")
        # Reviewer may sit at the top level or nested in acceptance (the
        # shape this system itself exports); an explicit null either way
        # means no review and must not fall back to the default.
        if "reviewer" in raw:
            reviewer = raw["reviewer"]
        elif acceptance is not None and "reviewer" in acceptance:
            reviewer = acceptance["reviewer"]
        else:
            reviewer = REVIEWER_ROLE
        if reviewer is not None and not (
                isinstance(reviewer, str) and _SLUG.match(reviewer)):
            raise ValueError(f"step {i} reviewer must be a slug or null")
        paid = raw.get("paid", (budget_guard or {}).get("paid", False))
        if not isinstance(paid, bool):
            raise ValueError(f"step {i} paid must be boolean")
        input_from = "user_input" if i == 1 else "previous_artifact"
        if "{user_input}" not in prompt:
            prompt = "目标：{user_input}\n" + prompt
        if i > 1 and "{previous_artifacts}" not in prompt:
            prompt += "\n上一步产物：\n{previous_artifacts}"
        steps.append(_step(i, step_name, role, input_from, prompt,
                           [c.strip() for c in checklist], paid=paid,
                           reviewer=reviewer))
    if payload.get("id") is not None and not isinstance(payload["id"], str):
        raise ValueError("template id must be a string")
    template_id = str(payload.get("id") or "").strip()
    if template_id and not _SLUG.match(template_id):
        raise ValueError("template id must be a slug")
    if template_id in _TEMPLATES_BY_ID:
        raise ValueError("template id conflicts with a built-in template")
    return {"id": template_id or f"user-{uuid.uuid4().hex[:12]}",
            "name": name, "version": 1, "created_by": "user", "steps": steps}


def add_template(tenant_id, payload, created_by=""):
    template = validate_template(payload)
    now = db.now_iso()
    stored = db.insert_workflow_template({
        "template_id": template["id"], "tenant_id": tenant_id,
        "name": template["name"], "definition": json.dumps(template),
        "created_by": created_by, "created_at": now, "updated_at": now,
    })
    if not stored:
        raise WorkflowConflict(f"template {template['id']} already exists")
    return template


def delete_template(tenant_id, workflow_id):
    if workflow_id in _TEMPLATES_BY_ID:
        raise ValueError("built-in templates cannot be deleted")
    return db.delete_workflow_template(tenant_id, workflow_id)


