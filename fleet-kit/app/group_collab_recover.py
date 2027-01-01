def _recover_dispatch_claims(tenant_id, chat, run, auth, dispatched):
    """Recover stale dispatch claims and repair/complete interrupted dispatches.

    Claim lifecycle: a step is marked dispatching with a dispatch_claimed_at
    stamp before dispatch. On success it becomes dispatched with a bound task_id.
    On failure it releases the claim or becomes cancelled. A cancelled step with
    a non-null stamp is a crash-then-stop marker; dispatching-unbound steps with
    stale stamps are recovered by checking the idempotent dispatched task key.
    """
    run_id = run["run_id"]
    chat_id = chat["chat_id"]
    client_key = run["client_idempotency_key"]

    with db.connect() as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT step_index, role, agent_id, task_id, status, dispatch_claimed_at "
            "FROM group_collab_steps WHERE run_id=? ORDER BY step_index",
            (run_id,),
        ).fetchall()

    steps = [
        {
            "step_index": r[0],
            "role": r[1],
            "agent_id": r[2],
            "task_id": r[3],
            "status": r[4],
            "dispatch_claimed_at": r[5],
        }
        for r in rows
    ]

    for step in steps:
        idx = step["step_index"]
        status = step["status"]

        if status == "dispatched" and step["task_id"]:
            _surface_step(
                tenant_id, chat, run, step, step["task_id"], auth, dispatched
            )
            continue

        if status == "cancelled" and step["dispatch_claimed_at"] is not None:
            key = _step_key(chat_id, client_key, idx)
            task = orchestration.find_dispatched_task(tenant_id, key)
            if task:
                task_id = task["task_id"]
                bound = _bound_task_id(run_id, idx)
                if bound != task_id:
                    _dispose_orphan_task(task_id, "collab_run_stopped")
            with db.connect() as conn:
                _ensure(conn)
                conn.execute(
                    "UPDATE group_collab_steps SET dispatch_claimed_at=NULL "
                    "WHERE run_id=? AND step_index=? AND status='cancelled'",
                    (run_id, idx),
                )
            continue

        if status == "dispatching" and step["task_id"] is None:
            if not _claim_is_stale(step["dispatch_claimed_at"]):
                continue
            key = _step_key(chat_id, client_key, idx)
            task = orchestration.find_dispatched_task(tenant_id, key)
            if not task:
                _release_claim(run_id, idx)
                continue
            task_id = task["task_id"]
            ok = _finalize_and_surface(
                tenant_id, chat, run, step, task_id, auth, dispatched
            )
            if not ok:
                bound = _bound_task_id(run_id, idx)
                if bound != task_id:
                    with db.connect() as conn:
                        _ensure(conn)
                        conn.execute(
                            "UPDATE group_collab_steps "
                            "SET status='cancelled', dispatch_claimed_at=NULL "
                            "WHERE run_id=? AND step_index=? "
                            "AND status='dispatching' AND task_id IS NULL",
                            (run_id, idx),
                        )


def _await_dispatch_settle(run_id, indexes, deadline=None):
    """Wait until none of the given steps remain dispatching-unbound.

    Polls with a fresh connection each iteration and uses exponential backoff
    from 0.02s up to 0.25s, bounded by the stale-claim window plus five seconds.
    A caller running a settle loop passes one shared deadline so the total
    wait across rounds stays within that bound instead of resetting it.
    """
    indexes = list(indexes or [])
    if not indexes:
        return True

    import time

    if deadline is None:
        deadline = time.monotonic() + _DISPATCH_CLAIM_STALE_SECONDS + 5
    delay = 0.02
    placeholders = ",".join("?" for _ in indexes)

    while True:
        with db.connect() as conn:
            _ensure(conn)
            rows = conn.execute(
                f"SELECT status, task_id FROM group_collab_steps "
                f"WHERE run_id=? AND step_index IN ({placeholders})",
                (run_id, *indexes),
            ).fetchall()

        pending = any(r[0] == "dispatching" and r[1] is None for r in rows)
        if not pending:
            return True

        now = time.monotonic()
        if now >= deadline:
            return False
        time.sleep(min(delay, deadline - now))
        delay = min(delay * 2, 0.25)


