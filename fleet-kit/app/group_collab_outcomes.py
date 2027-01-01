def _due_steps(mode, steps):
    """Step indexes that should be dispatched now. steps carry live
    task_status (None when not yet dispatched).

    Only a step still in status 'pending' with no task is due. A
    cancelled step (stop_run cancels undispatched steps, task_id stays
    NULL) or a step already claimed 'dispatching' by a concurrent
    reconcile is never due again -- due is decided by step status,
    not by task_id absence alone."""
    def terminal(s):
        return s["task_id"] and s["task_status"] in TERMINAL

    def dispatchable(s):
        return not s["task_id"] and s.get("status") == "pending"

    pending = [s for s in steps if dispatchable(s)]
    if not pending:
        return [], None
    if mode == "parallel":
        return [s["step_index"] for s in pending], None
    if mode in ("review", "commander"):
        workers, closer = steps[:-1], steps[-1]
        due = [s["step_index"] for s in workers if dispatchable(s)]
        if due:
            return due, None
        if dispatchable(closer) and all(terminal(s) for s in workers):
            return [closer["step_index"]], None
        return [], None
    # relay / review_flow: dispatch the first pending link once its
    # predecessor completed; a failed/cancelled predecessor fails
    # the whole run. For review_flow this is the finalize gate:
    # finalize (last step) is due only after review completed.
    for i, step in enumerate(steps):
        if step["task_id"]:
            if step["task_status"] in ("failed", "cancelled"):
                return [], "failed"
            continue
        if not dispatchable(step):
            # Cancelled (stopped) or claimed by a concurrent
            # reconcile: the chain does not advance past this link.
            return [], None
        if i == 0 or steps[i - 1]["task_status"] == "completed":
            return [step["step_index"]], None
        return [], None
    return [], None


def _run_status(mode, steps):
    def terminal(s):
        return s["task_id"] and s["task_status"] in TERMINAL

    if not all(terminal(s) for s in steps):
        return "running"
    if mode == "parallel":
        return ("completed" if all(s["task_status"] == "completed" for s in steps)
                else "failed")
    # review / commander / review_flow: the closer's outcome is the
    # run outcome. relay: every link completed (a failed link leaves
    # later steps undispatched, so all-terminal implies completed).
    last = steps[-1]["task_status"]
    return "completed" if last == "completed" else "failed"


def _stored_payload(raw):
    # Stored message payloads are JSON dicts; a legacy plaintext
    # payload still yields its text as the report (pre-round-10
    # fallback), cleaned -- never a surrogate render crash.
    parsed = loads_stored_json(raw, None)
    if parsed is not None:
        return parsed
    return clean_surrogates(raw) if isinstance(
        raw, (str, bytes, bytearray, memoryview)) else {}


def _structured_outcome(payload):
    """The ONE definition of structured review-outcome semantics
    (B4-R3/B4-R5). Returns None when neither key is present (no
    structured outcome; free text never decides). Every PRESENT
    key -- 'review_outcome' and the legacy 'outcome' alike -- must
    be a string canonicalizing to a non-empty value: explicit
    null, non-string, empty/whitespace-only are malformed, never
    treated as absent. When both keys are present they must
    canonicalize to the SAME value (case/whitespace/encoding
    variants of one value are consistent); a conflicting pair is
    malformed and must never resolve to the finalize-permitting
    value. Malformed returns the 'nonascii:malformed-outcome'
    marker, which downstream fails closed (run failed, finalize
    never dispatches)."""
    if not isinstance(payload, dict):
        return None
    # Key spellings canonicalize too: 'Review_Outcome', ' outcome ',
    # 'review-outcome' are the same structured field, never a
    # fail-open side channel around the conflict check.
    present = [value for key, value in payload.items()
               if isinstance(key, str)
               and review_flow.canonical_kind(key)
               in ("reviewoutcome", "outcome")]
    if not present:
        return None
    values = []
    for raw in present:
        if not isinstance(raw, str):
            return "nonascii:malformed-outcome"
        value = review_flow.canonical_kind(raw)
        if not value:
            return "nonascii:malformed-outcome"
        values.append(value)
    if len(set(values)) > 1:
        return "nonascii:malformed-outcome"
    return values[0]


