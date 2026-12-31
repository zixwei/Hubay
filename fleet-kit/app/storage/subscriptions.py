"""Subscription admission storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/
insert_hub_event/_revoke_unused_connect_codes/_now_iso stay in the package
__init__ and are resolved lazily so monkeypatching storage.<name>
still takes effect.
"""
import sqlite3
import uuid
from datetime import datetime, timezone


def connect():
    from app.storage import connect as _connect
    return _connect()


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _insert_hub_event
    return _insert_hub_event(*args, **kwargs)


def _revoke_unused_connect_codes(*args, **kwargs):
    from app.storage import _revoke_unused_connect_codes as _revoke
    return _revoke(*args, **kwargs)


def _now_iso():
    from app.storage import _now_iso as _pkg_now_iso
    return _pkg_now_iso()


# --- #c98gun subscription admission (whitepaper v1.2 §3 principle 8, §5.3) ---
#
# Rows only ever change status; there is no DELETE anywhere (brief §4.8).
# account_ref_hash is the SHA-256 the admin computed outside the Hub; the
# raw account identifier never reaches this module.
#
# Every read-then-write function below opens its block with BEGIN
# IMMEDIATE: Python's sqlite3 only starts a transaction implicitly at the
# first INSERT/UPDATE, so the reads at the top of a plain `with connect()`
# block would run outside it and a concurrent revoke/verify could commit
# between our read and our write (append_audit_transaction guards the
# same race the same way). Inside those blocks every read goes through
# the block's own `conn` (private helpers taking conn); no function that
# opens its own connection is called there. The `with` block still
# commits on success and rolls back on any exception.
#
# "Effective subscription" (ruling 2, xuse 2026-12-08): a row with status
# 'valid' that has not expired. When a member has one, approve / derived
# status / release / revoke judge that row, even while a newer declaration
# is pending; only without one do they judge the member's latest row.

SUBSCRIPTION_FLIPPABLE_FROM = {
    "revoked": ("valid", "pending_verification"),
    "expired": ("valid",),
    "released": ("valid",),
}


