"""Runner + task handoff row storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect and
loads_stored_json stay in the package __init__ and are resolved lazily
so monkeypatching storage.connect / storage.loads_stored_json still
takes effect.
"""
import json


def connect():
    from app.storage import connect as _connect
    return _connect()


def loads_stored_json(*args, **kwargs):
    from app.storage import loads_stored_json as _loads
    return _loads(*args, **kwargs)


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
