"""Secret vault storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged (including the
SECRET_EXPIRY_KEEP sentinel identity). connect stays in the package
__init__ and is resolved lazily so monkeypatching storage.connect
still takes effect.
"""
from datetime import datetime, timezone


def connect():
    from app.storage import connect as _connect
    return _connect()


# --- Secret vault (docs/secret-vault.md) ---
# Rows hold AES-256-GCM nonce + ciphertext + key fingerprint only; this
# layer never sees plaintext (app/secret_vault.py encrypts/decrypts).
# Metadata reads exclude the ciphertext columns unless asked, so a
# management response cannot carry them by accident.

_SECRET_META_COLS = (
    "tenant_id, name, key_id, created_at, updated_at, validity_days,"
    " expires_at, reminded_7d, reminded_3d, reminded_1d,"
    " note, tags, enabled,"
    " last_accessed_at, last_accessed_by")

# Sentinel for upsert_secret: the caller did not mention expiry, so
# an existing row keeps its timer and reminder flags untouched.
SECRET_EXPIRY_KEEP = object()


def upsert_secret(tenant_id, name, nonce, ciphertext, key_id, now_iso,
                  agent_ids=None, expiry=SECRET_EXPIRY_KEEP):
    """Insert or replace one secret's ciphertext. Returns True when the
    row is new (created_at set), False on replace (created_at kept).

    agent_ids=None keeps existing grants on replace; a list replaces
    them in the same transaction, so a new value is never readable
    under a grant set the owner meant to revoke with it. A brand-new
    row with agent_ids=None starts with no grants: any stale grant
    rows for the name are cleared, never inherited.

    expiry=SECRET_EXPIRY_KEEP leaves the timer and reminder flags
    untouched on replace (a new row starts with no expiry). Otherwise
    expiry is (validity_days, expires_at) -- either may be None for
    "never expires" -- and setting it restarts the timer: all three
    reminder flags reset in the same transaction."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT * FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name)).fetchone()
        if exists:
            if expiry is SECRET_EXPIRY_KEEP:
                conn.execute(
                    "UPDATE secrets SET nonce=?, ciphertext=?, key_id=?,"
                    " updated_at=? WHERE tenant_id=? AND name=?",
                    (nonce, ciphertext, key_id, now_iso, tenant_id, name))
            else:
                validity_days, expires_at = expiry
                conn.execute(
                    "UPDATE secrets SET nonce=?, ciphertext=?, key_id=?,"
                    " updated_at=?, validity_days=?, expires_at=?,"
                    " reminded_7d=0, reminded_3d=0, reminded_1d=0"
                    " WHERE tenant_id=? AND name=?",
                    (nonce, ciphertext, key_id, now_iso,
                     validity_days, expires_at, tenant_id, name))
        else:
            validity_days, expires_at = (
                (None, None) if expiry is SECRET_EXPIRY_KEEP else expiry)
            conn.execute(
                "INSERT INTO secrets (tenant_id, name, nonce, ciphertext,"
                " key_id, created_at, updated_at, validity_days, expires_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (tenant_id, name, nonce, ciphertext, key_id, now_iso,
                 now_iso, validity_days, expires_at))
        if agent_ids is not None or not exists:
            # Continuing members keep their grant stamp + temporary
            # expiry; only newly added members start fresh/permanent.
            _old_grants = {
                r["agent_id"]: (r["granted_at"], r["expires_at"])
                for r in conn.execute(
                    "SELECT agent_id, granted_at, expires_at"
                    " FROM secret_grants WHERE tenant_id=? AND name=?",
                    (tenant_id, name)).fetchall()
            } if exists else {}
            conn.execute(
                "DELETE FROM secret_grants WHERE tenant_id=? AND name=?",
                (tenant_id, name))
            conn.executemany(
                "INSERT INTO secret_grants (tenant_id, name, agent_id,"
                " granted_at, expires_at) VALUES (?,?,?,?,?)",
                [(tenant_id, name, a,
                  _old_grants.get(a, (now_iso, None))[0],
                  _old_grants.get(a, (now_iso, None))[1])
                 for a in (agent_ids or [])])
        conn.commit()
        return exists is None


def get_secret(tenant_id, name, with_ciphertext=True):
    cols = "*" if with_ciphertext else _SECRET_META_COLS
    with connect() as conn:
        row = conn.execute(
            f"SELECT {cols} FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name)).fetchone()
    return dict(row) if row else None


def list_secrets(tenant_id, with_ciphertext=False):
    cols = "*" if with_ciphertext else _SECRET_META_COLS
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {cols} FROM secrets WHERE tenant_id=?"
            " ORDER BY name",
            (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def list_secret_key_ids():
    """(tenant_id, name, key_id) for every secret row, all tenants.
    Key-migration scan only: no nonce/ciphertext leaves storage."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT tenant_id, name, key_id FROM secrets"
            " ORDER BY tenant_id, name").fetchall()
    return [dict(r) for r in rows]