def _step_outcomes(steps):
    """Outcome text for earlier steps, fetched on ONE connection.

    The closer / next relay link cannot read predecessor tasks or
    messages with its own agent key (participant ACL: 404/403), so --
    like the v0.1 handoff body -- the report text, failure reason and
    COMPLETED artifacts are embedded in the dispatch body itself.
    Returns {task_id: {report, failure_reason, artifacts}}."""
    task_ids = [s["task_id"] for s in steps if s["task_id"]]
    if not task_ids:
        return {}
    marks = ",".join("?" for _ in task_ids)
    outcomes = {tid: {"report": None, "failure_reason": None,
                      "artifacts": [], "review_outcome": None}
                for tid in task_ids}
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT task_id, agent_id, failure_reason, report_message_id "
            f"FROM tasks WHERE task_id IN ({marks})", task_ids).fetchall()
        report_ids = []
        agent_by_task = {}
        for row in rows:
            outcomes[row["task_id"]]["failure_reason"] = row["failure_reason"]
            agent_by_task[row["task_id"]] = row["agent_id"]
            if row["report_message_id"]:
                report_ids.append(row["report_message_id"])
                outcomes[row["task_id"]]["_report_id"] = row["report_message_id"]
        if report_ids:
            rmarks = ",".join("?" for _ in report_ids)
            payloads = {}
            for row in conn.execute(
                    f"SELECT message_id, payload FROM messages "
                    f"WHERE message_id IN ({rmarks})", report_ids):
                payloads[row["message_id"]] = _stored_payload(
                    row["payload"])
            for outcome in outcomes.values():
                payload = payloads.get(outcome.pop("_report_id", None))
                if payload is not None:
                    outcome["report"] = gc._message_text(payload)
                    # Structured reviewer outcome only: payload
                    # fields under the one semantics definition
                    # (B4-R5 dual-key conflict/null fail closed);
                    # free text never decides rollback.
                    outcome["review_outcome"] = \
                        _structured_outcome(payload)
        # report_message_id is only written on completion, so a failed /
        # cancelled step that replied before failing would lose its
        # partial report. Fall back to the task agent's latest message
        # (the same definition the completion path uses), on this same
        # connection -- never a nested borrow.
        for task_id, outcome in outcomes.items():
            if outcome["report"] is not None or task_id not in agent_by_task:
                continue
            row = conn.execute(
                "SELECT payload FROM messages WHERE task_id = ? "
                "AND sender_agent_id = ? ORDER BY rowid DESC LIMIT 1",
                (task_id, agent_by_task[task_id])).fetchone()
            if row is not None:
                payload = _stored_payload(row["payload"])
                outcome["report"] = gc._message_text(payload)
        for row in conn.execute(
                f"SELECT artifact_id, task_id, content_type, total_size "
                f"FROM artifacts WHERE task_id IN ({marks}) "
                f"AND status = 'COMPLETED' ORDER BY created_at", task_ids):
            outcomes[row["task_id"]]["artifacts"].append(dict(row))
    for outcome in outcomes.values():
        outcome.pop("_report_id", None)
    return outcomes


def _dispatch_body(chat, run, step, steps):
    lines = [
        f"Group chat: {chat['name']} ({chat['chat_id']})",
        f"Collaboration mode: {run['mode']} (run {run['run_id']})",
        f"Your role: {step['role']}",
        f"Goal: {run['goal']}",
    ]
    if step.get("instruction"):
        lines.append(f"Your assignment: {step['instruction']}")
    if run["mode"] == "review_flow":
        lines.append(
            f"Review-flow stage: {step['role']} "
            "(draft -> review -> finalize; finalize runs only after "
            "a completed review)")
        if step["role"] == "review":
            lines.append(
                "Reviewer outcome is structured: reply payload "
                "{text, review_outcome: 'completed' | 'returned'}; "
                "'returned' sends the work back to a new draft task "
                "and finalize never runs on a return. Free text "
                "alone never decides the outcome.")
    if step.get("card_id"):
        lines.append(
            f"Fleet task card: {step['card_id']} "
            f"(lease {step.get('lease_minutes')} min; claim it, "
            "deliver with attempt number, reviewer accepts)")
    done = [s for s in steps if s["task_id"] and s["step_index"] != step["step_index"]]
    if done:
        outcomes = _step_outcomes(done)
        lines.append("Earlier steps and their outcomes:")
        for s in done:
            lines.append(
                f"- step {s['step_index']} {s['role']} {s['agent_id']}: "
                f"task {s['task_id']} status {s['task_status']}")
            outcome = outcomes.get(s["task_id"]) or {}
            if outcome.get("report"):
                report = outcome["report"]
                if len(report) > OUTCOME_TEXT_MAX_LENGTH:
                    report = report[:OUTCOME_TEXT_MAX_LENGTH] + "…(truncated)"
                lines.append(f"  report: {report}")
            elif s["task_status"] in TERMINAL:
                lines.append("  report: (none recorded)")
            if outcome.get("failure_reason"):
                lines.append(f"  failure_reason: {outcome['failure_reason']}")
            for a in outcome.get("artifacts") or []:
                lines.append(
                    f"  artifact: {a['artifact_id']} · {a['content_type']} · "
                    f"{a['total_size']} B · "
                    f"/tasks/{s['task_id']}/artifacts/{a['artifact_id']}")
    lines.append(_context_snapshot(chat["chat_id"]))
    lines.append(
        "Reply on this task with your result. Shared context lives at "
        f"GET /group-chats/{chat['chat_id']}/shared-context; append with "
        "POST .../shared-context/ops (op=append, client_idempotency_key, "
        "expected_version for optimistic locking).")
    return "\n".join(lines)


