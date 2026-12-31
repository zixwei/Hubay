"""SSRF allowlist persistence (#kmbhva, cloud-slim slice 3).

Slice1 (PR #378) landed the guard semantics in app.ssrf_guard with
in-memory entries only and deferred the persistence table + admin
endpoint to this card. This module owns that table; it creates it
lazily (CREATE TABLE IF NOT EXISTS) so no storage/__init__ schema
edit is needed, and every add goes through
ssrf_guard.add_allowlist_entry so role/expiry/metadata/audit rules
stay single-sourced. Audit runs before the row write: if the audit
callback raises, nothing is persisted.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app import ssrf_guard

TABLE = "ssrf_allowlist"

_DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    tenant_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    scheme TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, purpose, scheme, host, port)
)
"""


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL)


def _row_to_entry(row) -> ssrf_guard.AllowlistEntry:
    expires = datetime.fromisoformat(row[5])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return ssrf_guard.AllowlistEntry(
        tenant_id=row[0], purpose=row[1], scheme=row[2], host=row[3],
        port=int(row[4]), expires_at=expires,
        created_by=row[6] or "")


def list_entries(conn, tenant_id=None):
    ensure_table(conn)
    if tenant_id:
        rows = conn.execute(
            f"SELECT tenant_id,purpose,scheme,host,port,expires_at,"
            f"created_by FROM {TABLE} WHERE tenant_id=? "
            f"ORDER BY purpose,scheme,host,port", (tenant_id,)).fetchall()
    else:
        rows = conn.execute(
            f"SELECT tenant_id,purpose,scheme,host,port,expires_at,"
            f"created_by FROM {TABLE} "
            f"ORDER BY tenant_id,purpose,scheme,host,port").fetchall()
    return [_row_to_entry(r) for r in rows]


def load_allowlist(conn, tenant_id, purpose):
    """Entries for one tenant+purpose, ready for ssrf_guard calls."""
    return [e for e in list_entries(conn, tenant_id)
            if e.purpose == purpose]


def add_entry(conn, *, tenant_id, purpose, scheme, host, port,
              expires_at, actor_role, actor="", audit_cb=None,
              now=None):
    """Validate via the guard (audit-before-effect), then persist."""
    ensure_table(conn)
    entries = list_entries(conn, tenant_id)
    entry = ssrf_guard.add_allowlist_entry(
        entries, tenant_id=tenant_id, purpose=purpose, scheme=scheme,
        host=host, port=port, expires_at=expires_at,
        actor_role=actor_role, actor=actor, audit_cb=audit_cb, now=now)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    conn.execute(
        f"INSERT OR REPLACE INTO {TABLE} "
        f"(tenant_id,purpose,scheme,host,port,expires_at,created_by,"
        f"created_at) VALUES (?,?,?,?,?,?,?,?)",
        (entry.tenant_id, entry.purpose, entry.scheme, entry.host,
         entry.port, entry.expires_at.isoformat(), entry.created_by,
         stamp))
    conn.commit()
    return entry


def delete_entry(conn, *, tenant_id, purpose, scheme, host, port,
                 actor="", audit_cb=None):
    """Remove one binding; audited before the delete takes effect."""
    ensure_table(conn)
    norm = ssrf_guard.normalize_host(host)
    if audit_cb is not None:
        audit_cb({"action": "ssrf.allowlist.deleted",
                  "tenant_id": tenant_id, "purpose": purpose,
                  "scheme": (scheme or "").lower(), "host": norm,
                  "port": port, "actor": actor})
    cur = conn.execute(
        f"DELETE FROM {TABLE} WHERE tenant_id=? AND purpose=? "
        f"AND scheme=? AND host=? AND port=?",
        (tenant_id, purpose, (scheme or "").lower(), norm, port))
    conn.commit()
    return cur.rowcount > 0


def entry_view(entry) -> dict:
    return {"tenant_id": entry.tenant_id, "purpose": entry.purpose,
            "scheme": entry.scheme, "host": entry.host,
            "port": entry.port,
            "expires_at": entry.expires_at.isoformat(),
            "created_by": entry.created_by}
