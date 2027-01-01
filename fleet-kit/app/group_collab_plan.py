# --- collaboration runs -----------------------------------------------------

def _validate_members(tenant_id, chat_id, agent_ids, what):
    if not agent_ids:
        raise ValueError(f"{what} must name at least one member")
    if len(set(agent_ids)) != len(agent_ids):
        raise ValueError(f"{what} contains a duplicate agent")
    members = gc._current_member_ids(chat_id)
    for agent_id in agent_ids:
        if agent_id not in members:
            raise ValueError(f"agent {agent_id} is not a member of this group chat")
        agent = db.get_agent(agent_id, tenant_id=tenant_id)
        if not agent or agent["status"] != "Active":
            status = agent["status"] if agent else "missing"
            raise ValueError(f"agent {agent_id} is {status}, not Active")


def _plan(mode, participants, lead_reviewer, chain, commander, assignments,
          drafter=None, reviewer=None, finalizer=None, actor=None):
    """Normalise the modes into ordered steps. Returns (steps, plan)
    where steps are dicts {role, agent_id, instruction} in dispatch
    order; the closer (review lead / commander) is always the last step
    and starts pending, relay/review_flow steps after the head start
    pending."""
    if mode != "review_flow" and (drafter or reviewer or finalizer):
        raise ValueError("drafter/reviewer/finalizer are review_flow only")
    if mode == "parallel":
        _reject_extra(lead_reviewer, chain, commander, assignments)
        steps = [{"role": "executor", "agent_id": a, "instruction": None}
                 for a in participants or []]
        return steps, {"participants": participants or []}
    if mode == "review":
        if chain or commander or assignments:
            raise ValueError("review mode takes participants + lead_reviewer only")
        if not participants:
            raise ValueError("review mode requires at least one participant")
        if not lead_reviewer:
            raise ValueError("review mode requires lead_reviewer")
        if lead_reviewer in (participants or []):
            raise ValueError("lead_reviewer must not be one of the executors")
        steps = [{"role": "executor", "agent_id": a, "instruction": None}
                 for a in participants or []]
        steps.append({"role": "lead_reviewer", "agent_id": lead_reviewer,
                      "instruction": None})
        return steps, {"participants": participants or [],
                       "lead_reviewer": lead_reviewer}
    if mode == "relay":
        if participants or lead_reviewer or commander or assignments:
            raise ValueError("relay mode takes chain only")
        steps = [{"role": "relay", "agent_id": a, "instruction": None}
                 for a in chain or []]
        return steps, {"chain": chain or []}
    if mode == "review_flow":
        if participants or lead_reviewer or chain or commander or assignments:
            raise ValueError(
                "review_flow mode takes drafter + reviewer + finalizer only")
        if not drafter or not reviewer or not finalizer:
            raise ValueError(
                "review_flow mode requires drafter, reviewer and finalizer")
        if reviewer == drafter:
            raise ValueError("reviewer must not be the drafter （不得自审）")
        if finalizer == reviewer:
            raise ValueError(
                "finalizer must not be the reviewer （评审与定稿分离）")
        steps = [{"role": stage, "agent_id": agent, "instruction": None}
                 for stage, agent in (("draft", drafter),
                                      ("review", reviewer),
                                      ("finalize", finalizer))]
        return steps, {"drafter": drafter, "reviewer": reviewer,
                       "finalizer": finalizer,
                       "stages": list(review_flow.STAGES)}
    # commander
    if participants or lead_reviewer or chain or drafter or reviewer \
            or finalizer:
        raise ValueError("commander mode takes commander + assignments only")
    if not isinstance(commander, str) or not commander.strip():
        raise ValueError("commander mode requires commander")
    if not assignments:
        raise ValueError("commander mode requires at least one assignment")
    steps = []
    for item in assignments:
        if not isinstance(item, dict):
            raise ValueError("each assignment must be an object")
        agent_id = item.get("agent_id")
        instruction = item.get("instruction")
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("each assignment requires agent_id")
        if instruction is not None and (
                not isinstance(instruction, str)
                or len(instruction) > INSTRUCTION_MAX_LENGTH):
            raise ValueError(
                f"assignment instruction must be at most "
                f"{INSTRUCTION_MAX_LENGTH} characters")
        # Six-field card + lease are mandatory: no card, no dispatch.
        card = review_flow.validate_commander_card(item.get("card"))
        # Structured guard on the declared action (never free text):
        # R-01 kinds need user confirmation bound to the fingerprint,
        # unknown kinds fail closed.
        kind = review_flow.guard_action(
            item.get("action"), assignee=agent_id, actor=actor,
            actor_is_user=(actor == "user"))
        steps.append({"role": "assignee", "agent_id": agent_id,
                      "instruction": instruction, "card": card,
                      "action_kind": kind,
                      "confirmation_fingerprint": (
                          review_flow.action_fingerprint(
                              item.get("action"), agent_id)
                          if kind in review_flow.HIGH_RISK_KINDS
                          else None)})
    # The board lowercases reviewer/assignee (fleet.add_task), so a
    # case-only commander/assignee pair IS self-review there; refuse
    # at plan time instead of landing cards then orphaning (B3-R3).
    if isinstance(commander, str) and commander.casefold() in [
            str(s["agent_id"]).casefold() for s in steps]:
        raise ValueError("commander must not be one of the assignees")
    steps.append({"role": "commander", "agent_id": commander,
                  "instruction": None})
    return steps, {"commander": commander,
                   "assignments": [{"agent_id": s["agent_id"],
                                    "instruction": s["instruction"],
                                    "card": s["card"],
                                    "action_kind": s["action_kind"]}
                                   for s in steps[:-1]]}


