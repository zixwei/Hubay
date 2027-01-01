def _fail_member_removed(tenant_id, chat_id, run, auth, names):
    reason = f"member_removed: {names} no longer a member of this group chat"
    _set_run_status(run, "failed", failure_reason=reason)
    audit.record(tenant_id, "group.collab.finished", chat_id, {
        "chat_id": chat_id, "run_id": run["run_id"],
        "mode": run["mode"], "status": "failed",
        "failure_reason": reason,
        "principal": audit.principal(auth)})
    return reason


def _handle_review_return(run, view):
    """Run-level rollback (B4): a review step completed with the
    structured outcome 'returned' redispatches draft (new draft +
    review steps inserted before the still-pending finalize) and
    finalize never runs on a return. Returns True when handled."""
    if run["mode"] != "review_flow" or run["status"] != "running":
        return False
    steps = view["steps"]
    review_steps = [s for s in steps if s["role"] == "review"
                    and s["task_id"] and s["task_status"] == "completed"
                    and s["status"] != "returned"]
    if not review_steps:
        return False
    review_step = review_steps[-1]
    outcome = _step_outcomes([review_step]).get(
        review_step["task_id"]) or {}
    structured = outcome.get("review_outcome")
    if structured in (None, "completed"):
        return False
    plan = view.get("plan") or {}
    # Roles derive from the steps themselves (plan fields may be
    # degraded, B5-R3); plan is only a fallback.
    draft_steps = [s for s in steps if s["role"] == "draft"]
    drafter = (draft_steps[-1]["agent_id"] if draft_steps
               else plan.get("drafter"))
    reviewer = review_step["agent_id"] or plan.get("reviewer")
    finalize = next((s for s in steps if s["role"] == "finalize"
                     and not s["task_id"]), None)
    if structured != "returned" or not drafter or not reviewer \
            or finalize is None:
        # Unknown/malformed structured outcome (or a return that
        # cannot be honored): fail closed -- mark the review step
        # and fail the run; finalize NEVER dispatches (B4-R3).
        with db.connect() as conn:
            _ensure(conn)
            conn.execute(
                "UPDATE group_collab_steps SET status = 'returned' "
                "WHERE run_id = ? AND step_index = ?",
                (run["run_id"], review_step["step_index"]))
            conn.commit()
        _set_run_status(run, "failed",
                        failure_reason="review_outcome_malformed")
        return True
    returns_done = sum(1 for s in steps if s["role"] == "draft") - 1
    with db.connect() as conn:
        _ensure(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM group_collab_steps WHERE run_id = ? "
            "AND step_index = ?", (run["run_id"],
                                   review_step["step_index"])).fetchone()
        fin = conn.execute(
            "SELECT task_id FROM group_collab_steps WHERE run_id = ? "
            "AND step_index = ?", (run["run_id"],
                                   finalize["step_index"])).fetchone()
        if row is None or row["status"] == "returned" or fin is None \
                or fin["task_id"]:
            conn.rollback()
            return False
        conn.execute(
            "UPDATE group_collab_steps SET status = 'returned' "
            "WHERE run_id = ? AND step_index = ?",
            (run["run_id"], review_step["step_index"]))
        if returns_done >= MAX_REVIEW_RETURNS:
            conn.commit()
            _set_run_status(run, "failed",
                            failure_reason="review_return_limit")
            return True
        base = finalize["step_index"]
        conn.execute(
            "UPDATE group_collab_steps SET step_index = step_index + 2 "
            "WHERE run_id = ? AND step_index >= ?",
            (run["run_id"], base))
        conn.execute(
            "INSERT INTO group_collab_steps (run_id, step_index, role, "
            "agent_id, task_id, status, instruction) "
            "VALUES (?,?, 'draft', ?, NULL, 'pending', NULL)",
            (run["run_id"], base, drafter))
        conn.execute(
            "INSERT INTO group_collab_steps (run_id, step_index, role, "
            "agent_id, task_id, status, instruction) "
            "VALUES (?,?, 'review', ?, NULL, 'pending', NULL)",
            (run["run_id"], base + 1, reviewer))
        conn.commit()
    return True


def _dispatch_still_due(chat_id, run, index, step):
    """B4-R3 race guard: re-read steps inside the dispatch decision.
    A reconcile holding a pre-return view must not dispatch finalize
    after another reconcile handled the return (inserted draft/review
    steps shift indexes and change what is due). The step at this
    index must still be the same role/agent, undispatched, and due
    on the fresh view."""
    with db.connect() as conn:
        _ensure(conn)
        fresh_run = _load_run(conn, chat_id, run["run_id"])
        if fresh_run["status"] != "running":
            return False
        view = _run_view(conn, fresh_run)
        conn.commit()
    if index >= len(view["steps"]):
        return False
    fresh = view["steps"][index]
    if fresh["task_id"] or fresh["role"] != step["role"] \
            or fresh["agent_id"] != step["agent_id"]:
        return False
    due, forced = _due_steps(fresh_run["mode"], view["steps"])
    return forced is None and index in due

# A dispatch claim older than this with no task behind it is treated
# as crashed-before-create and released back to pending. In-flight
# create_task calls finish far inside this window.
_DISPATCH_CLAIM_STALE_SECONDS = 120


