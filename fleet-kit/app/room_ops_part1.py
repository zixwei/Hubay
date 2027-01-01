
GOAL_MAX_LENGTH = 400
FINAL_MAX_LENGTH = 8000
MAX_ROUNDS_LIMIT = 50

_SEND_STATE_MAP = {
    "pending": "sending",
    "acked": "accepted",
    "undelivered": "failed",
    "notice": "accepted",
}

_FINAL_PREFIX = "[FINAL]"

_TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled", "stopped")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _row_dict(row):
    """Normalize a dict-like DB row into a plain dict without ever raising."""
    if row is None:
        return {}
    if isinstance(row, dict):
        return row
    try:
        return dict(row)
    except Exception:
        try:
            return {k: row[k] for k in row.keys()}
        except Exception:
            return {}


def _s(value):
    """Pass every string from the DB through clean_surrogates."""
    if isinstance(value, str):
        return clean_surrogates(value)
    return value


def _ensure(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS room_goals (
            chat_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            goal TEXT NOT NULL,
            updated_by TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS room_finals (
            chat_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            text TEXT NOT NULL,
            sealed_by TEXT,
            sealed_at TEXT NOT NULL,
            acked_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS room_relay_policies (
            chat_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            max_rounds INTEGER,
            stopped INTEGER NOT NULL DEFAULT 0,
            updated_by TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )


def _ensure_group_collab(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_collab_runs (
            run_id TEXT PRIMARY KEY,
            chat_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            mode TEXT,
            status TEXT NOT NULL,
            goal TEXT,
            plan_json TEXT,
            client_idempotency_key TEXT,
            created_by TEXT,
            failure_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_collab_steps (
            run_id TEXT NOT NULL,
            step_index INTEGER NOT NULL,
            role TEXT,
            agent_id TEXT,
            task_id TEXT,
            status TEXT NOT NULL,
            instruction TEXT,
            dispatch_claimed_at TEXT,
            PRIMARY KEY (run_id, step_index)
        )
        """
    )


def _chat(tenant_id, chat_id, auth):
    return gc._get_chat_or_404(tenant_id, chat_id, agent_id=gc._acting_agent_id(auth))


def _clean_text(value, what, max_length):
    if not isinstance(value, str):
        raise ValueError("%s must be a string" % what)
    cleaned = clean_surrogates(value.strip())
    if not cleaned:
        raise ValueError("%s must not be empty" % what)
    if len(cleaned) > max_length:
        raise ValueError("%s must be at most %d characters" % (what, max_length))
    return cleaned


def _final_view(chat_id, row):
    row = _row_dict(row)
    return {
        "chat_id": chat_id,
        "text": _s(row.get("text")),
        "sealed": True,
        "sealed_by": _s(row.get("sealed_by")),
        "sealed_at": _s(row.get("sealed_at")),
        "acked_at": _s(row.get("acked_at")),
    }


def _goal_view(chat_id, row):
    row = _row_dict(row)
    return {
        "chat_id": chat_id,
        "goal": _s(row.get("goal")),
        "updated_by": _s(row.get("updated_by")),
        "updated_at": _s(row.get("updated_at")),
    }


def _policy_view(chat_id, row):
    row = _row_dict(row)
    max_rounds = row.get("max_rounds")
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
        max_rounds = None
    stopped = row.get("stopped")
    return {
        "chat_id": chat_id,
        "max_rounds": max_rounds,
        "stopped": bool(stopped),
    }


# ---------------------------------------------------------------------------
# mechanism 4: delivery send states + idempotent resend
# ---------------------------------------------------------------------------

def send_state(status):
    """Map a delivery status to the operator-facing three-state label.

    pending -> "sending", acked -> "accepted", undelivered -> "failed",
    notice -> "accepted" (the ledger row already landed), anything else
    (including None and non-strings) -> "failed". Never raises.

    Display vs action differ on purpose for unknown statuses: they
    read as "failed" here, but resend_delivery only re-arms a row
    whose stored status is exactly "undelivered", so an unknown
    status is a resend no-op (stored=False, row unchanged) rather
    than a guessed retry.
    """
    try:
        if not isinstance(status, str):
            return "failed"
        return _SEND_STATE_MAP.get(status, "failed")
    except Exception:
        return "failed"


def with_send_state(row):
    """Return a dict copy of *row* with a ``send_state`` key added."""
    if row is None:
        return None
    base = _row_dict(row)
    base["send_state"] = send_state(base.get("status"))
    return base


def resend_delivery(tenant_id, delivery_id):
    """Re-arm an undelivered delivery with a compare-and-set update.

    Returns ``(row_with_send_state, stored_bool)`` or ``(None, False)``
    when the delivery is unknown or belongs to another tenant. acked /
    notice / pending rows are no-ops, and so is any unknown status
    (it displays as send_state "failed" but is not guessed into a
    retry); only a row still marked ``undelivered`` is flipped back
    to ``pending`` at urgent level.
    """
    with db.connect() as conn:
        _ensure(conn)
        row = _row_dict(
            conn.execute(
                "SELECT * FROM deliveries WHERE delivery_id = ? AND tenant_id = ?",
                (delivery_id, tenant_id),
            ).fetchone()
        )
        if not row:
            return None, False
        status = row.get("status")
        if status == "undelivered":
            now = db.now_iso()
            cur = conn.execute(
                """
                UPDATE deliveries
                   SET status = 'pending',
                       attempts = 1,
                       next_retry_at = ?,
                       last_attempt_at = ?,
                       updated_at = ?,
                       level = 'urgent'
                 WHERE delivery_id = ?
                   AND tenant_id = ?
                   AND status = 'undelivered'
                """,
                (now, now, now, delivery_id, tenant_id),
            )
            stored = cur.rowcount == 1
            conn.commit()
            fresh = _row_dict(
                conn.execute(
                    "SELECT * FROM deliveries WHERE delivery_id = ? AND tenant_id = ?",
                    (delivery_id, tenant_id),
                ).fetchone()
            )
            return with_send_state(fresh or row), stored
        return with_send_state(row), False


# ---------------------------------------------------------------------------
# mechanism 3 (part one): room goal strip
# ---------------------------------------------------------------------------

def set_goal(tenant_id, chat_id, goal, auth):
    _chat(tenant_id, chat_id, auth)
    cleaned = _clean_text(goal, "goal", GOAL_MAX_LENGTH)
    now = db.now_iso()
    updated_by = gc._acting_agent_id(auth) or "console"
    with db.connect() as conn:
        _ensure(conn)
        conn.execute(
            """
            INSERT INTO room_goals (chat_id, tenant_id, goal, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                tenant_id = excluded.tenant_id,
                goal = excluded.goal,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (chat_id, tenant_id, cleaned, updated_by, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT goal, updated_by, updated_at FROM room_goals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    return _goal_view(chat_id, row)


def get_goal(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT goal, updated_by, updated_at FROM room_goals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    if row is None:
        return {"chat_id": chat_id, "goal": None, "updated_by": None, "updated_at": None}
    return _goal_view(chat_id, row)


# ---------------------------------------------------------------------------
# mechanism 2 (part one): [FINAL] consensus seal
# ---------------------------------------------------------------------------

def seal_final(tenant_id, chat_id, text, auth):
    _chat(tenant_id, chat_id, auth)
    cleaned = _clean_text(text, "final", FINAL_MAX_LENGTH)
    if cleaned[:len(_FINAL_PREFIX)].lower() == _FINAL_PREFIX.lower():
        cleaned = cleaned[len(_FINAL_PREFIX):].strip()
        if not cleaned:
            raise ValueError("final must not be empty after the [FINAL] prefix")
    sealed_by = gc._acting_agent_id(auth) or "console"
    now = db.now_iso()
    with db.connect() as conn:
        _ensure(conn)
        existing = _row_dict(
            conn.execute(
                "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
                (chat_id, tenant_id),
            ).fetchone()
        )
        if existing:
            if existing.get("text") == cleaned:
                return _final_view(chat_id, existing), False
            raise gc.GroupChatConflict("a different final is already sealed for this room")
        try:
            conn.execute(
                """
                INSERT INTO room_finals (chat_id, tenant_id, text, sealed_by, sealed_at, acked_at)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (chat_id, tenant_id, cleaned, sealed_by, now),
            )
        except sqlite3.IntegrityError:
            # Concurrent seal won the race: same text is the idempotent
            # duplicate, different text is the same 409 as above.
            conn.rollback()
            winner = _row_dict(
                conn.execute(
                    "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
                    (chat_id, tenant_id),
                ).fetchone()
            )
            if winner and winner.get("text") == cleaned:
                return _final_view(chat_id, winner), False
            raise gc.GroupChatConflict(
                "a different final is already sealed for this room")
        conn.commit()
        row = conn.execute(
            "SELECT text, sealed_by, sealed_at, acked_at FROM room_finals WHERE chat_id = ? AND tenant_id = ?",
            (chat_id, tenant_id),
        ).fetchone()
    return _final_view(chat_id, row), True