def delete_secret(tenant_id, name):
    """Hard-delete the secret and its grants in one transaction."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "DELETE FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name))
        conn.execute(
            "DELETE FROM secret_grants WHERE tenant_id=? AND name=?",
            (tenant_id, name))
        conn.commit()
        return cur.rowcount > 0


def rename_secret(tenant_id, old_name, new_name, nonce, ciphertext,
                  key_id, now_iso):
    """Atomically move one secret row + its grants to a new name,
    swapping in ciphertext re-encrypted under the new name (AAD
    binds tenant+name, so the caller re-encrypts). Expiry timer,
    reminder flags and created_at are preserved. Returns "ok",
    "not_found" (old absent) or "exists" (new name taken); on any
    refusal nothing changes."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute(
            "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, old_name)).fetchone()
        if old is None:
            conn.rollback()
            return "not_found"
        taken = conn.execute(
            "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, new_name)).fetchone()
        if taken is not None:
            conn.rollback()
            return "exists"
        conn.execute(
            "UPDATE secrets SET name=?, nonce=?, ciphertext=?,"
            " key_id=?, updated_at=? WHERE tenant_id=? AND name=?",
            (new_name, nonce, ciphertext, key_id, now_iso,
             tenant_id, old_name))
        conn.execute(
            "UPDATE secret_grants SET name=?"
            " WHERE tenant_id=? AND name=?",
            (new_name, tenant_id, old_name))
        conn.commit()
        return "ok"


def get_secret_vault_meta(tenant_id, key):
    """One secret_vault_meta value for a tenant, or None. Fast
    pre-check only (e.g. backfill done?): the authoritative check
    is re-done inside transact_secrets, because this read can race
    the transaction that writes the marker."""
    with connect() as conn:
        row = conn.execute(
            "SELECT value FROM secret_vault_meta"
            " WHERE tenant_id=? AND key=?",
            (tenant_id, key)).fetchone()
    return row["value"] if row else None


def get_secrets_snapshot(tenant_id, names):
    """Rows (with ciphertext) for names in ONE statement, so the
    caller judges a single moment: in WAL a statement reads one
    snapshot, never a torn mix across a concurrent commit. Missing
    names are simply absent from the result."""
    if not names:
        return []
    placeholders = ",".join("?" for _ in names)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM secrets WHERE tenant_id=?"
            f" AND name IN ({placeholders})",
            (tenant_id, *names)).fetchall()
    return [dict(r) for r in rows]


