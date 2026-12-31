"""Memories/adapters/runners/handoffs/inbox storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect.
"""
import json
from datetime import datetime, timezone

from app.messaging import loads_stored_json


def connect():
    from app.storage import connect as _connect
    return _connect()


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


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


# --- Multi-device runners & task handoff snapshots -------------------------


def _runner_row_to_dict(row) -> dict:
    d = dict(row)
    d["is_active"] = bool(d.get("is_active", 0))
    return d


def upsert_agent_runner(
    *,
    tenant_id: str,
    agent_id: str,
    runner_id: str,
    device_name: str,
    os_name: str,
    workspace_path: str,
    repo: str,
    branch: str,
    commit_sha: str,
    now_iso: str,
    takeover: bool = True,
) -> dict:
    """Register or refresh a physical runner for a logical agent_id.
    When takeover=True, marks this runner active and deactivates sibling
    runners of the same (tenant_id, agent_id) atomically."""
    with connect() as conn:
        if takeover:
            conn.execute(
                "UPDATE agent_runners SET is_active = 0, updated_at = ? "
                "WHERE tenant_id = ? AND agent_id = ? AND runner_id != ?",
                (now_iso, tenant_id, agent_id, runner_id),
            )
        existing = conn.execute(
            "SELECT runner_id, agent_id FROM agent_runners "
            "WHERE tenant_id = ? AND runner_id = ?",
            (tenant_id, runner_id),
        ).fetchone()
        if existing and existing["agent_id"] != agent_id:
            # A runner_id belongs to the agent that first registered it;
            # another agent reusing the id must not hijack the runner.
            raise ValueError(
                f"runner_id {runner_id!r} is already registered to another agent"
            )
        if existing:
            conn.execute(
                "UPDATE agent_runners SET device_name = ?, "
                "os_name = ?, workspace_path = ?, repo = ?, branch = ?, "
                "commit_sha = ?, status = 'online', is_active = ?, "
                "last_seen_at = ?, updated_at = ? "
                "WHERE tenant_id = ? AND runner_id = ? AND agent_id = ?",
                (
                    device_name, os_name, workspace_path,
                    repo, branch, commit_sha, 1 if takeover else 0,
                    now_iso, now_iso, tenant_id, runner_id, agent_id,
                ),
            )
        else:
            conn.execute(
                "INSERT INTO agent_runners ("
                "runner_id, tenant_id, agent_id, device_name, os_name, "
                "workspace_path, repo, branch, commit_sha, status, "
                "is_active, last_seen_at, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', ?, ?, ?, ?)",
                (
                    runner_id, tenant_id, agent_id, device_name, os_name,
                    workspace_path, repo, branch, commit_sha,
                    1 if takeover else 0, now_iso, now_iso, now_iso,
                ),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM agent_runners WHERE tenant_id = ? AND runner_id = ?",
            (tenant_id, runner_id),
        ).fetchone()
    return _runner_row_to_dict(row)


def get_agent_runner(tenant_id: str, runner_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM agent_runners WHERE tenant_id = ? AND runner_id = ?",
            (tenant_id, runner_id),
        ).fetchone()
    return _runner_row_to_dict(row) if row else None


def list_agent_runners(tenant_id: str, agent_id: str | None = None) -> list[dict]:
    with connect() as conn:
        if agent_id:
            rows = conn.execute(
                "SELECT * FROM agent_runners "
                "WHERE tenant_id = ? AND agent_id = ? "
                "ORDER BY is_active DESC, last_seen_at DESC",
                (tenant_id, agent_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_runners WHERE tenant_id = ? "
                "ORDER BY agent_id ASC, is_active DESC, last_seen_at DESC",
                (tenant_id,),
            ).fetchall()
    return [_runner_row_to_dict(r) for r in rows]


def touch_agent_runner(
    tenant_id: str,
    runner_id: str,
    now_iso: str,
    *,
    repo: str | None = None,
    branch: str | None = None,
    commit_sha: str | None = None,
    status: str = "online",
    agent_id: str | None = None,
) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM agent_runners WHERE tenant_id = ? AND runner_id = ?",
            (tenant_id, runner_id),
        ).fetchone()
        if not row:
            return None
        if agent_id is not None and row["agent_id"] != agent_id:
            return None
        conn.execute(
            "UPDATE agent_runners SET repo = ?, branch = ?, commit_sha = ?, "
            "status = ?, last_seen_at = ?, updated_at = ? "
            "WHERE tenant_id = ? AND runner_id = ?",
            (
                row["repo"] if repo is None else repo,
                row["branch"] if branch is None else branch,
                row["commit_sha"] if commit_sha is None else commit_sha,
                status,
                now_iso,
                now_iso,
                tenant_id,
                runner_id,
            ),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM agent_runners WHERE tenant_id = ? AND runner_id = ?",
            (tenant_id, runner_id),
        ).fetchone()
    return _runner_row_to_dict(updated)


def _handoff_row_to_dict(row) -> dict:
    d = dict(row)
    d["artifacts"] = loads_stored_json(
        d.pop("artifacts_json", "[]"), [], str)
    return d


