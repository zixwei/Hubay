"""Connector rows storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/insert_hub_event
stay in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _insert_hub_event
    return _insert_hub_event(*args, **kwargs)


def _insert_tenant_level_hub_event(conn, *, tenant_id, task_id, event_type, payload):
    """Outbox row for a tenant-level (non-task) change, on the caller's
    open transaction (same pattern as approval.requested in
    insert_approval: sender/recipient "console", task_id is the
    resource's own id since hub_events.task_id is NOT NULL). Clients
    filtering by `tasks=` never match these ids (the filter only accepts
    real task ids of the tenant), so task-scoped streams are unaffected;
    the unfiltered tenant stream receives them."""
    from app.messaging import build_envelope

    envelope = build_envelope(
        tenant_id=tenant_id,
        sender_agent_id="console",
        recipient_agent_id="console",
        task_id=task_id,
        event_type=event_type,
        payload=payload,
    )
    return insert_hub_event(
        conn, tenant_id=tenant_id, task_id=task_id,
        event_type=event_type, envelope=envelope,
    )


def insert_connector(connector_id, tenant_id, vendor, api_type, protocol_version, sdk_version, connector_version, auth_method, endpoint, test_evidence, known_limits, status, created_at):
    with connect() as conn:
        conn.execute(
            "INSERT INTO connectors (connector_id, tenant_id, vendor, api_type, protocol_version, sdk_version, connector_version, auth_method, endpoint, test_evidence, known_limits, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (connector_id, tenant_id, vendor, api_type, protocol_version, sdk_version, connector_version, auth_method, endpoint, test_evidence, known_limits, status, created_at, created_at),
        )
        # PR #51 P2-1: connector.registered in the same transaction.
        _insert_tenant_level_hub_event(
            conn, tenant_id=tenant_id, task_id=connector_id,
            event_type="connector.registered",
            payload={"connector_id": connector_id, "status": status},
        )
        conn.commit()


def get_connector(connector_id, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            row = conn.execute("SELECT * FROM connectors WHERE connector_id = ?", (connector_id,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM connectors WHERE connector_id = ? AND tenant_id = ?", (connector_id, tenant_id)).fetchone()
    return dict(row) if row else None


def list_connectors(tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            rows = conn.execute("SELECT * FROM connectors ORDER BY created_at").fetchall()
        else:
            rows = conn.execute("SELECT * FROM connectors WHERE tenant_id = ? ORDER BY created_at", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def set_connector_status(connector_id, status, tenant_id=None):
    with connect() as conn:
        # PR #66 复审: 读-改-写必须原子化。两个并发更新都先读到 A 时,
        # 后写 A 的一方按旧值判断为 no-op 而不发事件, 事件流最后一条
        # 却称到了 B, 与库里实际的 A 不一致 (隔离复现 45/200)。
        # BEGIN IMMEDIATE 让读改写串行化: 后到的写者在前者提交后才
        # 读到最新值再决定, 事件链始终连续、末条 to 等于库里状态。
        conn.execute("BEGIN IMMEDIATE")
        if tenant_id is None:
            before = conn.execute("SELECT tenant_id, status FROM connectors WHERE connector_id = ?", (connector_id,)).fetchone()
            cur = conn.execute("UPDATE connectors SET status = ? WHERE connector_id = ?", (status, connector_id))
        else:
            before = conn.execute("SELECT tenant_id, status FROM connectors WHERE connector_id = ? AND tenant_id = ?", (connector_id, tenant_id)).fetchone()
            cur = conn.execute("UPDATE connectors SET status = ? WHERE connector_id = ? AND tenant_id = ?", (status, connector_id, tenant_id))
        # PR #51 P2-1: connector.status.changed in the same transaction,
        # scoped to the connector's own tenant; a no-op (from == to) or a
        # miss writes nothing.
        if cur.rowcount > 0 and before is not None and before["status"] != status:
            _insert_tenant_level_hub_event(
                conn, tenant_id=before["tenant_id"], task_id=connector_id,
                event_type="connector.status.changed",
                payload={"connector_id": connector_id, "from": before["status"], "to": status},
            )
        conn.commit()
        return cur.rowcount > 0


# Audit S3 connector operations. Column names below are a fixed
# whitelist, never caller input, so interpolating them is safe.
CONNECTOR_EDITABLE_COLUMNS = (
    "vendor", "api_type", "protocol_version", "sdk_version",
    "connector_version", "auth_method", "endpoint", "test_evidence",
    "known_limits",
)


def search_connectors(tenant_id, q="", status="", vendor="", api_type="",
                      limit=50, offset=0):
    """Filtered/paged connector list for one tenant -> (rows, total)."""
    clauses = ["tenant_id = ?"]
    params = [tenant_id]
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%") \
            .replace("_", "\\_") + "%"
        clauses.append(
            "(connector_id LIKE ? ESCAPE '\\' OR vendor LIKE ? ESCAPE '\\'"
            " OR api_type LIKE ? ESCAPE '\\' OR endpoint LIKE ? ESCAPE '\\'"
            " OR auth_method LIKE ? ESCAPE '\\')")
        params.extend([like] * 5)
    for column, value in (("status", status), ("vendor", vendor),
                          ("api_type", api_type)):
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    where = " AND ".join(clauses)
    with connect() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS n FROM connectors WHERE {where}",
            params).fetchone()["n"]
        rows = conn.execute(
            f"SELECT * FROM connectors WHERE {where}"
            " ORDER BY created_at, connector_id LIMIT ? OFFSET ?",
            (*params, limit, offset)).fetchall()
    return [dict(r) for r in rows], total


def update_connector(connector_id, tenant_id, fields, updated_at):
    """Whitelisted partial update + hub event, one txn.
    Returns the updated row, or None when not in this tenant."""
    clean = {k: v for k, v in (fields or {}).items()
             if k in CONNECTOR_EDITABLE_COLUMNS}
    if not clean:
        return get_connector(connector_id, tenant_id=tenant_id)
    assignments = ", ".join(f"{k} = ?" for k in clean)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            f"UPDATE connectors SET {assignments}, updated_at = ?"
            " WHERE connector_id = ? AND tenant_id = ?",
            (*clean.values(), updated_at, connector_id, tenant_id))
        if cur.rowcount == 0:
            conn.commit()
            return None
        _insert_tenant_level_hub_event(
            conn, tenant_id=tenant_id, task_id=connector_id,
            event_type="connector.updated",
            payload={"connector_id": connector_id,
                     "fields": sorted(clean)})
        row = conn.execute(
            "SELECT * FROM connectors WHERE connector_id = ?"
            " AND tenant_id = ?", (connector_id, tenant_id)).fetchone()
        conn.commit()
    return dict(row) if row else None


def delete_connector(connector_id, tenant_id):
    """Delete one tenant-owned connector (the connector.deleted hub
    event keeps it auditable). Returns the deleted row or None."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM connectors WHERE connector_id = ?"
            " AND tenant_id = ?", (connector_id, tenant_id)).fetchone()
        if row is None:
            conn.commit()
            return None
        conn.execute(
            "DELETE FROM connectors WHERE connector_id = ?"
            " AND tenant_id = ?", (connector_id, tenant_id))
        _insert_tenant_level_hub_event(
            conn, tenant_id=tenant_id, task_id=connector_id,
            event_type="connector.deleted",
            payload={"connector_id": connector_id})
        conn.commit()
    return dict(row)


def record_connector_check(connector_id, tenant_id, check_status, error,
                           checked_at):
    """Persist a health-probe outcome (last_checked_at/status/error)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE connectors SET last_checked_at = ?,"
            " last_check_status = ?, last_check_error = ?"
            " WHERE connector_id = ? AND tenant_id = ?",
            (checked_at, check_status, error or "",
             connector_id, tenant_id))
        if cur.rowcount == 0:
            conn.commit()
            return None
        _insert_tenant_level_hub_event(
            conn, tenant_id=tenant_id, task_id=connector_id,
            event_type="connector.tested",
            payload={"connector_id": connector_id, "ok": check_status == "ok"})
        row = conn.execute(
            "SELECT * FROM connectors WHERE connector_id = ?"
            " AND tenant_id = ?", (connector_id, tenant_id)).fetchone()
        conn.commit()
    return dict(row) if row else None
