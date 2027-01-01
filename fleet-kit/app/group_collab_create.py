def create_run(tenant_id, chat_id, mode, goal, participants, lead_reviewer,
               chain, commander, assignments, client_key, auth,
               drafter=None, reviewer=None, finalizer=None):
    """Returns (view, stored, newly_dispatched). Commander creation
    holds the create lock across existing-check + confirmation
    consumption + card landing + run insert (B3 atomicity)."""
    if mode == "commander":
        with _COMMANDER_CREATE_LOCK:
            return _create_run_inner(
                tenant_id, chat_id, mode, goal, participants,
                lead_reviewer, chain, commander, assignments,
                client_key, auth, drafter=drafter, reviewer=reviewer,
                finalizer=finalizer)
    return _create_run_inner(
        tenant_id, chat_id, mode, goal, participants, lead_reviewer,
        chain, commander, assignments, client_key, auth,
        drafter=drafter, reviewer=reviewer, finalizer=finalizer)


def _create_run_inner(tenant_id, chat_id, mode, goal, participants,
                      lead_reviewer, chain, commander, assignments,
                      client_key, auth, drafter=None, reviewer=None,
                      finalizer=None):
    chat = _chat(tenant_id, chat_id, auth)
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    if not isinstance(goal, str) or not goal.strip() or len(goal) > GOAL_MAX_LENGTH:
        raise ValueError(f"goal must be 1-{GOAL_MAX_LENGTH} characters")
    actor = gc._acting_agent_id(auth) or "user"
    steps, plan = _plan(mode, participants, lead_reviewer, chain,
                        commander, assignments, drafter=drafter,
                        reviewer=reviewer, finalizer=finalizer, actor=actor)
    _validate_members(tenant_id, chat_id,
                      [s["agent_id"] for s in steps], f"{mode} participants")
    consumed_confirmations = []
    created_cards = []
    if mode == "commander":
        # Idempotent retry: an existing run for this client key is
        # returned as-is; never create/reuse board cards for a
        # (possibly different) payload under the same key.
        with db.connect() as conn:
            _ensure(conn)
            row = conn.execute(
                "SELECT * FROM group_collab_runs WHERE chat_id = ? AND "
                "client_idempotency_key = ?", (chat_id, client_key)
            ).fetchone()
        if row is not None:
            view, dispatched = _reconcile(tenant_id, chat, dict(row), auth)
            return view, False, dispatched
        consumed_confirmations = _consume_confirmations(
            tenant_id, chat_id, client_key, steps)
        try:
            created_cards = _create_commander_cards(
                tenant_id, chat_id, goal, commander, steps, client_key,
                auth)
        except Exception:
            _release_confirmations(consumed_confirmations)
            raise
    # Compensation boundary (B3-R5): from card landing through the
    # run-row commit, ANY failure voids this attempt's created cards
    # and releases its consumed confirmations -- a stopped room /
    # round cap, step insert, envelope or commit raising after the
    # cards landed must not orphan live T-cmd-* cards or burn the
    # confirmation. Once the run row commits (or the same-key race
    # path already compensated), failures no longer void: the run
    # exists and its cards are legitimately landed.
    state = {"committed": False, "compensated": False}
    try:
        if mode == "commander":
            for assignment, step in zip(plan["assignments"], steps):
                assignment["card_id"] = step["card_id"]
        return _insert_and_dispatch_run(
            tenant_id, chat, chat_id, mode, goal, steps, plan,
            client_key, auth, created_cards, consumed_confirmations,
            state)
    except Exception as exc:
        if state["committed"] or state["compensated"] or (
                not created_cards and not consumed_confirmations):
            raise
        unvoided = _void_cards(tenant_id, auth, created_cards)
        try:
            _release_confirmations(consumed_confirmations)
        except Exception as release_exc:  # noqa: BLE001 -- surface both
            raise ValueError(
                f"commander dispatch failed after card landing: "
                f"{exc}; confirmation release also failed: "
                f"{release_exc}; unvoided orphan cards {unvoided}"
            ) from exc
        if unvoided:
            raise ValueError(
                f"commander dispatch failed after card landing: "
                f"{exc}; WARNING unvoided orphan cards {unvoided}"
            ) from exc
        raise


def _insert_and_dispatch_run(tenant_id, chat, chat_id, mode, goal,
                             steps, plan, client_key, auth,
                             created_cards, consumed_confirmations,
                             state):
    now = db.now_iso()
    run_id = "gcr-" + str(uuid.uuid4())
    existing = None
    with db.connect() as conn:
        _ensure(conn)
        try:
            conn.execute(
                "INSERT INTO group_collab_runs (run_id, chat_id, tenant_id, "
                "mode, status, goal, plan_json, client_idempotency_key, "
                "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, chat_id, tenant_id, mode, "running", goal,
                 json.dumps(plan), client_key, gc._acting_agent_id(auth),
                 now, now))
        except sqlite3.IntegrityError:
            conn.rollback()
            row = conn.execute(
                "SELECT * FROM group_collab_runs WHERE chat_id = ? AND "
                "client_idempotency_key = ?", (chat_id, client_key)).fetchone()
            existing = dict(row)
        if existing is None:
            # Room relay policy (app/room_ops.py): a stopped room or a
            # step count over the round cap refuses the NEW run inside
            # the same transaction (rollback leaves nothing written).
            # An idempotent retry of an existing run skips this gate.
            from app import room_ops
            try:
                room_ops.check_run_allowed(
                    tenant_id, chat_id, len(steps), conn=conn)
            except Exception:
                conn.rollback()
                raise
            for i, step in enumerate(steps):
                conn.execute(
                    "INSERT INTO group_collab_steps (run_id, step_index, role, "
                    "agent_id, task_id, status, instruction) "
                    "VALUES (?,?,?,?,NULL,'pending',?)",
                    (run_id, i, step["role"], step["agent_id"],
                     step["instruction"]))
            envelope = gc._envelope(tenant_id, chat_id, "group.collab.created", {
                "chat_id": chat_id, "run_id": run_id, "mode": mode,
                "agents": [s["agent_id"] for s in steps],
            }, sender_agent_id=gc._acting_agent_id(auth))
            db.insert_hub_event(conn, tenant_id=tenant_id, task_id=chat_id,
                                event_type="group.collab.created",
                                envelope=envelope)
            conn.commit()
            state["committed"] = True
            run = _load_run(conn, chat_id, run_id)
    if existing is not None:
        # Lost a cross-process same-key race after landing cards:
        # void this attempt's cards and release its confirmations so
        # the loser never orphans board cards.
        state["compensated"] = True
        unvoided = _void_cards(tenant_id, auth, created_cards)
        _release_confirmations(consumed_confirmations)
        if unvoided:
            raise ValueError(
                "commander dispatch lost a same-key race and could "
                f"not void its cards {unvoided}; manual cleanup "
                "required")
        # Reconcile only after the connection above is returned:
        # _reconcile borrows its own connections, and a nested borrow
        # here fail-fasts to 503 under contention (F6 variant).
        view, dispatched = _reconcile(tenant_id, chat, existing, auth)
        return view, False, dispatched
    audit.record(tenant_id, "group.collab.create", chat_id, {
        "chat_id": chat_id, "run_id": run_id, "mode": mode,
        "principal": audit.principal(auth)})
    view, dispatched = _reconcile(tenant_id, chat, run, auth)
    return view, True, dispatched