def insert_task_handoff(
    *,
    handoff_id: str,
    tenant_id: str,
    task_id: str,
    agent_id: str,
    runner_id: str | None,
    device_name: str,
    repo: str,
    branch: str,
    commit_sha: str,
    summary: str,
    next_steps: str,
    artifacts: list,
    created_at: str,
) -> dict:
    with connect() as conn:
        conn.execute(
            "INSERT INTO task_handoffs ("
            "handoff_id, tenant_id, task_id, agent_id, runner_id, device_name, "
            "repo, branch, commit_sha, summary, next_steps, artifacts_json, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                handoff_id, tenant_id, task_id, agent_id, runner_id, device_name,
                repo, branch, commit_sha, summary, next_steps,
                json.dumps(artifacts or [], ensure_ascii=False), created_at,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM task_handoffs WHERE tenant_id = ? AND handoff_id = ?",
            (tenant_id, handoff_id),
        ).fetchone()
    return _handoff_row_to_dict(row)


def list_task_handoffs(
    tenant_id: str,
    *,
    task_id: str | None = None,
    agent_id: str | None = None,
    limit: int = 20,
) -> list[dict]:
    clauses = ["tenant_id = ?"]
    params: list = [tenant_id]
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if agent_id:
        clauses.append("agent_id = ?")
        params.append(agent_id)
    params.append(max(1, min(int(limit), 100)))
    sql = (
        "SELECT * FROM task_handoffs WHERE " + " AND ".join(clauses)
        + " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    )
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_handoff_row_to_dict(r) for r in rows]


# --- Read/unread inbox (#lag7yd) -------------------------------------
# Unread = messages an agent sent to the owner console that have no
# read mark. Task and plain messages share one口径; dispatch/approval
# flavoured events count as high priority.

_HIGH_PRIORITY_EVENTS = ("dispatched", "task.created", "approval.requested",
                         "fleet.decision_needed")


def inbox_unread(tenant_id, reader="console"):
    with connect() as conn:
        rows = conn.execute(
            "SELECT m.sender_agent_id AS agent_id, COUNT(*) AS unread, "
            "SUM(CASE WHEN m.event_type IN (%s) THEN 1 ELSE 0 END) "
            "AS high_priority, MAX(m.created_at) AS latest_at "
            "FROM messages m LEFT JOIN message_reads r "
            "ON r.tenant_id = m.tenant_id AND r.reader_agent_id = ? "
            "AND r.message_id = m.message_id "
            "WHERE m.tenant_id = ? AND m.recipient_agent_id = ? "
            "AND m.sender_agent_id != ? AND r.message_id IS NULL "
            "GROUP BY m.sender_agent_id ORDER BY latest_at DESC"
            % ",".join("?" * len(_HIGH_PRIORITY_EVENTS)),
            (*_HIGH_PRIORITY_EVENTS, reader, tenant_id, reader, reader),
        ).fetchall()
    agents = [dict(r) for r in rows]
    return {"total": sum(a["unread"] for a in agents), "agents": agents}


def inbox_mark_read(tenant_id, agent_id, reader="console", message_ids=None):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        if message_ids:
            marks = ",".join("?" * len(message_ids))
            cur = conn.execute(
                "INSERT OR IGNORE INTO message_reads "
                "(tenant_id, reader_agent_id, message_id, agent_id, read_at) "
                "SELECT tenant_id, ?, message_id, sender_agent_id, ? "
                "FROM messages WHERE tenant_id = ? "
                "AND sender_agent_id = ? AND recipient_agent_id = ? "
                f"AND message_id IN ({marks})",
                (reader, now, tenant_id, agent_id, reader, *message_ids))
        else:
            cur = conn.execute(
                "INSERT OR IGNORE INTO message_reads "
                "(tenant_id, reader_agent_id, message_id, agent_id, read_at) "
                "SELECT tenant_id, ?, message_id, sender_agent_id, ? "
                "FROM messages WHERE tenant_id = ? "
                "AND sender_agent_id = ? AND recipient_agent_id = ?",
                (reader, now, tenant_id, agent_id, reader))
        conn.commit()
        return cur.rowcount


def inbox_mark_unread(tenant_id, agent_id, reader="console", message_id=None):
    """Manual unread: drop the read mark of one message (default the
    latest read one from this agent). Returns rows removed."""
    with connect() as conn:
        if not message_id:
            row = conn.execute(
                "SELECT r.message_id FROM message_reads r "
                "JOIN messages m ON m.message_id = r.message_id "
                "AND m.tenant_id = r.tenant_id "
                "WHERE r.tenant_id = ? AND r.reader_agent_id = ? "
                "AND r.agent_id = ? ORDER BY m.created_at DESC LIMIT 1",
                (tenant_id, reader, agent_id)).fetchone()
            if row is None:
                return 0
            message_id = row["message_id"]
        cur = conn.execute(
            "DELETE FROM message_reads WHERE tenant_id = ? "
            "AND reader_agent_id = ? AND agent_id = ? AND message_id = ?",
            (tenant_id, reader, agent_id, message_id))
        conn.commit()
        return cur.rowcount
