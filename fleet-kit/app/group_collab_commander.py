def _commander_card_id(chat_id, client_key, index, step=None,
                       commander=None):
    # The id binds the card content + assignee + commander: a retry
    # with the same content reuses its card, while different content
    # under the same client key can never silently inherit the old
    # card (and its old instruction) by id collision.
    content = ""
    if step is not None:
        content = json.dumps(
            {"card": step.get("card"), "assignee": step.get("agent_id"),
             "commander": commander},
            sort_keys=True, ensure_ascii=False, default=str)
    digest = hashlib.sha256(clean_surrogates(
        f"{chat_id}|commander-card|{client_key}|{index}|{content}"
    ).encode("utf-8")).hexdigest()
    return "T-cmd-" + digest[:12]


# Commander creation is serialized in-process: existing-run check,
# confirmation consumption, card landing and run insert are one
# critical section, so a concurrent same-key writer can never land
# a second card set that the loser then orphans.
_COMMANDER_CREATE_LOCK = threading.Lock()
MAX_REVIEW_RETURNS = 10


def _consume_confirmations(tenant_id, chat_id, client_key, steps):
    """One-time consumption of R-01 confirmations, bound to the
    dispatch instance (tenant|chat|client_key|index). Same-instance
    retry is idempotent; the same confirmation in any other run or
    assignment index is a replay and refused. Returns fingerprints
    newly consumed by this attempt (released on any later failure)."""
    consumed = []
    with db.connect() as conn:
        _ensure(conn)
        for index, step in enumerate(steps[:-1]):
            fingerprint = step.get("confirmation_fingerprint")
            if not fingerprint:
                continue
            instance = f"{tenant_id}|{chat_id}|{client_key}|{index}"
            row = conn.execute(
                "SELECT tenant_id, instance FROM "
                "group_collab_confirmations WHERE fingerprint = ?",
                (fingerprint,)).fetchone()
            if row is not None:
                if row["tenant_id"] == tenant_id \
                        and row["instance"] == instance:
                    continue
                conn.rollback()
                _release_confirmations(consumed)
                raise ValueError(
                    "R-01 confirmation already consumed by another "
                    "dispatch instance; per-instance consent required, "
                    "re-confirm for this run")
            conn.execute(
                "INSERT INTO group_collab_confirmations "
                "(fingerprint, tenant_id, instance, created_at) "
                "VALUES (?,?,?,?)",
                (fingerprint, tenant_id, instance, db.now_iso()))
            consumed.append(fingerprint)
        conn.commit()
    return consumed


def _release_confirmations(fingerprints):
    if not fingerprints:
        return
    with db.connect() as conn:
        _ensure(conn)
        marks = ",".join("?" for _ in fingerprints)
        conn.execute(
            f"DELETE FROM group_collab_confirmations "
            f"WHERE fingerprint IN ({marks})", fingerprints)
        conn.commit()


def _void_cards(tenant_id, auth, card_ids):
    """Compensation void with one retry; returns card ids that could
    NOT be voided. Failures are never silently swallowed (B3-R3):
    callers surface them in the raised error / audit."""
    from app import fleet as fleet_service
    failed = []
    for card_id in card_ids:
        for attempt in (1, 2):
            try:
                fleet_service.transition(
                    tenant_id, auth, card_id, "void",
                    "commander dispatch rolled back: card landing failed")
                break
            except Exception:  # noqa: BLE001 -- compensation, retried
                if attempt == 2:
                    logger.exception(
                        "commander card void failed card=%s", card_id)
                    failed.append(card_id)
    return failed


def _create_commander_cards(tenant_id, chat_id, goal, commander, steps,
                            client_key, auth):
    """Land every assignment on a fleet board card BEFORE any hub
    dispatch. Deterministic card ids make a retry idempotent: an
    already-created LIVE card for this run+step is reused, never
    doubled. A card voided by a previous attempt's compensation is
    never reused (B3-R5 retry): the retry lands a fresh generation
    id (-r2, -r3, ...) so a released confirmation can actually be
    reused and the step never points at a void card. Any card
    failure raises ValueError and no run is stored."""
    from app import fleet as fleet_service
    from octopus.fleet import FleetError

    created = []
    for index, step in enumerate(steps[:-1]):
        card = step["card"]
        base_id = _commander_card_id(chat_id, client_key, index,
                                     step=step, commander=commander)
        binding = card["conclusion_binding"]
        change = card["change_record"]
        generation = 1
        while True:
            card_id = base_id if generation == 1 else \
                f"{base_id}-r{generation}"
            try:
                fleet_service.add_task(
                    tenant_id, auth, card_id,
                    gc._task_title("commander", goal),
                    reviewer=commander, assignee=step["agent_id"],
                    acceptance="; ".join([
                        f"lease_minutes={card['lease_minutes']}",
                        f"change_record: {change['change']} "
                        f"(impact: {change['impact']})",
                        f"conclusion_binding: instruction_version="
                        f"{binding['instruction_version']} "
                        f"head={binding['head']} "
                        f"invalidation={binding['invalidation']}",
                    ]),
                    instruction=card["instruction"],
                    deliverables=card["deliverables"],
                    acceptance_criteria=card["acceptance_criteria"],
                    non_goals=card["non_goals"],
                    confirm_category=True)
            except Exception as exc:  # noqa: BLE001 -- B3-R3: ANY failure
                if isinstance(exc, FleetError) and "exists" in str(exc):
                    try:
                        existing = fleet_service.read_board(
                            tenant_id).tasks.get(card_id)
                    except Exception as read_exc:  # noqa: BLE001
                        # Cannot tell live from dead: compensate this
                        # attempt's cards, never orphan them behind
                        # a board-read failure.
                        unvoided = _void_cards(
                            tenant_id, auth, created)
                        suffix = (f"; WARNING unvoided orphan cards "
                                  f"{unvoided}" if unvoided else "")
                        raise ValueError(
                            f"commander card {card_id} exists but "
                            f"board read failed: {read_exc}{suffix}"
                        ) from read_exc
                    status = str(getattr(
                        getattr(existing, "status", None), "value",
                        getattr(existing, "status", ""))).lower()
                    if status in ("void", "cancelled", "done",
                                  "completed"):
                        generation += 1
                        if generation > 10000:
                            raise ValueError(
                                f"commander card {base_id}: too many "
                                "void generations") from exc
                        continue
                    # Idempotent retry: live card already landed.
                    step["card_id"] = card_id
                    break
                # Atomic landing: void every card THIS attempt
                # created, whatever the exception type, so a partial
                # failure never orphans a board card (pre-existing
                # reused cards stay). Void failures surface.
                unvoided = _void_cards(tenant_id, auth, created)
                suffix = (f"; WARNING unvoided orphan cards {unvoided}"
                          if unvoided else "")
                raise ValueError(
                    f"commander card {card_id} rejected: {exc}{suffix}"
                ) from exc
            created.append(card_id)
            step["card_id"] = card_id
            break
    return created