def transact_secrets(tenant_id, names, build):
    """Atomic multi-row secret read-modify-write (#342).

    One BEGIN IMMEDIATE transaction: read the named rows (names=None
    reads every row of the tenant, for the one-time backfill scan)
    plus the tenant's secret_vault_meta, hand them to
    build(rows, meta), then apply the returned plan and commit.
    BEGIN IMMEDIATE takes the SQLite writer lock up front, so no
    other writer -- in this process or any process sharing the
    database file -- can interleave between the read and the
    writes; readers in WAL see the state before or after the whole
    plan, never inside it. This is the serialization/CAS mechanism
    for the connector tombstone pair: monotonicity is decided on
    rows that cannot change under the decision.

    build(rows, meta) returns a plan dict (all keys optional):
      writes: [{name, nonce, ciphertext, key_id, updated_at,
                agent_ids, expiry}] -- upsert semantics identical
                to upsert_secret: agent_ids=None keeps grants on
                replace (a new row starts grantless, stale grants
                cleared), a list replaces them; expiry is
                SECRET_EXPIRY_KEEP or (validity_days, expires_at).
      deletes: [name, ...] -- row + grants, applied before writes.
      meta_writes: {key: value} -- secret_vault_meta upserts.
      result: returned to the caller after commit.
    Ciphertext only, as everywhere in this layer: build runs in
    app/secret_vault.py and encrypts there. build must not call
    back into storage (a nested borrow shares this connection and
    its transaction), and must not block: the writer lock is held
    for its whole run (busy_timeout bounds other writers' wait).
    Any exception from build or from applying the plan rolls the
    whole plan back and propagates. Must not be called inside
    another storage transaction on the same connection.
    """
    with connect() as conn:
        conn.isolation_level = None  # manual transaction control
        try:
            conn.execute("BEGIN IMMEDIATE")
            if names is None:
                rows = conn.execute(
                    "SELECT * FROM secrets WHERE tenant_id=?"
                    " ORDER BY name", (tenant_id,)).fetchall()
            elif names:
                placeholders = ",".join("?" for _ in names)
                rows = conn.execute(
                    f"SELECT * FROM secrets WHERE tenant_id=?"
                    f" AND name IN ({placeholders})",
                    (tenant_id, *names)).fetchall()
            else:
                rows = []
            meta = {
                r["key"]: r["value"] for r in conn.execute(
                    "SELECT key, value FROM secret_vault_meta"
                    " WHERE tenant_id=?", (tenant_id,)).fetchall()
            }
            plan = build([dict(r) for r in rows], meta) or {}
            for name in plan.get("deletes", []):
                conn.execute(
                    "DELETE FROM secrets WHERE tenant_id=? AND name=?",
                    (tenant_id, name))
                conn.execute(
                    "DELETE FROM secret_grants"
                    " WHERE tenant_id=? AND name=?",
                    (tenant_id, name))
            for write in plan.get("writes", []):
                name = write["name"]
                now_iso = write["updated_at"]
                expiry = write.get("expiry", SECRET_EXPIRY_KEEP)
                exists = conn.execute(
                    "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
                    (tenant_id, name)).fetchone()
                if exists:
                    if expiry is SECRET_EXPIRY_KEEP:
                        conn.execute(
                            "UPDATE secrets SET nonce=?, ciphertext=?,"
                            " key_id=?, updated_at=?"
                            " WHERE tenant_id=? AND name=?",
                            (write["nonce"], write["ciphertext"],
                             write["key_id"], now_iso, tenant_id, name))
                    else:
                        validity_days, expires_at = expiry
                        conn.execute(
                            "UPDATE secrets SET nonce=?, ciphertext=?,"
                            " key_id=?, updated_at=?, validity_days=?,"
                            " expires_at=?, reminded_7d=0, reminded_3d=0,"
                            " reminded_1d=0"
                            " WHERE tenant_id=? AND name=?",
                            (write["nonce"], write["ciphertext"],
                             write["key_id"], now_iso, validity_days,
                             expires_at, tenant_id, name))
                else:
                    validity_days, expires_at = (
                        (None, None) if expiry is SECRET_EXPIRY_KEEP
                        else expiry)
                    conn.execute(
                        "INSERT INTO secrets (tenant_id, name, nonce,"
                        " ciphertext, key_id, created_at, updated_at,"
                        " validity_days, expires_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?)",
                        (tenant_id, name, write["nonce"],
                         write["ciphertext"], write["key_id"], now_iso,
                         now_iso, validity_days, expires_at))
                agent_ids = write.get("agent_ids")
                if agent_ids is not None or not exists:
                    conn.execute(
                        "DELETE FROM secret_grants"
                        " WHERE tenant_id=? AND name=?",
                        (tenant_id, name))
                    conn.executemany(
                        "INSERT INTO secret_grants (tenant_id, name,"
                        " agent_id, granted_at) VALUES (?,?,?,?)",
                        [(tenant_id, name, a, now_iso)
                         for a in (agent_ids or [])])
            for key, value in plan.get("meta_writes", {}).items():
                conn.execute(
                    "INSERT INTO secret_vault_meta"
                    " (tenant_id, key, value, updated_at)"
                    " VALUES (?,?,?,?)"
                    " ON CONFLICT (tenant_id, key) DO UPDATE SET"
                    " value=excluded.value,"
                    " updated_at=excluded.updated_at",
                    (tenant_id, key, value,
                     datetime.now(timezone.utc).isoformat()))
            conn.execute("COMMIT")
            return plan.get("result")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def set_secret_grants(tenant_id, name, agent_ids, now_iso):
    """Replace the grant set for one secret (one transaction). Returns
    False when the secret does not exist: grants are never written for
    a missing secret, so a later secret created under the same name
    cannot inherit them."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name)).fetchone()
        if not exists:
            conn.rollback()
            return False
        # Continuing members keep stamp + temporary expiry (the
        # grants dialog must not silently make a temp grant
        # permanent); removed members lose theirs with the row.
        old = {
            r["agent_id"]: (r["granted_at"], r["expires_at"])
            for r in conn.execute(
                "SELECT agent_id, granted_at, expires_at"
                " FROM secret_grants WHERE tenant_id=? AND name=?",
                (tenant_id, name)).fetchall()
        }
        conn.execute(
            "DELETE FROM secret_grants WHERE tenant_id=? AND name=?",
            (tenant_id, name))
        conn.executemany(
            "INSERT INTO secret_grants (tenant_id, name, agent_id,"
            " granted_at, expires_at) VALUES (?,?,?,?,?)",
            [(tenant_id, name, a,
              old.get(a, (now_iso, None))[0],
              old.get(a, (now_iso, None))[1]) for a in agent_ids])
        conn.commit()
        return True


def list_secret_grants(tenant_id, name):
    with connect() as conn:
        rows = conn.execute(
            "SELECT agent_id FROM secret_grants"
            " WHERE tenant_id=? AND name=? ORDER BY agent_id",
            (tenant_id, name)).fetchall()
    return [r["agent_id"] for r in rows]


def list_all_secret_grants(tenant_id):
    """{secret name: [agent_id, ...]} for the whole tenant."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT name, agent_id FROM secret_grants"
            " WHERE tenant_id=? ORDER BY name, agent_id",
            (tenant_id,)).fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["name"], []).append(r["agent_id"])
    return out


