"""Google sign-in identity binding storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect and the
subscription helpers (_valid_subscription_row, _sub_parse_ts,
_effective_or_latest_row, _admission_refusal) stay outside this module
and are resolved lazily through the package so monkeypatching
storage.<name> still takes effect and merge order with the
subscriptions split does not matter.
"""
import sqlite3
import uuid


def connect():
    from app.storage import connect as _connect
    return _connect()


def _sub_parse_ts(value):
    from app.storage import _sub_parse_ts as _fn
    return _fn(value)


def _valid_subscription_row(conn, tenant_id, agent_id):
    from app.storage import _valid_subscription_row as _fn
    return _fn(conn, tenant_id, agent_id)


def _effective_or_latest_row(conn, tenant_id, agent_id, now_dt):
    from app.storage import _effective_or_latest_row as _fn
    return _fn(conn, tenant_id, agent_id, now_dt)


def _admission_refusal(conn, tenant_id, agent_id, sub, now_dt):
    from app.storage import _admission_refusal as _fn
    return _fn(conn, tenant_id, agent_id, sub, now_dt)


# --- Google sign-in identity binding (docs/google-login.md) ---
#
# The signed-in owner of the desktop app is identified by (vendor,
# account_ref_hash): the vendor name and the SHA-256 the app computed of the
# vendor's stable account id (Google `sub`). Neither the raw id, the email
# nor any token reaches the Hub. A binding ties that identity to one
# member's EFFECTIVE subscription row (ruling 2: status 'valid', not
# expired), reusing the #c98gun rules instead of adding new ones:
#
# - at most one bound identity per subscription row
#   (idx_idb_bound_subscription). A valid row's account_ref_hash is already
#   unique Hub-wide (idx_sub_active_binding: one paid subscription backs at
#   most one Active member), so a paid subscription in force is claimed by
#   at most one login identity in the whole Hub, across tenants;
# - one identity may own several members (one owner, several paid
#   subscriptions);
# - a binding is in force only while its row is still the member's
#   effective subscription. After renewal (superseded), expiry, revoke or
#   release it reads "stale"; the next bind for that member releases it.
#
# Nothing on the admission path reads this table: approve, the periodic
# review and the subscription routes are unchanged, and a member with no
# binding (owner never signed in, or "skip, use locally") is admitted and
# kept Active exactly as before. Same transaction discipline as the
# subscription block above: BEGIN IMMEDIATE, every read on the block's conn.

IDENTITY_VENDORS = ("google",)


def _effective_valid_row(conn, tenant_id, agent_id, now_dt):
    """The member's row with status 'valid' that has not expired, else
    None (ruling 2's effective subscription, without the latest-row
    fallback: a binding needs a subscription in force)."""
    valid = _valid_subscription_row(conn, tenant_id, agent_id)
    if valid is None:
        return None
    expires = _sub_parse_ts(valid["expires_at"])
    if expires is None or expires < now_dt:
        return None
    return valid


def _binding_status(conn, binding, tenant_id, agent_id, now_dt):
    """'bound' while the binding's subscription row is the member's
    effective one, else 'stale'; 'none' without a binding."""
    if binding is None:
        return "none"
    effective = _effective_valid_row(conn, tenant_id, agent_id, now_dt)
    if effective is not None and effective["subscription_id"] == binding["subscription_id"]:
        return "bound"
    return "stale"


def _latest_bound_binding(conn, tenant_id, agent_id):
    row = conn.execute(
        "SELECT * FROM identity_bindings WHERE tenant_id = ? AND agent_id = ? "
        "AND status = 'bound' ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (tenant_id, agent_id),
    ).fetchone()
    return dict(row) if row else None


