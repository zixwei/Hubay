"""Shared file library rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/_now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect. The duplicate rename_shared_file
definition is preserved verbatim (the second definition wins, as
before); the interleaved global-search segment stays in __init__.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


def _now_iso():
    from app.storage import _now_iso as _pkg_now_iso
    return _pkg_now_iso()


# --- Shared file library (metadata; bytes on disk, see app/shared_files.py) ---


class SharedFileQuotaError(ValueError):
    """Tenant file quota refused the insert; ``kind`` is "count" or "bytes"."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def shared_files_usage(tenant_id, agent_id=None):
    """{"file_count", "total_bytes"} (0/0 when empty).

    Tenant key (agent_id None): the whole tenant. Agent key: only the
    files that agent may see -- plain tenant files plus materials of
    projects it currently belongs to, the same membership boundary as
    the list/search paths, so usage deltas cannot leak the existence,
    count or size of hidden project materials (incl. ex-member and
    orphaned materials, whose project_members rows are gone)."""
    sql = ("SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS total "
           "FROM shared_files WHERE tenant_id = ?")
    params = [tenant_id]
    if agent_id is not None:
        sql += (" AND (project_id IS NULL OR project_id = '' "
                "OR project_id IN (SELECT project_id FROM project_members "
                "WHERE tenant_id = ? AND agent_id = ?))")
        params += [tenant_id, agent_id]
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return {"file_count": int(row["n"]), "total_bytes": int(row["total"])}


def insert_shared_file(file_id, tenant_id, name, content_type, size, sha256,
                       storage_name, uploaded_by_kind, uploaded_by_agent_id,
                       max_count, max_total_bytes, project_id=None,
                       source_url=''):
    """Insert one shared-file row, enforcing the tenant count/byte quotas
    in the same write transaction (BEGIN IMMEDIATE) so two concurrent
    uploads cannot both pass the check and overshoot the quota.
    Raises SharedFileQuotaError; returns the stored row."""
    now = _now_iso()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS total "
            "FROM shared_files WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchone()
        if int(row["n"]) + 1 > max_count:
            conn.rollback()
            raise SharedFileQuotaError("count")
        if int(row["total"]) + size > max_total_bytes:
            conn.rollback()
            raise SharedFileQuotaError("bytes")
        conn.execute(
            "INSERT INTO shared_files "
            "(file_id, tenant_id, name, content_type, size, sha256, "
            " storage_name, uploaded_by_kind, uploaded_by_agent_id, "
            " project_id, source_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (file_id, tenant_id, name, content_type, size, sha256,
             storage_name, uploaded_by_kind, uploaded_by_agent_id,
             project_id, source_url or '', now),
        )
        conn.commit()
    return get_shared_file(file_id, tenant_id)


def get_shared_file(file_id, tenant_id):
    """One file's metadata, scoped to the tenant: another tenant's file
    is indistinguishable from a missing one (None -> 404 at the API)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM shared_files WHERE file_id = ? AND tenant_id = ?",
            (file_id, tenant_id),
        ).fetchone()
    return dict(row) if row is not None else None


def list_shared_files(tenant_id, project_id=None):
    with connect() as conn:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM shared_files WHERE tenant_id = ? "
                "AND project_id = ? "
                "ORDER BY created_at DESC, file_id DESC",
                (tenant_id, project_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM shared_files WHERE tenant_id = ? "
                "ORDER BY created_at DESC, file_id DESC",
                (tenant_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def search_shared_files(tenant_id, pattern, limit=20, agent_id=None):
    """Shared files whose display name matches `pattern` (a LIKE pattern
    with ESCAPE '\\'), newest first. Tenant key (agent_id None) searches
    the whole tenant; an agent key sees plain tenant files plus materials
    of projects it currently belongs to -- the same membership boundary
    as GET /files, so search never leaks a project material's existence
    or metadata to a non-member (incl. ex-member / orphaned material,
    whose project_members rows are gone). Filtering happens in the query,
    before LIMIT, so counts and has_more cannot leak either."""
    sql = ("SELECT * FROM shared_files WHERE tenant_id = ? "
           "AND name LIKE ? ESCAPE '\\' ")
    params = [tenant_id, pattern]
    if agent_id is not None:
        sql += ("AND (project_id IS NULL OR project_id = '' "
                "OR project_id IN (SELECT project_id FROM project_members "
                "WHERE tenant_id = ? AND agent_id = ?)) ")
        params += [tenant_id, agent_id]
    sql += "ORDER BY created_at DESC, file_id DESC LIMIT ?"
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def rename_shared_file(file_id, tenant_id, name):
    """Rename display name only (tenant-scoped); returns row or None."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM shared_files WHERE file_id = ? AND tenant_id = ?",
            (file_id, tenant_id),
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.execute(
            "UPDATE shared_files SET name = ? "
            "WHERE file_id = ? AND tenant_id = ?",
            (name, file_id, tenant_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM shared_files WHERE file_id = ? AND tenant_id = ?",
            (file_id, tenant_id),
        ).fetchone()
    return dict(row) if row is not None else None


def delete_shared_file(file_id, tenant_id):
    """Delete the metadata row (tenant-scoped); returns the deleted row
    so the caller can unlink the bytes, or None when nothing matched."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM shared_files WHERE file_id = ? AND tenant_id = ?",
            (file_id, tenant_id),
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        conn.execute(
            "DELETE FROM shared_files WHERE file_id = ? AND tenant_id = ?",
            (file_id, tenant_id),
        )
        conn.commit()
    return dict(row)
def rename_shared_file(file_id, tenant_id, name):
    """Rename one file's display name (tenant-scoped metadata only;
    bytes/storage_name untouched). Returns the updated row, or None
    when nothing matched in this tenant."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE shared_files SET name = ? "
            "WHERE file_id = ? AND tenant_id = ?",
            (name, file_id, tenant_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_shared_file(file_id, tenant_id)