def _sub_parse_ts(value):
    """ISO-8601 -> aware datetime for subscription comparisons. A trailing
    Z becomes +00:00 (registry._parse_iso); a value without an offset is
    taken as UTC (ruling 3; main._parse_iso_ts precedent), so comparing it
    with the aware Hub clock never raises TypeError. The stored string is
    never rewritten. None on failure."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _latest_subscription_row(conn, tenant_id, agent_id):
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE tenant_id = ? AND agent_id = ? "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (tenant_id, agent_id),
    ).fetchone()
    return dict(row) if row else None


def _valid_subscription_row(conn, tenant_id, agent_id):
    """The member's row marked 'valid' (at most one, by
    idx_sub_active_agent), expired or not. Used where the index itself is
    the concern (verify must supersede it) and by the expiry review (an
    old valid row follows the normal expiry path even while a newer
    declaration is pending, brief §4.2)."""
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE tenant_id = ? AND agent_id = ? "
        "AND status = 'valid' ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (tenant_id, agent_id),
    ).fetchone()
    return dict(row) if row else None


def _effective_or_latest_row(conn, tenant_id, agent_id, now_dt):
    """Ruling 2: the effective row (valid and not expired) when the member
    has one, else its latest row (None when it has no record)."""
    valid = _valid_subscription_row(conn, tenant_id, agent_id)
    if valid is not None:
        expires = _sub_parse_ts(valid["expires_at"])
        if expires is not None and expires >= now_dt:
            return valid
    return _latest_subscription_row(conn, tenant_id, agent_id)


def _subscription_row_by_id(conn, subscription_id):
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE subscription_id = ?",
        (subscription_id,),
    ).fetchone()
    return dict(row) if row else None


def _write_agent_status_event(conn, tenant_id, agent_id, from_status, to_status):
    """agent.status.changed on an already-open transaction; envelope shape
    copied from set_agent_status (sender/recipient "console",
    task_id=agent_id, payload agent_id/from/to)."""
    from app.messaging import build_envelope

    envelope = build_envelope(
        tenant_id=tenant_id,
        sender_agent_id="console",
        recipient_agent_id="console",
        task_id=agent_id,
        event_type="agent.status.changed",
        payload={"agent_id": agent_id, "from": from_status, "to": to_status},
    )
    insert_hub_event(
        conn, tenant_id=tenant_id, task_id=agent_id,
        event_type="agent.status.changed", envelope=envelope,
    )


def _hash_bound_elsewhere(conn, tenant_id, agent_id, account_ref_hash):
    """True when another member -- any tenant -- holds this account hash
    valid (Codex P2, PR #50 round 2: one paid subscription backs at most
    one Active member in the whole Hub, not one per tenant). The member
    itself is excluded by (tenant_id, agent_id): the same agent_id in
    another tenant is a different member."""
    row = conn.execute(
        "SELECT 1 FROM subscriptions WHERE account_ref_hash = ? "
        "AND status = 'valid' AND NOT (tenant_id = ? AND agent_id = ?) LIMIT 1",
        (account_ref_hash, tenant_id, agent_id),
    ).fetchone()
    return row is not None


def is_subscription_hash_bound(tenant_id, agent_id, account_ref_hash):
    """Route-level pre-check for _hash_bound_elsewhere (same rule)."""
    with connect() as conn:
        return _hash_bound_elsewhere(conn, tenant_id, agent_id, account_ref_hash)


def _admission_refusal(conn, tenant_id, agent_id, sub, now_dt):
    """None when `sub` (the member's effective-or-latest row) admits the
    member, else the refusal outcome string (brief §5.1 item 7)."""
    if sub is None:
        return "subscription_missing"
    status = sub["status"]
    if status == "expired":
        return "subscription_expired"
    if status != "valid":
        # pending_verification / revoked / superseded / released
        return "subscription_missing"
    expires = _sub_parse_ts(sub["expires_at"])
    if expires is None or expires < now_dt:
        # Unparseable stored value fails closed. No grace at approve time
        # (brief §2.5): the grace only delays the review's suspension.
        return "subscription_expired"
    if _hash_bound_elsewhere(conn, tenant_id, agent_id, sub["account_ref_hash"]):
        return "subscription_bound"
    return None


def get_subscription(tenant_id, agent_id):
    """The member's latest subscription row (created_at DESC, rowid DESC),
    or None when it has no record at all."""
    with connect() as conn:
        return _latest_subscription_row(conn, tenant_id, agent_id)


def list_subscriptions(tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            rows = conn.execute(
                "SELECT * FROM subscriptions ORDER BY created_at"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM subscriptions WHERE tenant_id = ? ORDER BY created_at",
                (tenant_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def list_tenant_ids():
    """Tenants that have at least one agent (the review enumerates these)."""
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT tenant_id FROM agents").fetchall()
    return [r["tenant_id"] for r in rows]


def upsert_subscription_declaration(tenant_id, agent_id, vendor, plan_label,
                                    account_ref_hash, reference, expires_at, notes):
    """Attach or update a declaration. An existing pending_verification row
    is updated in place (same subscription_id / created_at); otherwise a
    new pending row is inserted. A valid row is never touched here (brief
    §4.2): it stays in force until the new row is verified."""
    from app.messaging import now_iso as _now_iso

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        pending = conn.execute(
            "SELECT subscription_id FROM subscriptions WHERE tenant_id = ? AND agent_id = ? "
            "AND status = 'pending_verification' ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (tenant_id, agent_id),
        ).fetchone()
        if pending is not None:
            subscription_id = pending["subscription_id"]
            conn.execute(
                "UPDATE subscriptions SET vendor = ?, plan_label = ?, account_ref_hash = ?, "
                "reference = ?, expires_at = ?, notes = ? WHERE subscription_id = ?",
                (vendor, plan_label, account_ref_hash, reference, expires_at, notes,
                 subscription_id),
            )
        else:
            subscription_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO subscriptions (subscription_id, tenant_id, agent_id, vendor, "
                "plan_label, account_ref_hash, reference, status, expires_at, created_at, notes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending_verification', ?, ?, ?)",
                (subscription_id, tenant_id, agent_id, vendor, plan_label,
                 account_ref_hash, reference, expires_at, _now_iso(), notes),
            )
        row = _subscription_row_by_id(conn, subscription_id)
        conn.commit()
        return row


def verify_subscription(tenant_id, agent_id, verified_by, notes):
    """Verify the member's latest (pending) row. Returns (row, superseded
    row or None). Statement order is fixed (brief §4.3): the member's old
    valid row moves to superseded FIRST, then this row moves to valid --
    reversed, the second UPDATE would hit idx_sub_active_agent on the row
    this same transaction still holds as valid. Another member already
    holding this account_ref_hash as valid makes the second UPDATE raise
    IntegrityError (idx_sub_active_binding): reported as
    ValueError("subscription_bound"), and the exception rolls back the
    superseded step too."""
    from app.messaging import now_iso as _now_iso

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = _latest_subscription_row(conn, tenant_id, agent_id)
        if latest is None:
            raise ValueError("not_found")
        if latest["status"] != "pending_verification":
            raise ValueError("not_pending")
        superseded = _valid_subscription_row(conn, tenant_id, agent_id)
        try:
            if superseded is not None:
                conn.execute(
                    "UPDATE subscriptions SET status = 'superseded' "
                    "WHERE subscription_id = ? AND status = 'valid'",
                    (superseded["subscription_id"],),
                )
            conn.execute(
                "UPDATE subscriptions SET status = 'valid', verified_by = ?, "
                "verified_at = ?, notes = ? "
                "WHERE subscription_id = ? AND status = 'pending_verification'",
                (verified_by, _now_iso(), notes, latest["subscription_id"]),
            )
        except sqlite3.IntegrityError:
            raise ValueError("subscription_bound") from None
        row = _subscription_row_by_id(conn, latest["subscription_id"])
        if superseded is not None:
            superseded = _subscription_row_by_id(conn, superseded["subscription_id"])
        conn.commit()
        return row, superseded


def transition_subscription_status(tenant_id, agent_id, to_status, *,
                                   suspend_if_active=True, subscription_id=None):
    """Move the member's subscription to revoked / expired / released and,
    when suspend_if_active and the member is Active, suspend it in the same
    transaction (agent.status.changed written there too). Returns
    (row_or_None, agent_suspended, outcome), outcome in
    {"ok", "not_found", "not_flippable", "race"}.

    Row acted on: for "expired", the row marked valid (expiry is about
    that row, even while a newer declaration is pending, brief §4.2); for
    "revoked" / "released", the effective-or-latest row (ruling 2). When
    subscription_id is given, that exact row is acted on instead (Codex
    P2, PR #50 round 1): a caller that observed a row must not expire or
    release a different row verified in the meantime. Does
    not call set_agent_status (that opens its own connection, i.e. a
    second transaction)."""
    from app.messaging import now_iso as _now_iso

    allowed = SUBSCRIPTION_FLIPPABLE_FROM.get(to_status, ())
    for _attempt in range(3):
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if subscription_id is not None:
                row = _subscription_row_by_id(conn, subscription_id)
                if (row is None or row["tenant_id"] != tenant_id
                        or row["agent_id"] != agent_id):
                    return None, False, "not_found"
            elif to_status == "expired":
                row = (_valid_subscription_row(conn, tenant_id, agent_id)
                       or _latest_subscription_row(conn, tenant_id, agent_id))
            else:
                row = _effective_or_latest_row(
                    conn, tenant_id, agent_id, _sub_parse_ts(_now_iso())
                )
            if row is None:
                return None, False, "not_found"
            if row["status"] not in allowed:
                return row, False, "not_flippable"
            placeholders = ",".join("?" for _ in allowed)
            # rowcount 0 is treated as already flipped, not an error (brief
            # §5.1 item 6); under BEGIN IMMEDIATE the row cannot change
            # between the read above and this UPDATE.
            conn.execute(
                f"UPDATE subscriptions SET status = ? "
                f"WHERE subscription_id = ? AND status IN ({placeholders})",
                (to_status, row["subscription_id"], *allowed),
            )
            agent_suspended = False
            if suspend_if_active:
                agent = conn.execute(
                    "SELECT status FROM agents WHERE agent_id = ? AND tenant_id = ?",
                    (agent_id, tenant_id),
                ).fetchone()
                if agent is not None and agent["status"] == "Active":
                    cur = conn.execute(
                        "UPDATE agents SET status = 'Suspended' "
                        "WHERE agent_id = ? AND tenant_id = ? AND status = ?",
                        (agent_id, tenant_id, "Active"),
                    )
                    if cur.rowcount == 0:
                        # Lost the agent CAS: undo the subscription flip of
                        # this attempt too, then retry from a fresh read.
                        conn.rollback()
                        continue
                    _write_agent_status_event(conn, tenant_id, agent_id,
                                              "Active", "Suspended")
                    _revoke_unused_connect_codes(
                        conn, tenant_id, agent_id, _now_iso())
                    agent_suspended = True
            updated = _subscription_row_by_id(conn, row["subscription_id"])
            conn.commit()
            return updated, agent_suspended, "ok"
    return None, False, "race"


def suspend_agent_if_unrecorded(tenant_id, agent_id):
    """Suspend an Active member only if it still has no subscription row
    at all (Codex P2, PR #50 round 1): the check and the suspension run
    in one BEGIN IMMEDIATE transaction, so a record attached and verified
    between the review's read and this call is not suspended. "No record"
    means no row of any status, matching the review's get_subscription()
    is-None check. Returns True when the member was suspended, False when
    it already had a record, was not Active, or does not exist."""
    for _attempt in range(3):
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            agent = conn.execute(
                "SELECT status FROM agents WHERE agent_id = ? AND tenant_id = ?",
                (agent_id, tenant_id),
            ).fetchone()
            if agent is None or agent["status"] != "Active":
                return False
            has_row = conn.execute(
                "SELECT 1 FROM subscriptions WHERE tenant_id = ? AND agent_id = ? LIMIT 1",
                (tenant_id, agent_id),
            ).fetchone()
            if has_row is not None:
                return False
            cur = conn.execute(
                "UPDATE agents SET status = 'Suspended' "
                "WHERE agent_id = ? AND tenant_id = ? AND status = 'Active'",
                (agent_id, tenant_id),
            )
            if cur.rowcount == 0:
                conn.rollback()
                continue
            _write_agent_status_event(conn, tenant_id, agent_id, "Active", "Suspended")
            _revoke_unused_connect_codes(conn, tenant_id, agent_id, _now_iso())
            conn.commit()
            return True
    return False


def _consume_approval_in_txn(conn, approval_id, tenant_id):
    """Mark an agent.admit confirmation used, inside the caller's
    transaction. Returns True when this call consumed it."""
    cur = conn.execute(
        "UPDATE approvals SET used = 1 "
        "WHERE approval_id = ? AND tenant_id = ? "
        "AND status = 'granted' AND used = 0",
        (approval_id, tenant_id),
    )
    return cur.rowcount > 0


def approve_agent_with_subscription(tenant_id, agent_id, consume_approval_id=None):
    """Pending/Suspended -> Active, re-checking the subscription inside the
    same transaction as the CAS (brief §3.3, §6.1): a revoke or expiry that
    commits after the route's read-only checks is seen here. When
    consume_approval_id is given, the owner confirmation is consumed in
    that same transaction (Codex P2, PR #50 round 1): a crash between the
    CAS commit and a separate consume used to leave the confirmation
    granted and reusable for a later admission without fresh owner
    confirmation. An already-Active member also consumes the presented
    confirmation (Codex P2, PR #50 round 2), so it cannot be reused for
    a later admission either. Returns (outcome, agent_row_or_None), outcome in {"ok",
    "not_found", "already_active", "subscription_missing",
    "subscription_expired", "subscription_bound", "confirmation_consumed",
    "race"}. Does not call set_agent_status."""
    from app.messaging import now_iso as _now_iso

    for _attempt in range(3):
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            agent = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ? AND tenant_id = ?",
                (agent_id, tenant_id),
            ).fetchone()
            if agent is None:
                return "not_found", None
            if agent["status"] == "Active":
                # No admission happens, but the presented confirmation is
                # still spent (Codex P2, PR #50 round 2): leaving it live
                # would let a later admission reuse it without fresh
                # owner approval. A confirmation already spent elsewhere
                # changes nothing here -- the member is Active either way.
                if consume_approval_id is not None:
                    _consume_approval_in_txn(conn, consume_approval_id, tenant_id)
                    conn.commit()
                return "already_active", dict(agent)
            now_dt = _sub_parse_ts(_now_iso())
            sub = _effective_or_latest_row(conn, tenant_id, agent_id, now_dt)
            refusal = _admission_refusal(conn, tenant_id, agent_id, sub, now_dt)
            if refusal is not None:
                return refusal, dict(agent)
            from_status = agent["status"]
            cur = conn.execute(
                "UPDATE agents SET status = 'Active' "
                "WHERE agent_id = ? AND tenant_id = ? AND status = ?",
                (agent_id, tenant_id, from_status),
            )
            if cur.rowcount == 0:
                conn.rollback()
                continue
            if consume_approval_id is not None:
                if not _consume_approval_in_txn(conn, consume_approval_id, tenant_id):
                    # The confirmation was consumed (or revoked) after the
                    # route's read-only check: roll the admission back
                    # too, so no admission happens on a dead confirmation.
                    conn.rollback()
                    return "confirmation_consumed", None
            _write_agent_status_event(conn, tenant_id, agent_id, from_status, "Active")
            updated = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ? AND tenant_id = ?",
                (agent_id, tenant_id),
            ).fetchone()
            conn.commit()
            return "ok", dict(updated)
    return "race", None


def subscription_summary_for_agent(tenant_id, agent_id):
    """(derived status, expires_at|None) for GET /agents (#c98gun part 2).
    Same judging as subscription_status_for_agent; expiry is the judged
    row's expires_at so clients can show the date and 7-day reminder."""
    from app.messaging import now_iso as _now_iso

    now_dt = _sub_parse_ts(_now_iso())
    with connect() as conn:
        row = _effective_or_latest_row(conn, tenant_id, agent_id, now_dt)
    if row is None:
        return "missing", None
    status = row["status"]
    if status == "valid":
        expires = _sub_parse_ts(row["expires_at"])
        derived = "valid" if expires is not None and expires >= now_dt else "expired"
        return derived, row["expires_at"]
    if status in ("pending_verification", "expired", "revoked"):
        return status, row["expires_at"]
    return "missing", None  # superseded / released: no binding in force


def subscription_status_for_agent(tenant_id, agent_id):
    """Derived status for GET /agents (brief §4.5, ruling 2); never
    written. Judges the effective row when the member has one, else its
    latest row."""
    return subscription_summary_for_agent(tenant_id, agent_id)[0]
