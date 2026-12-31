"""Fleet board / heartbeat history / fleet action approval rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect. HEARTBEAT_HISTORY_KEEP_PER_ROLE is
likewise read through the package at call time (tests monkeypatch
storage.HEARTBEAT_HISTORY_KEEP_PER_ROLE).
"""
import sqlite3


def connect():
    from app.storage import connect as _connect
    return _connect()


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


def _heartbeat_history_keep():
    from app.storage import HEARTBEAT_HISTORY_KEEP_PER_ROLE
    return HEARTBEAT_HISTORY_KEEP_PER_ROLE


# --- P0 fleet board (octopus.fleet wiring) ---

def get_fleet_board(tenant_id):
    """The tenant's board row ({tenant_id, version, state_json, updated_at})
    or None when the tenant has never written one."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM fleet_boards WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        return dict(row) if row else None


def list_fleet_board_tenants():
    with connect() as conn:
        rows = conn.execute("SELECT tenant_id FROM fleet_boards ORDER BY tenant_id").fetchall()
        return [r["tenant_id"] for r in rows]


def save_fleet_board(tenant_id, expected_version, state_json, after=None):
    """Compare-and-set write of a tenant's board. expected_version is the
    version that was read (0 = no row yet). Returns False when another
    writer got there first (nothing written); the caller re-reads and
    re-applies. `after(conn)` runs inside the same transaction, before the
    one commit, only when the board write itself succeeded: the hub_events
    outbox rows and the action-card approval land atomically with it."""
    now = now_iso()
    with connect() as conn:
        if expected_version == 0:
            try:
                conn.execute(
                    "INSERT INTO fleet_boards (tenant_id, version, state_json, updated_at) "
                    "VALUES (?, 1, ?, ?)",
                    (tenant_id, state_json, now),
                )
            except sqlite3.IntegrityError:
                return False
        else:
            cur = conn.execute(
                "UPDATE fleet_boards SET version = version + 1, state_json = ?, updated_at = ? "
                "WHERE tenant_id = ? AND version = ?",
                (state_json, now, tenant_id, expected_version),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return False
        if after is not None:
            after(conn)
        conn.commit()
        return True


HEARTBEAT_HISTORY_KEEP_PER_ROLE = 1000


def insert_heartbeat_history_in_txn(conn, *, tenant_id, role, status,
                                    attempt_id, task_id, lease_expires,
                                    progress, at):
    """In-transaction (no commit): one append-only heartbeat history row.
    Called from app/fleet.mutate's after() so the row commits atomically
    with the board write that produced the beat. Retention: keep the
    latest HEARTBEAT_HISTORY_KEEP_PER_ROLE rows per (tenant, role);
    older rows are pruned in the same transaction. Generated draft: AMD
    Token Lab DeepSeek-V4.1-Flash; reviewed by wuse."""
    conn.execute(
        "INSERT INTO fleet_heartbeat_history "
        "(tenant_id, role, status, attempt_id, task_id, lease_expires, "
        "progress, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (tenant_id, role, status, attempt_id, task_id, lease_expires,
         progress or "", at),
    )
    conn.execute(
        "DELETE FROM fleet_heartbeat_history WHERE tenant_id = ? "
        "AND role = ? AND seq NOT IN (SELECT seq FROM "
        "fleet_heartbeat_history WHERE tenant_id = ? AND role = ? "
        "ORDER BY seq DESC LIMIT ?)",
        (tenant_id, role, tenant_id, role,
         _heartbeat_history_keep()),
    )


def list_heartbeat_history(tenant_id, *, task_id=None, role=None,
                           limit=200):
    """Heartbeat history rows for one tenant, oldest first. Keeps the
    LATEST `limit` rows (a long task's recent beats matter most) and
    returns them in ascending seq order. limit=None returns all."""
    clauses = ["tenant_id = ?"]
    params = [tenant_id]
    if task_id is not None:
        clauses.append("task_id = ?")
        params.append(task_id)
    if role is not None:
        clauses.append("role = ?")
        params.append(role)
    where = " AND ".join(clauses)
    sql = (f"SELECT * FROM fleet_heartbeat_history WHERE {where} "
           "ORDER BY seq DESC")
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    with connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in reversed(rows)]


def insert_fleet_action_approval(conn, approval_id, tenant_id, card_id, created_at):
    """In-transaction (no commit): link an approval to its action card."""
    conn.execute(
        "INSERT INTO fleet_action_approvals (approval_id, tenant_id, card_id, created_at) "
        "VALUES (?, ?, ?, ?)",
        (approval_id, tenant_id, card_id, created_at),
    )


def get_fleet_action_approval(approval_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM fleet_action_approvals WHERE approval_id = ?", (approval_id,)
        ).fetchone()
        return dict(row) if row else None


def list_fleet_action_approvals(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM fleet_action_approvals WHERE tenant_id = ? ORDER BY created_at",
            (tenant_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def consume_approval_in_txn(conn, approval_id):
    """consume_approval on an already-open connection (no commit)."""
    cur = conn.execute(
        "UPDATE approvals SET used=1 WHERE approval_id=? AND status='granted' AND used=0",
        (approval_id,),
    )
    return cur.rowcount > 0


def insert_fleet_task_link(conn, tenant_id, fleet_task_id, hub_task_id, created_at):
    """In-transaction (no commit): link a P0 task to a Hub task."""
    conn.execute(
        "INSERT INTO fleet_task_links (tenant_id, fleet_task_id, hub_task_id, created_at) "
        "VALUES (?, ?, ?, ?)",
        (tenant_id, fleet_task_id, hub_task_id, created_at),
    )


def list_fleet_task_links(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM fleet_task_links WHERE tenant_id = ?", (tenant_id,)
        ).fetchall()
        return {r["fleet_task_id"]: r["hub_task_id"] for r in rows}


def get_fleet_task_link_for_hub(tenant_id, hub_task_id):
    """One linked fleet id for a hub task (timeline: no full link scan)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT fleet_task_id FROM fleet_task_links "
            "WHERE tenant_id = ? AND hub_task_id = ?",
            (tenant_id, hub_task_id)).fetchone()
    return row["fleet_task_id"] if row else None


def get_fleet_task_link_for_fleet(tenant_id, fleet_task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT hub_task_id FROM fleet_task_links "
            "WHERE tenant_id = ? AND fleet_task_id = ?",
            (tenant_id, fleet_task_id)).fetchone()
    return row["hub_task_id"] if row else None


def get_fleet_action_approval_by_card(tenant_id, card_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM fleet_action_approvals WHERE tenant_id = ? AND card_id = ?",
            (tenant_id, card_id),
        ).fetchone()
        return dict(row) if row else None
