"""Workflow run/template/step storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect.
"""
import sqlite3


def connect():
    from app.storage import connect as _connect
    return _connect()


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


# --- Workflow v0.1 (workflow-spec-v0.1) ---

# Fixed lists, so the column names interpolated into the conditional
# UPDATEs below are never caller input.
WORKFLOW_RUN_COLUMNS = ("status", "status_reason", "current_step_index")
WORKFLOW_STEP_COLUMNS = (
    "status", "attempt", "current_task_id", "task_ids", "approval_id",
    "acceptance", "artifacts", "failure_reason",
)


def insert_workflow_run(run, steps):
    """Insert a run and all of its step rows in one transaction.

    Returns (run_id, stored). A (tenant_id, client_idempotency_key) that is
    already taken writes nothing and returns the existing run id with
    stored=False (a retried create, not a new run)."""
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO workflow_runs (run_id, tenant_id, workflow_id, workflow_version, goal, bindings, status, current_step_index, created_by, client_idempotency_key, created_at, updated_at, definition) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run["run_id"], run["tenant_id"], run["workflow_id"],
                 run["workflow_version"], run["goal"], run["bindings"],
                 run["status"], run["current_step_index"], run["created_by"],
                 run["client_idempotency_key"], run["created_at"], run["updated_at"],
                 run.get("definition", "")),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            row = conn.execute(
                "SELECT run_id FROM workflow_runs WHERE tenant_id = ? AND client_idempotency_key = ?",
                (run["tenant_id"], run["client_idempotency_key"]),
            ).fetchone()
            if row is None:
                raise
            return row["run_id"], False
        for step in steps:
            conn.execute(
                "INSERT INTO workflow_steps (run_id, step_order, name, role, agent_id, status, updated_at) VALUES (?,?,?,?,?,?,?)",
                (step["run_id"], step["step_order"], step["name"], step["role"],
                 step["agent_id"], step["status"], step["updated_at"]),
            )
        conn.commit()
        return run["run_id"], True


def insert_workflow_template(row):
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO workflow_templates (template_id, tenant_id, name, definition, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (row["template_id"], row["tenant_id"], row["name"],
                 row["definition"], row["created_by"], row["created_at"],
                 row["updated_at"]),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            return False
        conn.commit()
        return True


def get_workflow_template(tenant_id, template_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM workflow_templates WHERE tenant_id = ? AND template_id = ?",
            (tenant_id, template_id),
        ).fetchone()
    return dict(row) if row else None


def list_workflow_templates(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM workflow_templates WHERE tenant_id = ? ORDER BY created_at, template_id",
            (tenant_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_workflow_template(tenant_id, template_id):
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM workflow_templates WHERE tenant_id = ? AND template_id = ?",
            (tenant_id, template_id),
        )
        conn.commit()
        return cur.rowcount > 0


def get_workflow_run(run_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    return dict(row) if row else None


def delete_workflow_run(run_id, tenant_id):
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM workflow_runs WHERE run_id = ? AND tenant_id = ?"
            " AND status IN ('paused','completed','failed','cancelled')",
            (run_id, tenant_id))
        if cur.rowcount:
            conn.execute("DELETE FROM workflow_steps WHERE run_id = ?", (run_id,))
        conn.commit()
        return cur.rowcount > 0


def get_workflow_run_by_key(tenant_id, client_idempotency_key):
    """Scoped by tenant first: another tenant's identical key is never found."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM workflow_runs WHERE tenant_id = ? AND client_idempotency_key = ?",
            (tenant_id, client_idempotency_key),
        ).fetchone()
    return dict(row) if row else None


def list_workflow_runs(tenant_id, limit=100):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM workflow_runs WHERE tenant_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (tenant_id, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def get_workflow_step(run_id, step_order):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM workflow_steps WHERE run_id = ? AND step_order = ?",
            (run_id, step_order),
        ).fetchone()
    return dict(row) if row else None


def list_workflow_steps(run_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM workflow_steps WHERE run_id = ? ORDER BY step_order",
            (run_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def _conditional_update(table, key_sql, key_params, allowed, expect, changes, now):
    """UPDATE ... SET changes WHERE key AND every expected column still has
    its expected value (None = IS NULL). Returns True if a row moved: the
    compare-and-set that keeps concurrent drivers of one run from both
    winning the same transition."""
    for col in list(expect) + list(changes):
        if col not in allowed:
            raise ValueError(f"column {col} not allowed for {table}")
    sets = [f"{col} = ?" for col in changes] + ["updated_at = ?"]
    params = list(changes.values()) + [now]
    where = [key_sql]
    params += list(key_params)
    for col, value in expect.items():
        if value is None:
            where.append(f"{col} IS NULL")
        else:
            where.append(f"{col} = ?")
            params.append(value)
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE {table} SET {', '.join(sets)} WHERE {' AND '.join(where)}",
            tuple(params),
        )
        conn.commit()
        return cur.rowcount > 0


def update_workflow_run(run_id, expect, changes):
    return _conditional_update(
        "workflow_runs", "run_id = ?", (run_id,), WORKFLOW_RUN_COLUMNS,
        expect, changes, now_iso(),
    )


def update_workflow_step(run_id, step_order, expect, changes):
    return _conditional_update(
        "workflow_steps", "run_id = ? AND step_order = ?", (run_id, step_order),
        WORKFLOW_STEP_COLUMNS, expect, changes, now_iso(),
    )