def list_granted_secrets(tenant_id, agent_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.tenant_id, s.name, s.key_id, s.created_at,"
            " s.updated_at, s.validity_days, s.expires_at,"
            " s.reminded_7d, s.reminded_3d, s.reminded_1d,"
            " s.enabled,"
            " g.expires_at AS grant_expires_at,"
            " g.granted_at AS grant_granted_at"
            " FROM secrets s"
            " JOIN secret_grants g"
            "   ON g.tenant_id=s.tenant_id AND g.name=s.name"
            " WHERE s.tenant_id=? AND g.agent_id=?"
            " ORDER BY s.name",
            (tenant_id, agent_id)).fetchall()
    return [dict(r) for r in rows]


def get_granted_secret(tenant_id, name, agent_id):
    """The secret row (with ciphertext) iff this agent is granted it,
    in one query: no check-then-read window for a revoke to slip
    through. None covers ungranted and nonexistent alike. The
    grant's own expiry rides along as grant_expires_at."""
    with connect() as conn:
        row = conn.execute(
            "SELECT s.*, g.expires_at AS grant_expires_at,"
            " g.granted_at AS grant_granted_at FROM secrets s"
            " JOIN secret_grants g"
            "   ON g.tenant_id=s.tenant_id AND g.name=s.name"
            " WHERE s.tenant_id=? AND s.name=? AND g.agent_id=?",
            (tenant_id, name, agent_id)).fetchone()
    return dict(row) if row else None


def update_secret_ciphertext(tenant_id, name, nonce, ciphertext, key_id,
                             now_iso, expected_ciphertext=None):
    """Rotation: swap in ciphertext under the current master key.
    With expected_ciphertext the swap is a compare-and-set: a value
    written after rotation read the row is never overwritten by the
    re-encryption of the old one. Returns True when the row changed."""
    with connect() as conn:
        if expected_ciphertext is None:
            cur = conn.execute(
                "UPDATE secrets SET nonce=?, ciphertext=?, key_id=?,"
                " updated_at=? WHERE tenant_id=? AND name=?",
                (nonce, ciphertext, key_id, now_iso, tenant_id, name))
        else:
            cur = conn.execute(
                "UPDATE secrets SET nonce=?, ciphertext=?, key_id=?,"
                " updated_at=? WHERE tenant_id=? AND name=?"
                " AND ciphertext=?",
                (nonce, ciphertext, key_id, now_iso, tenant_id, name,
                 expected_ciphertext))
        conn.commit()
        return cur.rowcount > 0


# The three pre-expiry reminders, widest first. Column names come from
# this fixed tuple only, never from caller input.
SECRET_REMINDER_COLUMNS = (
    (7, "reminded_7d"),
    (3, "reminded_3d"),
    (1, "reminded_1d"),
)


