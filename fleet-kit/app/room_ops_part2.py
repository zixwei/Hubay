def get_final(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    if row is None:
        return {
            "chat_id": chat_id,
            "text": None,
            "sealed": False,
            "sealed_by": None,
            "sealed_at": None,
            "acked_at": None,
        }
    return _final_view(chat_id, row)


def ack_final(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
        if row is None:
            raise gc.GroupChatNotFound("no final sealed for this room")
        if row["acked_at"]:
            return _final_view(chat_id, row), False
        now = db.now_iso()
        cur = conn.execute(
            """
            UPDATE room_finals
               SET acked_at = ?
             WHERE chat_id = ?
               AND tenant_id = ?
               AND acked_at IS NULL
            """,
            (now, chat_id, tenant_id),
        )
        stored = cur.rowcount == 1
        conn.commit()
        fresh = conn.execute(
            "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    return _final_view(chat_id, fresh or row), stored


def unseal_final(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "DELETE FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        )
        deleted = cur.rowcount
        conn.commit()
    return deleted == 1


def export_final_markdown(tenant_id, chat_id, auth):
    chat = _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = _row_dict(
            conn.execute(
                "SELECT text, sealed_by, sealed_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
                (chat_id, tenant_id),
            ).fetchone()
        )
    if not row:
        raise gc.GroupChatNotFound("no final sealed for this room")
    name = _s(chat.get("name")) or chat_id
    return (
        "# %s - FINAL\n\n%s\n\n- sealed_by: %s\n- sealed_at: %s\n"
        % (name, _s(row.get("text")), _s(row.get("sealed_by")), _s(row.get("sealed_at")))
    )


# ---------------------------------------------------------------------------
# mechanism 2 (part two): relay round cap, one-click stop
# ---------------------------------------------------------------------------

def get_relay_policy(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT max_rounds, stopped FROM room_relay_policies WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    if row is None:
        return {"chat_id": chat_id, "max_rounds": None, "stopped": False}
    return _policy_view(chat_id, row)


def set_relay_policy(tenant_id, chat_id, max_rounds, stopped, auth,
                     fields_set=None):
    """Set the room relay policy, partial-update style.

    ``fields_set`` names the fields the caller actually sent (the
    route passes the request model's fields_set). A field that was
    not sent keeps its current value: ``{max_rounds: 5}`` must not
    clear a stopped room and ``{stopped: true}`` must not clear the
    round cap. Explicit ``max_rounds: null`` clears the cap. Illegal
    shapes (non-int cap, non-bool stopped incl. "yes"/1/null) raise
    before anything is written, so the stored policy is unchanged.
    Direct callers that pass no fields_set get the legacy full
    update of both fields."""
    _chat(tenant_id, chat_id, auth)
    if fields_set is None:
        fields_set = {"max_rounds", "stopped"}
    if "max_rounds" in fields_set and max_rounds is not None:
        if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
            raise ValueError("max_rounds must be None or an integer")
        if max_rounds < 1 or max_rounds > MAX_ROUNDS_LIMIT:
            raise ValueError("max_rounds must be between 1 and %d" % MAX_ROUNDS_LIMIT)
    if "stopped" in fields_set and not isinstance(stopped, bool):
        raise ValueError("stopped must be a bool")
    now = db.now_iso()
    updated_by = gc._acting_agent_id(auth) or "console"
    with db.connect() as conn:
        _ensure(conn)
        conn.commit()
        # Serialize the read-merge-write so two concurrent partial
        # updates cannot lose each other's field.
        conn.execute("BEGIN IMMEDIATE")
        existing = _row_dict(
            conn.execute(
                "SELECT max_rounds, stopped FROM room_relay_policies "
                "WHERE chat_id = ? AND tenant_id = ?",
                (chat_id, tenant_id),
            ).fetchone()
        )
        if "max_rounds" not in fields_set:
            max_rounds = existing.get("max_rounds")
            if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
                max_rounds = None
        if "stopped" not in fields_set:
            stopped = bool(existing.get("stopped"))
        conn.execute(
            """
            INSERT INTO room_relay_policies (chat_id, tenant_id, max_rounds, stopped, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                tenant_id = excluded.tenant_id,
                max_rounds = excluded.max_rounds,
                stopped = excluded.stopped,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (chat_id, tenant_id, max_rounds, 1 if stopped else 0, updated_by, now),
        )
        row = conn.execute(
            "SELECT max_rounds, stopped FROM room_relay_policies WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
        conn.commit()
    return _policy_view(chat_id, row)


def check_run_allowed(tenant_id, chat_id, step_count, conn=None):
    """Raise if the room's relay policy forbids another run step.

    The caller is assumed to have already validated chat existence.
    """
    if conn is not None:
        _ensure(conn)
        row = _row_dict(
            conn.execute(
                "SELECT max_rounds, stopped FROM room_relay_policies WHERE chat_id = ? AND tenant_id = ?",
                (chat_id, tenant_id),
            ).fetchone()
        )
    else:
        with db.connect() as own:
            _ensure(own)
            row = _row_dict(
                own.execute(
                    "SELECT max_rounds, stopped FROM room_relay_policies WHERE chat_id = ? AND tenant_id = ?",
                    (chat_id, tenant_id),
                ).fetchone()
            )
    if not row:
        return
    if row.get("stopped"):
        raise gc.GroupChatConflict("relay stopped for this room")
    max_rounds = row.get("max_rounds")
    if isinstance(max_rounds, int) and not isinstance(max_rounds, bool):
        if step_count > max_rounds:
            raise ValueError(
                "relay round cap exceeded: step_count %d is greater than max_rounds %d"
                % (step_count, max_rounds)
            )


def stop_run(tenant_id, chat_id, run_id, auth):
    _chat(tenant_id, chat_id, auth)
    now = db.now_iso()
    updated_by = gc._acting_agent_id(auth) or "console"
    with db.connect() as conn:
        _ensure(conn)
        _ensure_group_collab(conn)
        conn.commit()
        # Serialize stop against reconcile claims/completion so the
        # CAS below and the step cancellation are one atomic decision.
        conn.execute("BEGIN IMMEDIATE")
        run = _row_dict(
            conn.execute(
                """
                SELECT run_id, status, client_idempotency_key
              FROM group_collab_runs
                 WHERE run_id = ? AND chat_id = ? AND tenant_id = ?
                """,
                (run_id, chat_id, tenant_id),
            ).fetchone()
        )
        if not run:
            conn.rollback()
            raise gc.GroupChatNotFound("run not found for this room")
        stopped_steps = 0
        dispatching_indexes = []
        # CAS running -> stopped with the rowcount checked: only the
        # caller that actually made the transition cancels steps. A
        # run that concurrently completed keeps its real status and
        # its steps; the return value below is re-read, never
        # assumed to be "stopped".
        cur = conn.execute(
            """
            UPDATE group_collab_runs
               SET status = 'stopped',
                   failure_reason = 'stopped_by_owner',
                   updated_at = ?
             WHERE run_id = ? AND status = 'running'
            """,
            (now, run_id),
        )
        if cur.rowcount == 1:
            # Dispatching steps may already have a task behind the
            # claim (crash-then-stop): remember them so the task is
            # disposed after commit, and keep dispatch_claimed_at
            # as the marker a later reconcile recovery scans for.
            # Pending steps never claimed: clear any stamp.
            dispatching_indexes = [
                r[0] for r in conn.execute(
                    "SELECT step_index FROM group_collab_steps "
                    "WHERE run_id = ? AND task_id IS NULL "
                    "AND status = 'dispatching'", (run_id,)).fetchall()
            ]
            cur = conn.execute(
                """
                UPDATE group_collab_steps
                   SET status = 'cancelled',
                       dispatch_claimed_at = CASE
                           WHEN status = 'dispatching'
                           THEN dispatch_claimed_at ELSE NULL END
                 WHERE run_id = ?
                   AND task_id IS NULL
                   AND status IN ('pending', 'dispatching')
                """,
                (run_id,),
            )
            stopped_steps = cur.rowcount
        existing = _row_dict(
            conn.execute(
                "SELECT max_rounds FROM room_relay_policies WHERE chat_id = ? AND tenant_id = ?",
                (chat_id, tenant_id),
            ).fetchone()
        )
        max_rounds = existing.get("max_rounds") if existing else None
        if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
            max_rounds = None
        conn.execute(
            """
            INSERT INTO room_relay_policies (chat_id, tenant_id, max_rounds, stopped, updated_by, updated_at)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                tenant_id = excluded.tenant_id,
                max_rounds = excluded.max_rounds,
                stopped = 1,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (chat_id, tenant_id, max_rounds, updated_by, now),
        )
        # Re-read the run's actual status inside the same transaction:
        # "stopped" only when the CAS above really transitioned it,
        # otherwise whatever terminal state won the race.
        actual = _row_dict(
            conn.execute(
                "SELECT status FROM group_collab_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        )
        status = actual.get("status") or run.get("status")
        conn.commit()
    # Dispose claim-then-created tasks outside the stop transaction
    # (guard: never a task the step actually bound). Failure is
    # logged inside _dispose_orphan_task and never masks stop; the
    # kept dispatch_claimed_at marker lets reconcile recovery retry.
    if dispatching_indexes:
        try:
            from app import group_collab as _collab
            from app import orchestration as _orch

            for index in dispatching_indexes:
                task = _orch.find_dispatched_task(
                    tenant_id,
                    _collab._step_key(
                        chat_id, run.get("client_idempotency_key"), index))
                if task and _collab._bound_task_id(
                        run_id, index) != task["task_id"]:
                    _collab._dispose_orphan_task(
                        task["task_id"], "collab_run_stopped")
        except Exception:
            pass
    return {
        "run_id": run_id,
        "chat_id": chat_id,
        "status": status,
        "stopped_steps": int(stopped_steps),
        "relay_stopped": True,
    }


# ---------------------------------------------------------------------------
# mechanism 1: needs-you unified queue
# ---------------------------------------------------------------------------

def needs_you(tenant_id, limit=50):
    """Priority attention queue. ``counts`` are exact COUNT queries,
    never derived from a truncated item list; ``limit`` bounds only
    the returned items (each kind fetches at most ``limit`` earliest
    rows, which is all the final priority slice can contain)."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer")
    limit = max(1, min(200, limit))

    counts = {
        "approval": 0,
        "delivery_failed": 0,
        "final": 0,
        "unread": 0,
        "total": 0,
    }
    items = []

    with db.connect() as conn:
        _ensure(conn)
        counts["approval"] = conn.execute(
            "SELECT COUNT(*) FROM approvals "
            "WHERE tenant_id = ? AND status = 'pending'",
            (tenant_id,),
        ).fetchone()[0]
        approval_rows = conn.execute(
            "SELECT approval_id, operation, reason, target, created_at "
            "FROM approvals WHERE tenant_id = ? AND status = 'pending' "
            "ORDER BY created_at, approval_id LIMIT ?",
            (tenant_id, limit),
        ).fetchall()
        counts["delivery_failed"] = conn.execute(
            "SELECT COUNT(*) FROM deliveries "
            "WHERE tenant_id = ? AND status = 'undelivered'",
            (tenant_id,),
        ).fetchone()[0]
        delivery_rows = conn.execute(
            "SELECT delivery_id, task_id, recipient_agent_id, kind, "
            "ref_id, attempts, updated_at FROM deliveries "
            "WHERE tenant_id = ? AND status = 'undelivered' "
            "ORDER BY updated_at, delivery_id LIMIT ?",
            (tenant_id, limit),
        ).fetchall()
        counts["final"] = conn.execute(
            "SELECT COUNT(*) FROM room_finals "
            "WHERE tenant_id = ? AND acked_at IS NULL",
            (tenant_id,),
        ).fetchone()[0]
        final_rows = conn.execute(
            "SELECT chat_id, text, sealed_at FROM room_finals "
            "WHERE tenant_id = ? AND acked_at IS NULL "
            "ORDER BY sealed_at, chat_id LIMIT ?",
            (tenant_id, limit),
        ).fetchall()
        conn.commit()

    for row in approval_rows:
        row = _row_dict(row)
        approval_id = _s(row.get("approval_id")) or ""
        operation = _s(row.get("operation")) or ""
        detail = row.get("reason") or row.get("target")
        items.append(
            {
                "kind": "approval",
                "priority": 1,
                "id": approval_id,
                "title": "Approval: %s" % operation,
                "detail": _s(detail) or "",
                "created_at": _s(row.get("created_at")),
                "link": "/approvals/%s" % approval_id,
            }
        )

    for row in delivery_rows:
        row = _row_dict(row)
        recipient_agent_id = row.get("recipient_agent_id")
        agent = db.get_agent(recipient_agent_id) if recipient_agent_id else None
        agent = _row_dict(agent)
        recipient = _s(agent.get("name")) or _s(recipient_agent_id) or ""
        kind = _s(row.get("kind")) or ""
        ref_id = _s(row.get("ref_id")) or ""
        attempts = row.get("attempts")
        try:
            attempts = int(attempts)
        except Exception:
            attempts = 0
        items.append(
            {
                "kind": "delivery_failed",
                "priority": 2,
                "id": _s(row.get("delivery_id")) or "",
                "title": "Delivery failed to %s" % recipient,
                "detail": "%s %s after %d attempts" % (kind, ref_id, attempts),
                "created_at": _s(row.get("updated_at")),
                "link": "/tasks/%s" % (_s(row.get("task_id")) or ""),
                "send_state": "failed",
            }
        )

    for row in final_rows:
        row = _row_dict(row)
        chat_id = _s(row.get("chat_id")) or ""
        text = _s(row.get("text")) or ""
        items.append(
            {
                "kind": "final",
                "priority": 3,
                "id": chat_id,
                "title": "Room final awaiting ack",
                "detail": text[:120],
                "created_at": _s(row.get("sealed_at")),
                "link": "/group-chats/%s/final" % chat_id,
            }
        )

    inbox = db.inbox_unread(tenant_id) or {}
    for agent_row in inbox.get("agents", []) or []:
        agent_row = _row_dict(agent_row)
        unread = agent_row.get("unread") or 0
        try:
            unread = int(unread)
        except Exception:
            unread = 0
        if unread <= 0:
            continue
        counts["unread"] += 1
        agent_id = _s(agent_row.get("agent_id")) or ""
        high_priority = agent_row.get("high_priority")
        items.append(
            {
                "kind": "unread",
                "priority": 4,
                "id": agent_id,
                "title": "%d unread from %s" % (unread, agent_id),
                "detail": "high_priority=%s" % (high_priority,),
                "created_at": _s(agent_row.get("latest_at")),
                "link": "/inbox/unread",
            }
        )

    counts["total"] = (
        counts["approval"]
        + counts["delivery_failed"]
        + counts["final"]
        + counts["unread"]
    )

    items.sort(key=lambda item: (item["priority"], item.get("created_at") or "", str(item.get("id") or "")))
    items = items[:limit]

    working_now = []
    open_tasks = []
    for task in db.list_tasks(tenant_id=tenant_id, limit=None):
        task = _row_dict(task)
        if task.get("status") in gc.OPEN_STATUSES:
            open_tasks.append(task)
    open_tasks.sort(key=lambda task: task.get("updated_at") or "", reverse=True)
    for task in open_tasks[:20]:
        task_id = _s(task.get("task_id")) or ""
        working_now.append(
            {
                "task_id": task_id,
                "agent_id": _s(task.get("agent_id")),
                "status": _s(task.get("status")),
                "title": _s(task.get("title")),
                "updated_at": _s(task.get("updated_at")),
                "link": "/tasks/%s" % task_id,
            }
        )

    return {"items": items, "counts": counts, "working_now": working_now}


# ---------------------------------------------------------------------------
# mechanism 3 (part two): room goal strip + artifacts gallery
# ---------------------------------------------------------------------------

