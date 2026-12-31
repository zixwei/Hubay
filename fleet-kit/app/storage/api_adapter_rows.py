"""API adapter row storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect stays in the
package __init__ and is resolved lazily so monkeypatching
storage.connect still takes effect.
"""
import json


def connect():
    from app.storage import connect as _connect
    return _connect()


# --- API adapter + identity feeding (app/api_adapter.py) -------------------
#
# Plain row access only; tier rules, identity-packet assembly, budget
# checks and the provider call live in app.api_adapter. Tenant-scoped.

_ADAPTER_COLUMNS = (
    "tenant_id", "agent_id", "response_tier", "provider", "model",
    "base_url", "key_source", "secret_name", "env_var", "capabilities",
    "permissions", "instructions", "memory_summary", "task_context",
    "daily_batch_time", "price_in_cents_per_1k",
    "price_out_cents_per_1k", "budget_cap_cents", "enabled",
    "updated_at",
)


def upsert_agent_adapter(row):
    values = []
    for k in _ADAPTER_COLUMNS:
        v = row[k]
        if k in ("capabilities", "permissions"):
            v = json.dumps(v)
        elif k == "enabled":
            v = 1 if v else 0
        values.append(v)
    updates = ", ".join(
        f"{k}=excluded.{k}" for k in _ADAPTER_COLUMNS[2:])
    with connect() as conn:
        conn.execute(
            f"INSERT INTO agent_adapters ({', '.join(_ADAPTER_COLUMNS)}) "
            f"VALUES ({', '.join('?' * len(_ADAPTER_COLUMNS))}) "
            f"ON CONFLICT (tenant_id, agent_id) DO UPDATE SET {updates}",
            values,
        )
        conn.commit()
    return get_agent_adapter(row["tenant_id"], row["agent_id"])


def get_agent_adapter(tenant_id, agent_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM agent_adapters "
            "WHERE tenant_id = ? AND agent_id = ?",
            (tenant_id, agent_id),
        ).fetchone()
    return dict(row) if row is not None else None


def list_agent_adapters(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_adapters WHERE tenant_id = ? "
            "ORDER BY agent_id",
            (tenant_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def insert_adapter_run(row):
    with connect() as conn:
        conn.execute(
            "INSERT INTO adapter_runs (run_id, tenant_id, agent_id, "
            "task_id, response_tier, prompt, status, result, error, "
            "usage, cost_entry_id, cost_cents, identity_memory_ids, "
            "created_at, updated_at, delivered_at, completed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["run_id"], row["tenant_id"], row["agent_id"],
             row.get("task_id"), row["response_tier"], row["prompt"],
             row["status"], row.get("result"), row.get("error"),
             json.dumps(row.get("usage") or {}),
             row.get("cost_entry_id"), row.get("cost_cents"),
             json.dumps(row.get("identity_memory_ids") or []),
             row["created_at"], row["updated_at"],
             row.get("delivered_at"), row.get("completed_at")),
        )
        conn.commit()
    return get_adapter_run(row["tenant_id"], row["run_id"])


def get_adapter_run(tenant_id, run_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM adapter_runs "
            "WHERE tenant_id = ? AND run_id = ?",
            (tenant_id, run_id),
        ).fetchone()
    return dict(row) if row is not None else None


def list_adapter_runs(tenant_id, agent_id=None, status=None, limit=100):
    sql = "SELECT * FROM adapter_runs WHERE tenant_id = ?"
    args = [tenant_id]
    if agent_id:
        sql += " AND agent_id = ?"
        args.append(agent_id)
    if status:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY created_at DESC, run_id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 500)))
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def update_adapter_run(tenant_id, run_id, fields):
    if not fields:
        return get_adapter_run(tenant_id, run_id)
    assignments = ", ".join(f"{k} = ?" for k in fields)
    values = [
        json.dumps(v) if k in ("usage", "identity_memory_ids") else v
        for k, v in fields.items()
    ]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE adapter_runs SET {assignments} "
            "WHERE tenant_id = ? AND run_id = ?",
            (*values, tenant_id, run_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_adapter_run(tenant_id, run_id)


def complete_adapter_run(tenant_id, run_id, result, now_iso):
    """CAS batched/delivered -> completed; a racing second submit
    gets None instead of overwriting the first result."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE adapter_runs SET status = 'completed', "
            "result = ?, updated_at = ?, completed_at = ?, "
            "delivered_at = COALESCE(delivered_at, ?) "
            "WHERE tenant_id = ? AND run_id = ? "
            "AND status IN ('batched', 'delivered')",
            (result, now_iso, now_iso, now_iso, tenant_id, run_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_adapter_run(tenant_id, run_id)


def claim_adapter_run(tenant_id, run_id, now_iso):
    """Daily-batch claim, once only: batched -> delivered as a CAS, so
    a second claim (or a racing one) gets None, never the same run."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE adapter_runs SET status = 'delivered', "
            "delivered_at = ?, updated_at = ? "
            "WHERE tenant_id = ? AND run_id = ? AND status = 'batched'",
            (now_iso, now_iso, tenant_id, run_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_adapter_run(tenant_id, run_id)
