"""One-click tenant key rotation.

The desktop (already authenticated with the current tenant key) asks the
Hub to rotate: the Hub generates a fresh key, stores only its hash, and
returns the plaintext exactly once in the response to that authenticated
request. From that moment every earlier tenant key for the tenant -- env
configured or previously rotated -- is revoked: env hashes are tombstoned
(revoked_tenant_keys) and the DB row holds only the newest hash.
"""
import secrets
import time

from app.identity import keyhash

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rotated_tenant_keys (
    tenant_id TEXT PRIMARY KEY,
    key_hash TEXT NOT NULL,
    rotated_at REAL NOT NULL
);
"""


def _conn():
    from app import storage as db

    return db.connect()


def ensure_schema(conn=None):
    own = conn is None
    conn = conn or _conn()
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        if own:
            conn.close()


def find_rotated_tenant(presented_hashes):
    """Tenant id whose rotated key matches a presented hash, else None."""
    conn = _conn()
    try:
        ensure_schema(conn)
        for h in presented_hashes:
            row = conn.execute(
                "SELECT tenant_id FROM rotated_tenant_keys WHERE key_hash=?",
                (keyhash.normalize(h),),
            ).fetchone()
            if row:
                return row[0]
        return None
    finally:
        conn.close()


def has_rotated_key(tenant_id):
    conn = _conn()
    try:
        ensure_schema(conn)
        return conn.execute(
            "SELECT 1 FROM rotated_tenant_keys WHERE tenant_id=?",
            (tenant_id,),
        ).fetchone() is not None
    finally:
        conn.close()


def rotate(tenant_id, env_hashes_for_tenant, pepper=""):
    """Generate + store a new tenant key; tombstone the tenant's env keys.

    Returns the new plaintext key (shown once to the caller, never stored).
    """
    from app import browser_sessions as bs

    new_key = secrets.token_urlsafe(32)
    new_hash = keyhash.hash_key(new_key, pepper)
    conn = _conn()
    try:
        ensure_schema(conn)
        bs.ensure_schema(conn)
        now = time.time()
        for h in env_hashes_for_tenant:
            conn.execute(
                "INSERT OR IGNORE INTO revoked_tenant_keys "
                "(key_hash, tenant_id, revoked_at) VALUES (?, ?, ?)",
                (keyhash.normalize(h), tenant_id, now),
            )
        conn.execute(
            "INSERT INTO rotated_tenant_keys (tenant_id, key_hash, rotated_at) "
            "VALUES (?, ?, ?) ON CONFLICT(tenant_id) DO UPDATE SET "
            "key_hash=excluded.key_hash, rotated_at=excluded.rotated_at",
            (tenant_id, keyhash.normalize(new_hash), now),
        )
        conn.commit()
    finally:
        conn.close()
    return new_key
