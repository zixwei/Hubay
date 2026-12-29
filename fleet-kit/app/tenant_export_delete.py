"""Tenant full export + tenant deletion (data-responsibility threshold 4).

GET /tenants/me/export and DELETE /tenants/me (routes in app.main,
tenant-admin credential only; the tenant comes from the auth principal,
never from a request parameter).

Export: every tenant-scoped table (a ``tenant_id`` column, plus the
parent-scoped registry below and audit_log rows whose actor is the
tenant), shared-file bytes base64-inlined, and a manifest with per-table
row counts and a sha256 over the canonical JSON of the payload.
Credential material never leaves: secret values/ciphertext/nonces and
every token/hash/password-shaped column are redacted (see _redact);
secrets export as metadata only.

Delete: explicit confirmation (body must echo the tenant id and the
word DELETE), then one transaction purges the same table set, the
tenant's shared-file bytes are unlinked, browser sessions are revoked
and the tenant key hashes are tombstoned so the env-configured key
cannot revive the tenant. Retained by design, and disclosed in the
receipt: the append-only audit_log (hash chain; a tenant.delete
tombstone entry is appended), revoked-key tombstones and session
epochs (revocation records), and backup snapshots until rotation
(7 snapshots kept on the host).
"""
import base64
import hashlib
import json
import os
import re
import shutil
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from app import config
from app import storage as db

EXPORT_FORMAT = "hubay-tenant-export/1"
BACKUP_RETENTION_SNAPSHOTS = 7

# Tables with no tenant_id column, scoped through a tenant-owned parent.
# (table, where-clause with one ? for the tenant id)
PARENT_SCOPED = {
    "agent_reconnect_events":
        "agent_id IN (SELECT agent_id FROM agents WHERE tenant_id=?)",
    "group_chat_members":
        "chat_id IN (SELECT chat_id FROM group_chats WHERE tenant_id=?)",
    "group_chat_tasks":
        "chat_id IN (SELECT chat_id FROM group_chats WHERE tenant_id=?)",
    "group_shared_context_ops":
        "chat_id IN (SELECT chat_id FROM group_chats WHERE tenant_id=?)",
    "group_collab_steps":
        "run_id IN (SELECT run_id FROM group_collab_runs WHERE tenant_id=?)",
    "workflow_steps":
        "run_id IN (SELECT run_id FROM workflow_runs WHERE tenant_id=?)",
    "audit_log": "actor=?",
    "hub_jobs": "json_extract(payload, '$.tenant_id')=?",
    # Lazy table (app.main _group_marks_table): chat_id parent only.
    "group_message_marks":
        "chat_id IN (SELECT chat_id FROM group_chats WHERE tenant_id=?)",
    # Lazy table (hub_upgrade_integration): idem_key is a sha256 of
    # tenant-scoped source, result_id is the created agent/task id.
    # Claimed rows (result_id NULL) carry no tenant link: retained,
    # hash-only, disclosed in the deletion receipt.
    "idempotency_keys":
        "result_id IN (SELECT agent_id FROM agents WHERE tenant_id=? "
        "UNION SELECT task_id FROM tasks WHERE tenant_id=?)",
}

# Global tables with no tenant data: never exported, never purged.
GLOBAL_TABLES = frozenset({
    "oauth_clients",
    "entitlement_sync_state",
    "oauth_secret_switch",
})

# Revocation records kept after deletion so credentials cannot revive:
# revoked tenant-key tombstones and session epochs. Disclosed in the
# deletion receipt; excluded from the purge (but exported, redacted).
RETAINED_TABLES = frozenset({
    "revoked_tenant_keys",
    "tenant_session_epochs",
    # Hash-only legacy-login tombstones (no tenant column): retained
    # so a deleted tenant's legacy identity cannot re-link; disclosed
    # in the deletion receipt, never exported (no tenant scope).
    "identity_legacy_tombstones",
})

# Column names whose values are credential material or credential
# hashes. Matched case-insensitively; see _is_sensitive.
_SENSITIVE_SUBSTRINGS = (
    "ciphertext", "nonce", "password", "credential", "csrf",
    "private_key", "verifier_enc", "envelope", "api_key", "apikey",
    "auth_blob", "webhook_url",
)
_SENSITIVE_EXACT = frozenset({
    "token", "secret", "webhook_secret", "key_hash", "code_hash",
    "id_hash", "session_hash", "state_hash", "refresh_hash",
    "cookie_hash", "claim_token", "device_token_hash",
})
# *_hash columns that are content/integrity hashes, safe to export.
_HASH_KEEP = frozenset({
    "sha256", "response_sha256", "entry_hash", "prev_hash",
    "package_sha256", "item_sha256",
})
# Names that merely mention a secret/token but hold references/metadata.
_SENSITIVE_EXEMPT = frozenset({
    "secret_name", "token_type", "token_version", "token_endpoint_auth_method",
})