def _reject_extra(lead_reviewer, chain, commander, assignments):
    if lead_reviewer or chain or commander or assignments:
        raise ValueError("parallel mode takes participants only")


def _step_key(chat_id, client_key, step_index):
    digest = hashlib.sha256(
        clean_surrogates(
            f"{chat_id}|collab|{client_key}|{step_index}").encode("utf-8")
    ).hexdigest()
    return "grp-collab:" + digest[:40]


def _run_view(conn, run):
    """Build the view on the caller's connection only. Never borrow a
    second pooled connection here: nested borrows fail fast under
    contention, so concurrent reconcile-on-read polling mostly 503'd
    even though dispatch itself stayed exactly-once."""
    steps = conn.execute(
        "SELECT * FROM group_collab_steps WHERE run_id = ? ORDER BY step_index",
        (run["run_id"],)).fetchall()
    task_ids = [s["task_id"] for s in steps if s["task_id"]]
    task_statuses = {}
    if task_ids:
        marks = ",".join("?" for _ in task_ids)
        for row in conn.execute(
                f"SELECT task_id, status FROM tasks WHERE task_id IN ({marks})",
                task_ids):
            task_statuses[row["task_id"]] = row["status"]
    plan = _normalize_plan(loads_stored_json(run["plan_json"], {}))
    plan_assignments = plan.get("assignments") or []
    out_steps = []
    for s in steps:
        task_status = None
        if s["task_id"]:
            task_status = task_statuses.get(s["task_id"], "missing")
        out_steps.append({
            "step_index": s["step_index"], "role": s["role"],
            "agent_id": s["agent_id"], "task_id": s["task_id"],
            "status": s["status"], "task_status": task_status,
            "instruction": s["instruction"], "dispatch_blocked": None,
            "card_id": (plan_assignments[s["step_index"]].get("card_id")
                        if s["step_index"] < len(plan_assignments)
                        and isinstance(plan_assignments[s["step_index"]], dict)
                        else None),
            "lease_minutes": (
                (plan_assignments[s["step_index"]].get("card") or {})
                .get("lease_minutes")
                if s["step_index"] < len(plan_assignments)
                and isinstance(plan_assignments[s["step_index"]], dict)
                else None)})
    return {"run_id": run["run_id"], "chat_id": run["chat_id"],
            "mode": run["mode"], "status": run["status"],
            "failure_reason": run.get("failure_reason"),
            "goal": run["goal"],
            "plan": plan,
            "steps": out_steps, "created_by": run["created_by"],
            "created_at": run["created_at"], "updated_at": run["updated_at"]}


_PLAN_STR_FIELDS = ("drafter", "reviewer", "finalizer", "commander",
                    "lead_reviewer")
_PLAN_STR_LIST_FIELDS = ("participants", "chain", "stages")


def _normalize_plan(plan):
    """One stored-plan shape normalization at read (B5/B5-R3): EVERY
    plan field consumed with type assumptions degrades to a typed
    empty value instead of 500ing GET / advance / list or the
    review-return insert -- assignments and their entry fields, and
    the scalar/list role fields (drafter/reviewer/finalizer/
    commander/lead_reviewer/participants/chain/stages)."""
    if not isinstance(plan, dict):
        return {}
    plan = dict(plan)
    for field in _PLAN_STR_FIELDS:
        if field in plan and not isinstance(plan[field], str):
            plan[field] = None
    for field in _PLAN_STR_LIST_FIELDS:
        if field in plan:
            value = plan[field]
            plan[field] = ([v for v in value if isinstance(v, str)]
                           if isinstance(value, list) else [])
    if "assignments" in plan:
        assignments = plan.get("assignments")
        if not isinstance(assignments, list):
            assignments = []
        normalized = []
        for entry in assignments:
            if not isinstance(entry, dict):
                normalized.append({})
                continue
            entry = dict(entry)
            for field in ("agent_id", "instruction", "action_kind",
                          "card_id"):
                if field in entry and not isinstance(entry[field], str):
                    entry[field] = None
            card = entry.get("card")
            if not isinstance(card, dict):
                entry["card"] = {}
            else:
                card = dict(card)
                lease = card.get("lease_minutes")
                if isinstance(lease, bool) or not isinstance(lease, int):
                    card["lease_minutes"] = None
                entry["card"] = card
            normalized.append(entry)
        plan["assignments"] = normalized
    return plan


def _load_run(conn, chat_id, run_id):
    row = conn.execute(
        "SELECT * FROM group_collab_runs WHERE run_id = ? AND chat_id = ?",
        (run_id, chat_id)).fetchone()
    if row is None:
        raise gc.GroupChatNotFound(run_id)
    return dict(row)


