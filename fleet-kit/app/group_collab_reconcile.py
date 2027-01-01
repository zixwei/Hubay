def _reconcile(tenant_id, chat, run, auth):
    """Dispatch due steps, refresh the run status. Idempotent.

    Dispatch-time guards (membership is re-checked here, not only at
    create, because a member can be removed mid-run):
    - a due step whose agent is no longer a current member is never
      dispatched (no task, no shared-context snapshot) and the run
      fails with failure_reason=member_removed:...;
    - budget / not-Active refusals are isolated per step: the step
      stays pending with dispatch_blocked set and reads stay readable
      (a later reconcile retries once the block clears);
    - a terminal run never dispatches again, even if a removed member
      is re-added afterwards.
    - the run row is reloaded fresh here, never trusted from the
      caller's snapshot: a stop landing after the caller loaded the
      run must not let this reconcile dispatch its cancelled steps.
      Each due step is then claimed by CAS (pending -> dispatching,
      run still running) before its task is created, and bound by a
      second CAS afterwards; losing either CAS means no task is
      woken for the step and any task already created is cancelled.
    """
    chat_id = chat["chat_id"]
    with db.connect() as conn:
        _ensure(conn)
        run = _load_run(conn, chat_id, run["run_id"])
        conn.commit()
    dispatched = []
    _recover_dispatch_claims(tenant_id, chat, run, auth, dispatched)
    with db.connect() as conn:
        _ensure(conn)
        run = _load_run(conn, chat_id, run["run_id"])
        view = _run_view(conn, run)
        conn.commit()
    blocked = {}
    if run["status"] == "running" and _handle_review_return(run, view):
        with db.connect() as conn:
            _ensure(conn)
            run = _load_run(conn, chat_id, run["run_id"])
            view = _run_view(conn, run)
            conn.commit()
    if run["status"] == "running":
        due, forced = _due_steps(run["mode"], view["steps"])
        if forced == "failed":
            _set_run_status(run, "failed")
            run = {**run, "status": "failed"}
            due = []
        if due:
            members = set(gc._current_member_ids(chat_id))
            removed = [i for i in due
                       if view["steps"][i]["agent_id"] not in members]
            if removed:
                names = ", ".join(view["steps"][i]["agent_id"] for i in removed)
                reason = _fail_member_removed(
                    tenant_id, chat_id, run, auth, names)
                for i in removed:
                    blocked[i] = reason
                run = {**run, "status": "failed", "failure_reason": reason}
                due = []
        for index in due:
            step = view["steps"][index]
            relayed_from = None
            if run["mode"] in ("relay", "review_flow") and index > 0:
                relayed_from = view["steps"][index - 1]["task_id"]
            # Body (outcomes + context snapshot) is built only after the
            # membership re-check above and the budget gate, and outside
            # the ValueError isolation so real bugs are not masked.
            body = _dispatch_body(chat, run, step, view["steps"])
            # Last-moment re-check: a removal landing while the body /
            # snapshot was being built must not receive that snapshot.
            if step["agent_id"] not in gc._current_member_ids(chat_id):
                reason = _fail_member_removed(
                    tenant_id, chat_id, run, auth, step["agent_id"])
                blocked[index] = reason
                run = {**run, "status": "failed", "failure_reason": reason}
                break
            if not _dispatch_still_due(chat_id, run, index, step):
                # State moved under us (e.g. a concurrent reconcile
                # handled a review return): skip; the next reconcile
                # on a fresh view decides.
                continue
            # Claim the step by CAS before creating its task: only a
            # step still pending under a still-running run can be
            # claimed. Losing the claim (stop landed, or a concurrent
            # reconcile owns the step) creates nothing and wakes
            # nobody.
            if not _claim_step(run["run_id"], index):
                blocked[index] = "step_not_pending_or_run_not_running"
                continue
            try:
                task = orchestration.create_task(
                    tenant_id, step["agent_id"],
                    gc._task_title(chat["name"], run["goal"]),
                    created_by_agent_id=gc._acting_agent_id(auth),
                    task_class=gc.GROUP_TASK_CLASS,
                    group_id=chat_id,
                    relayed_from_task_id=relayed_from,
                    body=body,
                    client_idempotency_key=_step_key(
                        chat_id, run["client_idempotency_key"], index),
                    level="normal",
                )
            except ValueError as exc:
                # e.g. agent suspended / missing since create.
                _release_claim(run["run_id"], index)
                blocked[index] = str(exc)
                continue
            except Exception as exc:  # noqa: BLE001 -- M3 isolation
                # Unexpected dispatch failure (e.g. RuntimeError from
                # create_task): isolate per step like budget/suspended
                # so reads stay readable and a later reconcile retries
                # (the derived idempotency key makes the retry safe).
                _release_claim(run["run_id"], index)
                logger.exception(
                    "collab dispatch failed run=%s step=%s",
                    run["run_id"], index)
                blocked[index] = f"dispatch_failed: {type(exc).__name__}"
                continue
            # Single finalize-and-surface path (normal dispatch,
            # stale-claim recovery, release->redispatch all share
            # it): bind CAS -> mapping insert -> audit -> surface
            # to dispatched, wake deduped by the mapping insert,
            # never by the task stored flag (a stored=False
            # redispatch still wakes exactly once). Finalize losers
            # re-read the bound task: bound-to-this-task means the
            # winner owns it (surface repairs a missing mapping);
            # otherwise the orphan task is disposed, never woken.
            if not _finalize_and_surface(
                    tenant_id, chat, run, step, task["task_id"],
                    auth, dispatched):
                blocked[index] = "step_not_pending_or_run_not_running"
                continue
    # Settle as a bounded loop, not a single pass: re-read the view,
    # recompute the settle set (every dispatching-unbound step in the
    # fresh view, which covers claim losers and pure observers alike;
    # a blocked loser already bound or released is settled), and wait
    # again until a fresh view is clean. A single pass misses claims
    # that appear only after the first settle ends -- e.g. a relay
    # next step that was pending/not-due in the initial view, claimed
    # by a concurrent reconcile once its predecessor bound, landing
    # in this read's re-read window as dispatching/task_id=None while
    # the concurrent view shows the real task_id. The whole loop
    # shares one deadline (stale window + 5s, backoff polling); on
    # deadline one recovery pass settles stale claims, then we
    # re-read once and return that view.
    import time

    settle_deadline = (
        time.monotonic() + _DISPATCH_CLAIM_STALE_SECONDS + 5)
    while True:
        with db.connect() as conn:
            _ensure(conn)
            run = _load_run(conn, chat_id, run["run_id"])
            view = _run_view(conn, run)
            conn.commit()
        settle = sorted(
            st["step_index"] for st in view["steps"]
            if st["status"] == "dispatching" and not st["task_id"])
        if not settle:
            break
        if _await_dispatch_settle(
                run["run_id"], settle, deadline=settle_deadline):
            continue
        _recover_dispatch_claims(tenant_id, chat, run, auth, dispatched)
        with db.connect() as conn:
            _ensure(conn)
            run = _load_run(conn, chat_id, run["run_id"])
            view = _run_view(conn, run)
            conn.commit()
        break
    for index, reason in blocked.items():
        # Settled by the concurrent winner: no longer blocked.
        if view["steps"][index].get("task_id"):
            continue
        view["steps"][index]["dispatch_blocked"] = reason
    if (run.get("failure_reason") or "").startswith("member_removed"):
        for s in view["steps"]:
            if not s["task_id"] and s["dispatch_blocked"] is None:
                s["dispatch_blocked"] = run["failure_reason"]
    if run["status"] == "running":
        status = _run_status(run["mode"], view["steps"])
        # Relay/review_flow with a failed link: later steps (incl.
        # finalize) stay pending forever and never dispatch.
        if run["mode"] in ("relay", "review_flow") and any(
                s["task_status"] in ("failed", "cancelled")
                for s in view["steps"]):
            status = "failed"
        if status != "running":
            if _set_run_status(run, status):
                view["status"] = status
                audit.record(tenant_id, "group.collab.finished", chat_id, {
                    "chat_id": chat_id, "run_id": run["run_id"],
                    "mode": run["mode"], "status": status,
                    "principal": audit.principal(auth)})
            else:
                # A concurrent stop/completion won the CAS: report
                # the run's actual status, not the computed one.
                with db.connect() as conn:
                    _ensure(conn)
                    view["status"] = _load_run(
                        conn, chat_id, run["run_id"])["status"]
                    conn.commit()
    return view, dispatched