def _is_sensitive(table, column):
    col = column.lower()
    if col in _SENSITIVE_EXEMPT:
        return False
    if table == "secret_vault_meta" and col == "value":
        return True
    # Webhook-style URL: the credential lives in the path itself.
    if table == "push_configs" and col == "url":
        return True
    if col in _SENSITIVE_EXACT:
        return True
    if any(s in col for s in _SENSITIVE_SUBSTRINGS):
        return True
    if "token" in col or "secret" in col:
        return True
    if col.endswith("_hash") and col not in _HASH_KEEP:
        return True
    return False


def _tables(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    out = {}
    for (name,) in rows:
        cols = [r[1] for r in conn.execute(
            f'PRAGMA table_info("{name}")').fetchall()]
        out[name] = cols
    return out


def _scope_where(table, cols):
    """WHERE clause + param count for this tenant's rows, or None."""
    if table in PARENT_SCOPED:
        # Parent table may not exist on a fresh DB (lazy schemas).
        return PARENT_SCOPED[table]
    if "tenant_id" in cols:
        return "tenant_id=?"
    return None


def _parent_exists(conn, table, tables):
    clause = PARENT_SCOPED.get(table, "")
    for parent in ("agents", "group_chats", "group_collab_runs",
                   "workflow_runs"):
        if f"FROM {parent} " in clause or f"FROM {parent})" in clause:
            return parent in tables
    return True


_URL_COLUMNS = frozenset({"url", "endpoint", "source_url"})


_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://")
_SCHEME_COLON_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_IPV6_RE = re.compile(r"^[0-9A-Fa-f:.]+(%25[A-Za-z0-9._-]+)?$")


def _clean_path(path):
    # Drop ;-params per segment: query-like data can hide there too.
    return "/".join(seg.split(";", 1)[0] for seg in path.split("/"))


def _sanitize_url(value):
    """Strip userinfo/query/fragment from a URL-shaped value, any shape.

    Total function, never raises: scheme, protocol-relative,
    schemeless host[:port], userinfo@host and relative values all
    strip credential-bearing parts (userinfo, signed query tokens,
    fragments, ;-params); scheme/host/port/path survive so a legit
    credential-free endpoint still exports usefully, IPv6 brackets
    included. Anything unparseable (bad/out-of-range/empty/unicode
    port, invalid IPv6, empty host, whitespace/control/backslash,
    non-hierarchical scheme like mailto:/data:) redacts to None
    instead of exporting raw or crashing the export.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    if value == "":
        return ""
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in value) \
            or "\\" in value:
        return None
    # Relative reference: path only, query/fragment/;-params stripped.
    if value.startswith(("/", "./", "../")) \
            and not value.startswith("//"):
        return _clean_path(urlsplit(value).path)
    if value[0] in "?#":
        return ""
    scheme_match = _SCHEME_RE.match(value)
    if scheme_match:
        prefix = scheme_match.group(1).lower() + "://"
        to_parse = value
    elif value.startswith("//"):
        if value.startswith("///"):
            return None  # empty host
        prefix = "//"
        to_parse = value
    elif _SCHEME_COLON_RE.match(value) \
            and not re.match(r"^[^/@:?#]+:[0-9]+(?:[/?#]|$)", value) \
            and ("@" not in value.split("/", 1)[0]
                 or value.split(":", 1)[0].lower() in {
                     "mailto", "data", "javascript", "http", "https",
                     "ftp", "file", "ws", "wss", "tel", "sms"}):
        # mailto:/data:/https:foo, or host:badport -- either way the
        # colon is not a valid host:port, redact rather than guess.
        # (user:pass@host falls through: @ in the authority.)
        return None
    else:
        prefix = ""
        to_parse = "//" + value
    try:
        parts = urlsplit(to_parse)
        host = parts.hostname
        port = parts.port  # raises on bad/out-of-range port
    except ValueError:
        return None
    if not host:
        return None
    # Raw port text must be plain ASCII digits: rejects empty colon,
    # +8443, 8443x and unicode digits that int() might accept.
    authority = parts.netloc.rsplit("@", 1)[-1]
    if authority.startswith("["):
        rest = authority.partition("]")[2]
        raw_port = rest[1:] if rest.startswith(":") else None
        if rest and not rest.startswith(":"):
            return None
    elif ":" in authority:
        raw_port = authority.rsplit(":", 1)[1]
    else:
        raw_port = None
    if raw_port is not None and not re.fullmatch(r"[0-9]+", raw_port):
        return None
    if ":" in host:  # IPv6 (zone id kept), brackets preserved
        if not _IPV6_RE.match(host):
            return None
        netloc = f"[{host}]"
    else:
        if not _HOST_RE.match(host):
            return None
        netloc = host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return prefix + netloc + _clean_path(parts.path)


def _is_url_column(column):
    col = column.lower()
    return col in _URL_COLUMNS or col.endswith("_url")


def _json_value(value):
    if isinstance(value, bytes):
        return {"$blob_base64": base64.b64encode(value).decode("ascii"),
                "sha256": hashlib.sha256(value).hexdigest(),
                "size": len(value)}
    return value


def _export_rows(conn, table, cols, where, tenant_id):
    cur = conn.execute(
        f'SELECT * FROM "{table}" WHERE {where}',
        (tenant_id,) * where.count("?"))
    names = [d[0] for d in cur.description]
    rows = []
    for raw in cur.fetchall():
        row = {}
        for name, value in zip(names, raw):
            if _is_sensitive(table, name):
                row[name] = None
                row.setdefault("_redacted", []).append(name)
            elif _is_url_column(name):
                row[name] = _sanitize_url(value)
            else:
                row[name] = _json_value(value)
        rows.append(row)
    return rows


def _shared_file_bytes(conn, tenant_id):
    """Base64 bytes for the tenant's shared files (disk, by file id)."""
    from app import shared_files as sf

    files = []
    if "shared_files" not in _tables(conn):
        return files
    rows = conn.execute(
        "SELECT file_id, name, content_type, size, sha256, storage_name "
        "FROM shared_files WHERE tenant_id=? ORDER BY file_id",
        (tenant_id,)).fetchall()
    root = sf.files_root()
    for file_id, name, ctype, size, sha, storage_name in rows:
        entry = {"file_id": file_id, "name": name,
                 "content_type": ctype, "size": size, "sha256": sha,
                 "content_base64": None, "bytes_missing": True}
        # storage_name is server-generated (the file id); containment
        # check mirrors shared_files._disk_path.
        tenant_dir = (root / tenant_id).resolve()
        target = (tenant_dir / storage_name).resolve()
        if target.parent == tenant_dir and target.is_file():
            data = target.read_bytes()
            entry["content_base64"] = base64.b64encode(data).decode("ascii")
            entry["bytes_missing"] = False
            entry["sha256_actual"] = hashlib.sha256(data).hexdigest()
        files.append(entry)
    return files


def export_tenant(tenant_id):
    """Full export payload + manifest for one tenant (read-only)."""
    with db.connect() as conn:
        tables = _tables(conn)
        data = {}
        counts = {}
        excluded = []
        excluded_retained = []
        excluded_unclassified = []
        for table in sorted(tables):
            if table in GLOBAL_TABLES:
                excluded.append(table)
                continue
            where = _scope_where(table, tables[table])
            if where is None or not _parent_exists(conn, table, tables):
                # Never mislabel: retained hash tombstones and any
                # unclassified table are named as what they are.
                if table in RETAINED_TABLES:
                    excluded_retained.append(table)
                else:
                    excluded_unclassified.append(table)
                continue
            rows = _export_rows(conn, table, tables[table], where, tenant_id)
            data[table] = rows
            counts[table] = len(rows)
        files = _shared_file_bytes(conn, tenant_id)
    payload = {
        "format": EXPORT_FORMAT,
        "tenant_id": tenant_id,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tables": data,
        "shared_files": files,
    }
    canonical = json.dumps(
        {k: payload[k] for k in ("format", "tenant_id", "tables",
                                 "shared_files")},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    payload["manifest"] = {
        "table_row_counts": counts,
        "total_rows": sum(counts.values()),
        "shared_file_count": len(files),
        "shared_file_bytes": sum(f["size"] or 0 for f in files),
        "secrets": "metadata only; values/ciphertext redacted",
        "excluded_global_tables": sorted(excluded),
        "excluded_retained_tables": sorted(excluded_retained),
        "excluded_unclassified_tables": sorted(excluded_unclassified),
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "sha256_scope": "canonical JSON of format+tenant_id+tables+shared_files",
    }
    return payload


def _revoke_credentials(conn, tenant_id):
    """Revoke sessions + tombstone tenant key hashes (same transaction).

    Tenant keys live in env config, not the DB, so purging rows alone
    would let the same key recreate the tenant. Tombstoning every
    configured hash for this tenant (plus the single-key hash when this
    is the default tenant) closes that path; browser_sessions checks
    the tombstone on every key presentation, fail-closed.
    """
    from app import browser_sessions as bs
    from app import identity

    bs.ensure_schema(conn)
    now = time.time()
    cur = conn.execute(
        "UPDATE browser_sessions SET revoked_at=?, "
        "revoke_reason='tenant_deleted' "
        "WHERE tenant_id=? AND revoked_at IS NULL", (now, tenant_id))
    sessions_revoked = cur.rowcount
    conn.execute(
        "INSERT OR IGNORE INTO tenant_session_epochs (tenant_id) VALUES (?)",
        (tenant_id,))
    conn.execute(
        "UPDATE tenant_session_epochs SET session_epoch=session_epoch+1, "
        "role_epoch=role_epoch+1 WHERE tenant_id=?", (tenant_id,))
    from app.identity import keyhash

    hashes = [keyhash.normalize(h)
              for h, t in identity._tenant_key_map().items()
              if t == tenant_id and keyhash.is_hashed(h)]
    if (tenant_id == config.DEFAULT_TENANT and config.API_KEY
            and keyhash.is_hashed(config.API_KEY)):
        hashes.append(keyhash.normalize(config.API_KEY))
    for h in hashes:
        conn.execute(
            "INSERT OR IGNORE INTO revoked_tenant_keys "
            "(key_hash, tenant_id, revoked_at) VALUES (?,?,?)",
            (h, tenant_id, now))
    return {"sessions_revoked": sessions_revoked,
            "tenant_key_hashes_tombstoned": len(hashes)}


def delete_tenant(tenant_id):
    """Purge one tenant. Caller has verified explicit confirmation.

    One DB transaction for the purge + credential revocation; file
    bytes are unlinked after commit (a crash between commit and unlink
    leaves orphan bytes with no metadata, never live data). The
    tenant.delete audit tombstone is appended by the caller after this
    returns, so it survives the purge.
    """
    from app import shared_files as sf

    with db.connect() as conn:
        tables = _tables(conn)
        # Collect file bytes locations before the metadata rows go.
        file_entries = []
        if "shared_files" in tables:
            file_entries = conn.execute(
                "SELECT storage_name, size FROM shared_files "
                "WHERE tenant_id=?", (tenant_id,)).fetchall()
        revoked = _revoke_credentials(conn, tenant_id)
        # Refresh table list: ensure_schema may have created tables.
        tables = _tables(conn)
        purged = {}
        # Parent-scoped children first, then tenant_id tables, so no
        # subquery loses its parent mid-purge.
        ordered = [t for t in sorted(tables) if t in PARENT_SCOPED
                   and t != "audit_log"]
        ordered += [t for t in sorted(tables)
                    if t not in PARENT_SCOPED]
        for table in ordered:
            if table in GLOBAL_TABLES or table in RETAINED_TABLES:
                continue
            if table == "audit_log":
                continue  # append-only hash chain; tombstone appended
            where = _scope_where(table, tables[table])
            if where is None or not _parent_exists(conn, table, tables):
                continue
            cur = conn.execute(
                f'DELETE FROM "{table}" WHERE {where}',
                (tenant_id,) * where.count("?"))
            if cur.rowcount:
                purged[table] = cur.rowcount
    # Bytes after commit.
    files_removed = 0
    bytes_removed = 0
    root = sf.files_root()
    tenant_dir = (root / tenant_id).resolve()
    if tenant_dir.parent == root.resolve() and tenant_dir.is_dir():
        for storage_name, size in file_entries:
            target = (tenant_dir / storage_name).resolve()
            if target.parent == tenant_dir and target.is_file():
                target.unlink()
                files_removed += 1
                bytes_removed += size or 0
        # Remove the tenant directory itself (any orphan temp uploads
        # included); it is tenant-scoped by construction.
        shutil.rmtree(tenant_dir, ignore_errors=True)
    return {
        "tenant_id": tenant_id,
        "deleted_at": datetime.now(timezone.utc).isoformat(),
        "purged_rows": purged,
        "total_rows_purged": sum(purged.values()),
        "shared_files_removed": files_removed,
        "shared_file_bytes_removed": bytes_removed,
        "sessions_revoked": revoked["sessions_revoked"],
        "tenant_key_hashes_tombstoned":
            revoked["tenant_key_hashes_tombstoned"],
        "retained": {
            "audit_log": "append-only hash chain retained; "
                         "tenant.delete tombstone appended",
            "revocation_records": sorted(RETAINED_TABLES),
            "idempotency_keys": "tenant-linked rows purged; unlinked "
                                "claimed rows (result_id NULL, "
                                "sha256 idem_key only) retained",
            "backups": f"deleted data remains in backup snapshots "
                       f"until rotation ({BACKUP_RETENTION_SNAPSHOTS} "
                       f"snapshots retained on the host)",
        },
    }