def bind_login_identity(tenant_id, agent_id, vendor, account_ref_hash):
    """Bind (vendor, account_ref_hash) to the member's effective
    subscription row. Returns (outcome, binding_or_None, released_stale),
    outcome in {"ok", "already_bound", "not_found", "subscription_missing",
    "subscription_expired", "subscription_bound", "identity_conflict"}.

    The subscription verdict is _admission_refusal's, unchanged (so the
    same rows count as "in force" for binding as for admission). A row
    already bound to another identity is a conflict, never overwritten:
    the owner releases it first. The member's stale bindings (rows no
    longer effective) are released in the same transaction."""
    from app.messaging import now_iso as _now_iso

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        agent = conn.execute(
            "SELECT 1 FROM agents WHERE agent_id = ? AND tenant_id = ?",
            (agent_id, tenant_id),
        ).fetchone()
        if agent is None:
            return "not_found", None, 0
        now = _now_iso()
        now_dt = _sub_parse_ts(now)
        sub = _effective_or_latest_row(conn, tenant_id, agent_id, now_dt)
        refusal = _admission_refusal(conn, tenant_id, agent_id, sub, now_dt)
        if refusal is not None:
            return refusal, None, 0
        current = conn.execute(
            "SELECT * FROM identity_bindings WHERE subscription_id = ? AND status = 'bound'",
            (sub["subscription_id"],),
        ).fetchone()
        if current is not None:
            current = dict(current)
            if current["vendor"] == vendor and current["account_ref_hash"] == account_ref_hash:
                return "already_bound", current, 0
            # Another identity holds this subscription: do not reveal it.
            return "identity_conflict", None, 0
        released = conn.execute(
            "UPDATE identity_bindings SET status = 'released', released_at = ? "
            "WHERE tenant_id = ? AND agent_id = ? AND status = 'bound' "
            "AND subscription_id != ?",
            (now, tenant_id, agent_id, sub["subscription_id"]),
        ).rowcount
        binding_id = uuid.uuid4().hex
        try:
            conn.execute(
                "INSERT INTO identity_bindings (binding_id, tenant_id, agent_id, "
                "subscription_id, vendor, account_ref_hash, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'bound', ?)",
                (binding_id, tenant_id, agent_id, sub["subscription_id"],
                 vendor, account_ref_hash, now),
            )
        except sqlite3.IntegrityError:
            # Unreachable under BEGIN IMMEDIATE (checked above); kept so a
            # future adapter without the write lock still fails closed.
            conn.rollback()
            return "identity_conflict", None, 0
        row = conn.execute(
            "SELECT * FROM identity_bindings WHERE binding_id = ?", (binding_id,)
        ).fetchone()
        conn.commit()
        return "ok", dict(row), released


def get_login_identity_binding(tenant_id, agent_id):
    """(latest bound binding or None, derived status 'bound'/'stale'/'none')."""
    from app.messaging import now_iso as _now_iso

    now_dt = _sub_parse_ts(_now_iso())
    with connect() as conn:
        binding = _latest_bound_binding(conn, tenant_id, agent_id)
        return binding, _binding_status(conn, binding, tenant_id, agent_id, now_dt)


def list_login_identity_bindings(tenant_id, vendor, account_ref_hash):
    """This identity's bindings in force in this tenant (stale ones left
    out), oldest first."""
    from app.messaging import now_iso as _now_iso

    now_dt = _sub_parse_ts(_now_iso())
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM identity_bindings WHERE tenant_id = ? AND vendor = ? "
            "AND account_ref_hash = ? AND status = 'bound' ORDER BY created_at, rowid",
            (tenant_id, vendor, account_ref_hash),
        ).fetchall()]
        return [
            r for r in rows
            if _binding_status(conn, r, tenant_id, r["agent_id"], now_dt) == "bound"
        ]


def release_login_identity(tenant_id, agent_id):
    """Release every bound row of the member (stale ones too). Returns the
    number released; 0 when nothing was bound."""
    from app.messaging import now_iso as _now_iso

    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        released = conn.execute(
            "UPDATE identity_bindings SET status = 'released', released_at = ? "
            "WHERE tenant_id = ? AND agent_id = ? AND status = 'bound'",
            (_now_iso(), tenant_id, agent_id),
        ).rowcount
        conn.commit()
        return released