def _claim_step(run_id, step_index):
    """Atomically claim one pending step for dispatch (CAS).

    Succeeds only while the step is still 'pending' with no task AND
    the run is still 'running', so a stop that landed after the
    caller's snapshot makes the claim fail instead of resurrecting a
    cancelled step. Returns True when this caller owns the claim."""
    with db.connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE group_collab_steps "
            "SET status = 'dispatching', dispatch_claimed_at = ? "
            "WHERE run_id = ? AND step_index = ? "
            "AND status = 'pending' AND task_id IS NULL "
            "AND EXISTS (SELECT 1 FROM group_collab_runs "
            "WHERE run_id = ? AND status = 'running')",
            (db.now_iso(), run_id, step_index, run_id))
        claimed = cur.rowcount == 1
        conn.commit()
    return claimed


def _finalize_step(run_id, step_index, task_id):
    """Bind the created task to a claimed step (CAS).

    Succeeds only while this caller still holds the claim
    ('dispatching', no task yet) and the run is still 'running'. A
    stop landing during create_task cancels the claim, so this
    returns False and the caller must dispose of the task instead of
    waking anyone for it."""
    with db.connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE group_collab_steps "
            "SET task_id = ?, status = 'dispatched', "
            "dispatch_claimed_at = NULL "
            "WHERE run_id = ? AND step_index = ? "
            "AND status = 'dispatching' AND task_id IS NULL "
            "AND EXISTS (SELECT 1 FROM group_collab_runs "
            "WHERE run_id = ? AND status = 'running')",
            (task_id, run_id, step_index, run_id))
        finalized = cur.rowcount == 1
        conn.commit()
    return finalized


def _release_claim(run_id, step_index):
    """Give a claim back (dispatch blocked/failed before a task was
    bound): dispatching -> pending, only if still unbound."""
    with db.connect() as conn:
        _ensure(conn)
        conn.execute(
            "UPDATE group_collab_steps "
            "SET status = 'pending', dispatch_claimed_at = NULL "
            "WHERE run_id = ? AND step_index = ? "
            "AND status = 'dispatching' AND task_id IS NULL",
            (run_id, step_index))
        conn.commit()


def _dispose_orphan_task(task_id, reason):
    """Cancel a task created for a step whose claim was lost (stop
    landed mid-dispatch). Terminal tasks are left alone; disposal
    failure never masks the reconcile result."""
    try:
        orchestration.transition(task_id, "cancelled", reason=reason)
    except Exception:  # noqa: BLE001 -- already terminal / raced
        logger.exception("orphan collab task dispose failed task=%s",
                         task_id)


def _surface_step(tenant_id, chat, run, step, task_id, auth, dispatched):
    """Surface a dispatched task once, deduped by the chat-task mapping row.

    The mapping insert is the single wake-dedupe point: only a newly inserted
    mapping emits an audit event and appends to dispatched.
    """
    kind = f"collab:{run['mode']}:{step['role']}"
    inserted = db.insert_group_chat_task(
        chat["chat_id"],
        task_id,
        step["agent_id"],
        kind,
        None,
        db.now_iso(),
    )
    if inserted:
        entry = {
            "agent_id": step["agent_id"],
            "task_id": task_id,
            "step_index": step["step_index"],
            "role": step["role"],
        }
        gc._audit_dispatch(
            tenant_id,
            {"task_id": task_id, "trace_id": None, "stored": True},
            step["agent_id"],
            auth,
            chat["chat_id"],
            None,
            kind=kind,
            extra=entry,
        )
        dispatched.append(entry)
    return bool(inserted)


def _bound_task_id(run_id, step_index):
    """Re-read the step's bound task_id using a fresh connection."""
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT task_id FROM group_collab_steps "
            "WHERE run_id=? AND step_index=?",
            (run_id, step_index),
        ).fetchone()
    if not row:
        return None
    return row[0] if row[0] is not None else None


def _finalize_and_surface(tenant_id, chat, run, step, task_id, auth, dispatched):
    """Finalize a step's dispatch claim and surface the winner exactly once.

    If finalization loses because another task already bound the step, repair
    the mapping only when this task is the bound winner. Otherwise dispose the
    orphan task.
    """
    run_id = run["run_id"]
    idx = step["step_index"]
    if _finalize_step(run_id, idx, task_id):
        _surface_step(tenant_id, chat, run, step, task_id, auth, dispatched)
        return True
    bound = _bound_task_id(run_id, idx)
    if bound == task_id:
        _surface_step(tenant_id, chat, run, step, task_id, auth, dispatched)
        return True
    _dispose_orphan_task(task_id, "collab_run_stopped")
    return False


def _claim_is_stale(claimed_at):
    """Return True when a dispatch claim timestamp is missing, invalid, future, or old."""
    if not claimed_at:
        return True
    from datetime import datetime, timezone

    try:
        claimed = datetime.fromisoformat(claimed_at)
    except Exception:
        return True
    if claimed.tzinfo is None:
        claimed = claimed.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - claimed).total_seconds()
    return age < 0 or age > _DISPATCH_CLAIM_STALE_SECONDS