def _set_run_status(run, status, failure_reason=None):
    """CAS running -> status. Returns True only when this call made
    the transition (rowcount checked, never assumed)."""
    with db.connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE group_collab_runs SET status = ?, "
            "failure_reason = COALESCE(?, failure_reason), updated_at = ? "
            "WHERE run_id = ? AND status = 'running'",
            (status, failure_reason, db.now_iso(), run["run_id"]))
        changed = cur.rowcount == 1
        conn.commit()
    return changed


def get_run(tenant_id, chat_id, run_id, auth):
    chat = _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        run = _load_run(conn, chat_id, run_id)
        conn.commit()
    return _reconcile(tenant_id, chat, run, auth)


def list_runs(tenant_id, chat_id, auth):
    """Returns (view, [(goal, newly_dispatched), ...]) so the route can
    wake/auto-invoke steps this list call dispatched, exactly like
    GET run / advance. One run's dispatch block never hides the rest:
    _reconcile isolates per-step failures."""
    chat = _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT * FROM group_collab_runs WHERE chat_id = ? "
            "ORDER BY created_at, rowid", (chat_id,)).fetchall()
        conn.commit()
    views = []
    wake = []
    for row in rows:
        try:
            view, dispatched = _reconcile(tenant_id, chat, dict(row), auth)
        except Exception:  # noqa: BLE001 -- M3: one run never hides rest
            logger.exception("collab list reconcile failed run=%s",
                             row["run_id"])
            with db.connect() as conn:
                _ensure(conn)
                view = _run_view(conn, _load_run(conn, chat_id,
                                                row["run_id"]))
                conn.commit()
            for s in view["steps"]:
                if not s["task_id"] and s["dispatch_blocked"] is None:
                    s["dispatch_blocked"] = "reconcile_failed"
            dispatched = []
        views.append(view)
        if dispatched:
            wake.append((view["goal"], dispatched))
    return {"chat_id": chat_id, "runs": views}, wake