def update_secret_expiry(tenant_id, name, validity_days, expires_at,
                         now_iso):
    """Set or clear one secret's expiry timer without touching its
    value or grants; reminder flags reset with the new timer.
    Returns False when the secret does not exist."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE secrets SET validity_days=?, expires_at=?,"
            " reminded_7d=0, reminded_3d=0, reminded_1d=0,"
            " updated_at=? WHERE tenant_id=? AND name=?",
            (validity_days, expires_at, now_iso, tenant_id, name))
        conn.commit()
        return cur.rowcount > 0


def claim_secret_expiry_reminders(tenant_id, due):
    """Atomically claim due pre-expiry reminders for one tenant.

    due is [(name, threshold_days, expires_at), ...] computed by the
    caller from the stored expires_at. Each flag flips 0 -> 1 only
    when the row still carries the same expires_at the caller saw, so
    a timer reset racing the claim cannot lose or duplicate a
    reminder: a reminder is returned (delivered) at most once per
    expiry, and a reset timer re-arms all three. Returns the claimed
    [(name, threshold_days, expires_at), ...] subset."""
    columns = dict(SECRET_REMINDER_COLUMNS)
    claimed = []
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for name, threshold_days, expires_at in due:
            column = columns.get(threshold_days)
            if column is None:
                continue
            cur = conn.execute(
                f"UPDATE secrets SET {column}=1"
                " WHERE tenant_id=? AND name=? AND expires_at=?"
                f" AND {column}=0",
                (tenant_id, name, expires_at))
            if cur.rowcount > 0:
                claimed.append((name, threshold_days, expires_at))
        conn.commit()
    return claimed


# --- Audit S3 secret lifecycle: metadata / enabled / temp grants /
# last access. Ciphertext only, as above.

def update_secret_metadata(tenant_id, name, note, tags_json, now_iso):
    """note/tags_json None = leave that field. False when absent."""
    sets, params = [], []
    if note is not None:
        sets.append("note=?")
        params.append(note)
    if tags_json is not None:
        sets.append("tags=?")
        params.append(tags_json)
    if not sets:
        return False
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE secrets SET {', '.join(sets)}, updated_at=?"
            " WHERE tenant_id=? AND name=?",
            (*params, now_iso, tenant_id, name))
        conn.commit()
        return cur.rowcount > 0


def set_secret_enabled(tenant_id, name, enabled, now_iso):
    with connect() as conn:
        cur = conn.execute(
            "UPDATE secrets SET enabled=?, updated_at=?"
            " WHERE tenant_id=? AND name=?",
            (1 if enabled else 0, now_iso, tenant_id, name))
        conn.commit()
        return cur.rowcount > 0


def list_secret_grants_detailed(tenant_id, name):
    with connect() as conn:
        rows = conn.execute(
            "SELECT agent_id, granted_at, expires_at"
            " FROM secret_grants WHERE tenant_id=? AND name=?"
            " ORDER BY agent_id",
            (tenant_id, name)).fetchall()
    return [dict(r) for r in rows]


def list_all_secret_grants_detailed(tenant_id):
    """{secret name: [{agent_id, granted_at, expires_at}]}."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT name, agent_id, granted_at, expires_at"
            " FROM secret_grants WHERE tenant_id=?"
            " ORDER BY name, agent_id",
            (tenant_id,)).fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        out.setdefault(d.pop("name"), []).append(d)
    return out


def set_secret_grant_expiry(tenant_id, name, agent_id, expires_at,
                            now_iso):
    """Add one member's grant, or retime an existing one
    (expires_at None = permanent). granted_at is set on first
    grant and kept on retime. False when secret absent."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name)).fetchone()
        if not exists:
            conn.rollback()
            return False
        conn.execute(
            "INSERT INTO secret_grants"
            " (tenant_id, name, agent_id, granted_at, expires_at)"
            " VALUES (?,?,?,?,?)"
            " ON CONFLICT (tenant_id, name, agent_id)"
            " DO UPDATE SET expires_at=excluded.expires_at",
            (tenant_id, name, agent_id, now_iso, expires_at))
        conn.commit()
        return True


def remove_secret_grant(tenant_id, name, agent_id):
    """Revoke one member. False when no such grant."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM secrets WHERE tenant_id=? AND name=?",
            (tenant_id, name)).fetchone()
        if not exists:
            conn.rollback()
            return False
        cur = conn.execute(
            "DELETE FROM secret_grants"
            " WHERE tenant_id=? AND name=? AND agent_id=?",
            (tenant_id, name, agent_id))
        conn.commit()
        return cur.rowcount > 0


def touch_secret_access(tenant_id, name, agent_id, now_iso):
    """Record the last successful agent take (name + who + when)."""
    with connect() as conn:
        conn.execute(
            "UPDATE secrets SET last_accessed_at=?,"
            " last_accessed_by=? WHERE tenant_id=? AND name=?",
            (now_iso, agent_id, tenant_id, name))
        conn.commit()


