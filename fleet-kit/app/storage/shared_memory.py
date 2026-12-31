"""Shared memory library storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect stays in the
package __init__ and is resolved lazily so monkeypatching
storage.connect still takes effect.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


# --- Shared memory library (app/memory_store.py) ---------------------------
#
# Plain row access only; layer visibility, signing, confirmation and
# expiry rules live in app.memory_store. Every query is tenant-scoped:
# another tenant's memory id is indistinguishable from a missing one.

_MEMORY_COLUMNS = (
    "memory_id, tenant_id, layer, owner_agent_id, category, title, "
    "content, source, author_kind, author_agent_id, important, status, "
    "task_id, verified_at, valid_until, confirmed_by, confirmed_at, "
    "version, created_at, updated_at"
)


def insert_memory(row):
    with connect() as conn:
        conn.execute(
            f"INSERT INTO memories ({_MEMORY_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tuple(row[k] for k in (
                "memory_id", "tenant_id", "layer", "owner_agent_id",
                "category", "title", "content", "source", "author_kind",
                "author_agent_id", "important", "status", "task_id",
                "verified_at", "valid_until", "confirmed_by",
                "confirmed_at", "version", "created_at", "updated_at")),
        )
        conn.commit()
    return get_memory(row["memory_id"], row["tenant_id"])


def get_memory(memory_id, tenant_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM memories WHERE memory_id = ? AND tenant_id = ?",
            (memory_id, tenant_id),
        ).fetchone()
    return dict(row) if row is not None else None


def memory_owner_tenant(memory_id):
    """Owning tenant of a memory id, or None. Internal import-gate
    lookup only (#a132nv): the result is compared against the caller
    and never returned to a client, so it cannot leak existence
    beyond the unified import 404."""
    with connect() as conn:
        row = conn.execute(
            "SELECT tenant_id FROM memories WHERE memory_id = ?",
            (memory_id,),
        ).fetchone()
    return row[0] if row is not None else None


def list_memories(tenant_id):
    """All rows of the tenant, newest update first. The service layer
    filters by layer visibility for the caller."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM memories WHERE tenant_id = ? "
            "ORDER BY updated_at DESC, memory_id DESC",
            (tenant_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def update_memory_row(memory_id, tenant_id, fields):
    """Apply `fields` (column -> value) and return the fresh row, or
    None when the id is not in this tenant."""
    if not fields:
        return get_memory(memory_id, tenant_id)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE memories SET {assignments} "
            "WHERE memory_id = ? AND tenant_id = ?",
            (*fields.values(), memory_id, tenant_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_memory(memory_id, tenant_id)


def delete_memory(memory_id, tenant_id):
    """Delete the row and its revisions; returns the deleted row or None."""
    row = get_memory(memory_id, tenant_id)
    if row is None:
        return None
    with connect() as conn:
        conn.execute(
            "DELETE FROM memory_revisions "
            "WHERE memory_id = ? AND tenant_id = ?",
            (memory_id, tenant_id),
        )
        conn.execute(
            "DELETE FROM memories WHERE memory_id = ? AND tenant_id = ?",
            (memory_id, tenant_id),
        )
        conn.commit()
    return row


def insert_memory_revision(row):
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO memory_revisions "
            "(memory_id, tenant_id, version, layer, status, category, "
            " title, content, source, editor_kind, editor_agent_id, "
            " valid_until, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["memory_id"], row["tenant_id"], row["version"],
             row["layer"], row.get("status") or "pending",
             row["category"], row["title"], row["content"],
             row["source"], row["editor_kind"], row["editor_agent_id"],
             row["valid_until"], row["created_at"]),
        )
        conn.commit()


def list_memory_revisions(memory_id, tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM memory_revisions "
            "WHERE memory_id = ? AND tenant_id = ? ORDER BY version DESC",
            (memory_id, tenant_id),
        ).fetchall()
    return [dict(r) for r in rows]


def get_memory_revision(memory_id, tenant_id, version):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM memory_revisions WHERE memory_id = ? "
            "AND tenant_id = ? AND version = ?",
            (memory_id, tenant_id, version),
        ).fetchone()
    return dict(row) if row is not None else None


def insert_memory_op(row):
    """Append one write-journal row; returns it with its seq."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO memory_write_ops "
            "(op_id, tenant_id, memory_id, kind, actor_kind, "
            " actor_agent_id, decision, group_id, undoes_op_id, "
            " undone_by_op_id, before_json, after_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["op_id"], row["tenant_id"], row["memory_id"],
             row["kind"], row["actor_kind"], row.get("actor_agent_id"),
             row.get("decision") or "effective", row.get("group_id"),
             row.get("undoes_op_id"), row.get("undone_by_op_id"),
             row.get("before_json"), row.get("after_json"),
             row["created_at"]),
        )
        conn.commit()
        seq = cur.lastrowid
    return {**row, "seq": seq}


def list_memory_ops(memory_id, tenant_id):
    """Journal for one entry, oldest first, tenant-scoped. Survives
    deletion of the entry itself (that is the point)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM memory_write_ops "
            "WHERE memory_id = ? AND tenant_id = ? ORDER BY seq ASC",
            (memory_id, tenant_id),
        ).fetchall()
    return [dict(r) for r in rows]


def update_memory_op(op_id, tenant_id, fields):
    """Decision markers only (decision / undone_by_op_id); journal
    content itself is never rewritten."""
    allowed = {k: v for k, v in fields.items()
               if k in ("decision", "undone_by_op_id")}
    if not allowed:
        return
    assignments = ", ".join(f"{k} = ?" for k in allowed)
    with connect() as conn:
        conn.execute(
            f"UPDATE memory_write_ops SET {assignments} "
            "WHERE op_id = ? AND tenant_id = ?",
            (*allowed.values(), op_id, tenant_id),
        )
        conn.commit()


