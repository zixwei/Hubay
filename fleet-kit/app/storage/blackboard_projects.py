"""Classroom blackboard + projects storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/build_envelope/
insert_hub_event stay in the package __init__ and are resolved lazily so
monkeypatching storage.<name> still takes effect. Internal callers likewise
resolve _insert_blackboard_event through the package (see
_emit_blackboard_event) so monkeypatching storage._insert_blackboard_event
still intercepts.
"""
import json
import sqlite3

from app.messaging import clean_surrogates_deep, loads_stored_json


def connect():
    from app.storage import connect as _connect
    return _connect()


def build_envelope(*args, **kwargs):
    from app.storage import build_envelope as _build_envelope
    return _build_envelope(*args, **kwargs)


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _insert_hub_event
    return _insert_hub_event(*args, **kwargs)


def _emit_blackboard_event(conn, post, event_type):
    # Resolve through the package so tests monkeypatching
    # storage._insert_blackboard_event still intercept (move-only split
    # must not change the patch surface).
    from app.storage import _insert_blackboard_event as _emit
    return _emit(conn, post, event_type)


# --- Classroom Blackboard --------------------------------------------------


def _blackboard_row_to_dict(row) -> dict:
    d = dict(row)
    d["pinned"] = bool(d.get("pinned", 0))
    d["mentions"] = loads_stored_json(
        d.pop("mentions_json", "[]"), [], str)
    return clean_surrogates_deep(d)


def get_blackboard_post(tenant_id: str, post_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM blackboard_posts WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        ).fetchone()
    return _blackboard_row_to_dict(row) if row else None


def get_blackboard_by_idempotency_key(
    tenant_id: str, client_idempotency_key: str
) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM blackboard_posts "
            "WHERE tenant_id = ? AND client_idempotency_key = ?",
            (tenant_id, client_idempotency_key),
        ).fetchone()
    return _blackboard_row_to_dict(row) if row else None


def count_pinned_blackboard_posts(tenant_id: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM blackboard_posts "
            "WHERE tenant_id = ? AND pinned = 1",
            (tenant_id,),
        ).fetchone()
    return int(row["cnt"]) if row else 0


def list_active_tasks(
    tenant_id: str,
    *,
    limit: int = 12,
    project_id: str | None = None,
    visible_agent_id: str | None = None,
) -> list[dict]:
    lim = max(1, min(int(limit), 100))
    params: list = [tenant_id]
    proj_clause = ""
    if project_id:
        proj_clause = "AND project_id = ? "
        params.append(project_id)
    elif visible_agent_id:
        proj_clause = (
            "AND (project_id IS NULL OR project_id IN ("
            "SELECT project_id FROM project_members WHERE tenant_id = ? AND agent_id = ?"
            ")) "
        )
        params.extend([tenant_id, visible_agent_id])
    params.append(lim)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks "
            "WHERE tenant_id = ? "
            f"{proj_clause}"
            "AND LOWER(status) NOT IN ('completed', 'failed', 'cancelled') "
            "AND archived_at IS NULL "
            "ORDER BY updated_at DESC, created_at DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [clean_surrogates_deep(dict(r)) for r in rows]


def set_task_project(tenant_id: str, task_id: str, project_id: str | None) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tasks SET project_id = ? WHERE tenant_id = ? AND task_id = ?",
            (project_id, tenant_id, task_id),
        )
        conn.commit()
        return cur.rowcount > 0


def _insert_blackboard_event(conn, post: dict, event_type: str) -> None:
    """Write one blackboard.* outbox row on the caller's connection, so it
    commits (or rolls back) in the SAME transaction as the blackboard
    write that caused it -- without this, blackboard changes never reach
    the SSE stream / GET /events replay at all.

    hub_events.task_id is NOT NULL and carries the entity scope for
    non-task events (agent_id for agent.*, chat_id for group.*), so it
    holds the post_id here; the post's own optional task_id/project_id
    ride in the payload. The payload is the full post snapshot (minus
    the client idempotency key) so a replaying client can apply the
    event without a follow-up REST read.

    Idempotency: blackboard.posted keys deterministically on the
    post_id (a post is created once; idempotent retries return
    stored=False before reaching here and write no event).
    pinned/unpinned deliberately use build_envelope's fresh message_id:
    pin -> unpin -> pin is three real transitions and each must emit,
    so a post+state key would UNIQUE-collide on the second pin and roll
    the pin itself back. Duplicate emission for one transition is
    prevented by set_blackboard_pinned's conditional UPDATE instead.
    """
    from app.messaging import build_envelope

    payload = {k: v for k, v in post.items() if k != "client_idempotency_key"}
    author = post.get("author") or "owner"
    envelope = build_envelope(
        tenant_id=post["tenant_id"],
        sender_agent_id=author if author != "owner" else "console",
        recipient_agent_id="console",
        task_id=post["post_id"],
        event_type=event_type,
        payload=payload,
        client_idempotency_key=(
            f"blackboard.posted:{post['post_id']}"
            if event_type == "blackboard.posted"
            else None
        ),
    )
    insert_hub_event(
        conn,
        tenant_id=post["tenant_id"],
        task_id=post["post_id"],
        event_type=event_type,
        envelope=envelope,
    )


def insert_blackboard_post(
    *,
    post_id: str,
    tenant_id: str,
    author: str,
    kind: str,
    title: str,
    content: str,
    mentions: list,
    pinned: bool,
    task_id: str | None,
    created_at: str,
    client_idempotency_key: str | None = None,
    project_id: str | None = None,
) -> tuple[dict, bool]:
    with connect() as conn:
        if client_idempotency_key:
            existing = conn.execute(
                "SELECT * FROM blackboard_posts "
                "WHERE tenant_id = ? AND client_idempotency_key = ?",
                (tenant_id, client_idempotency_key),
            ).fetchone()
            if existing:
                return _blackboard_row_to_dict(existing), False
        try:
            conn.execute(
                "INSERT INTO blackboard_posts ("
                "post_id, tenant_id, author, kind, title, content, "
                "mentions_json, pinned, task_id, project_id, client_idempotency_key, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    post_id, tenant_id, author, kind, title, content,
                    json.dumps(mentions or [], ensure_ascii=False),
                    1 if pinned else 0, task_id, project_id, client_idempotency_key, created_at,
                ),
            )
        except sqlite3.IntegrityError:
            if client_idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM blackboard_posts "
                    "WHERE tenant_id = ? AND client_idempotency_key = ?",
                    (tenant_id, client_idempotency_key),
                ).fetchone()
                if existing:
                    return _blackboard_row_to_dict(existing), False
            raise
        row = conn.execute(
            "SELECT * FROM blackboard_posts WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        ).fetchone()
        post = _blackboard_row_to_dict(row)
        # Same transaction as the INSERT above: the one commit below
        # lands the post and its blackboard.posted outbox row together,
        # so SSE/replay can never miss a committed post (or see an
        # event for a post that rolled back).
        _emit_blackboard_event(conn, post, "blackboard.posted")
        conn.commit()
    return post, True


def list_blackboard_posts(
    tenant_id: str,
    *,
    limit: int = 20,
    pinned_only: bool = False,
    project_id: str | None = None,
    visible_agent_id: str | None = None,
) -> list[dict]:
    lim = max(1, min(int(limit), 100))
    conds = ["tenant_id = ?"]
    params: list = [tenant_id]
    if pinned_only:
        conds.append("pinned = 1")
    if project_id:
        conds.append("project_id = ?")
        params.append(project_id)
    elif visible_agent_id:
        conds.append(
            "(project_id IS NULL OR project_id IN ("
            "SELECT project_id FROM project_members WHERE tenant_id = ? AND agent_id = ?"
            "))"
        )
        params.extend([tenant_id, visible_agent_id])
    params.append(lim)
    where = " AND ".join(conds)
    sql = (
        f"SELECT * FROM blackboard_posts WHERE {where} "
        "ORDER BY pinned DESC, created_at DESC, rowid DESC LIMIT ?"
    )
    with connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_blackboard_row_to_dict(r) for r in rows]


def set_blackboard_pinned(tenant_id: str, post_id: str, pinned: bool) -> dict | None:
    """Flip a post's pinned flag, emitting blackboard.pinned/unpinned in
    the same transaction -- only when the flag actually changes. The
    UPDATE is conditional on the current value, so a no-op re-pin (or a
    concurrent duplicate) moves no row and emits no event; it still
    returns the current post, and None only when the post is absent."""
    want = 1 if pinned else 0
    with connect() as conn:
        cur = conn.execute(
            "UPDATE blackboard_posts SET pinned = ? "
            "WHERE tenant_id = ? AND post_id = ? AND pinned != ?",
            (want, tenant_id, post_id, want),
        )
        row = conn.execute(
            "SELECT * FROM blackboard_posts WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        ).fetchone()
        if row is None:
            return None
        post = _blackboard_row_to_dict(row)
        if cur.rowcount == 0:
            return post
        _emit_blackboard_event(
            conn, post,
            "blackboard.pinned" if pinned else "blackboard.unpinned",
        )
        conn.commit()
    return post


def update_blackboard_post(tenant_id: str, post_id: str,
                           fields: dict) -> dict | None:
    """Edit title/content/kind of one post (tenant-scoped), emitting
    blackboard.updated in the same transaction. Only the whitelisted
    columns move; None when the post is absent in this tenant."""
    allowed = {k: fields[k] for k in ("title", "content", "kind")
               if k in fields}
    if not allowed:
        return get_blackboard_post(tenant_id, post_id)
    sets = ", ".join(f"{k} = ?" for k in allowed)
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE blackboard_posts SET {sets} "
            "WHERE tenant_id = ? AND post_id = ?",
            (*allowed.values(), tenant_id, post_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM blackboard_posts "
            "WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        ).fetchone()
        post = _blackboard_row_to_dict(row)
        _emit_blackboard_event(conn, post, "blackboard.updated")
        conn.commit()
    return post


def delete_blackboard_post(tenant_id: str, post_id: str) -> dict | None:
    """Delete one post (tenant-scoped), emitting blackboard.deleted
    with the pre-delete snapshot in the same transaction. Returns the
    deleted post, or None when absent in this tenant."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM blackboard_posts "
            "WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        ).fetchone()
        if row is None:
            return None
        post = _blackboard_row_to_dict(row)
        conn.execute(
            "DELETE FROM blackboard_posts "
            "WHERE tenant_id = ? AND post_id = ?",
            (tenant_id, post_id),
        )
        _emit_blackboard_event(conn, post, "blackboard.deleted")
        conn.commit()
    return post


def _hydrate_project(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    pid = row["project_id"]
    tid = row["tenant_id"]
    m_rows = conn.execute(
        "SELECT agent_id FROM project_members "
        "WHERE tenant_id = ? AND project_id = ? ORDER BY added_at, agent_id",
        (tid, pid),
    ).fetchall()
    t_cnt = conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE tenant_id = ? AND project_id = ? "
        "AND LOWER(status) NOT IN ('completed', 'failed', 'cancelled') "
        "AND archived_at IS NULL",
        (tid, pid),
    ).fetchone()[0]
    b_cnt = conn.execute(
        "SELECT COUNT(*) FROM blackboard_posts WHERE tenant_id = ? AND project_id = ?",
        (tid, pid),
    ).fetchone()[0]
    return {
        "project_id": pid,
        "tenant_id": tid,
        "name": row["name"],
        "description": row["description"],
        "archived": bool(row["archived"]),
        "sort_order": row["sort_order"] if "sort_order" in row.keys() else None,
        "member_agent_ids": [r["agent_id"] for r in m_rows],
        "active_task_count": int(t_cnt),
        "board_post_count": int(b_cnt),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_project(
    tenant_id: str,
    *,
    project_id: str,
    name: str,
    description: str,
    agent_ids: list[str],
    now_iso: str,
) -> dict:
    with connect() as conn:
        conn.execute(
            "INSERT INTO projects "
            "(project_id, tenant_id, name, description, archived, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, ?, ?)",
            (project_id, tenant_id, name, description, now_iso, now_iso),
        )
        for aid in agent_ids:
            conn.execute(
                "INSERT OR IGNORE INTO project_members "
                "(project_id, tenant_id, agent_id, role, added_at) "
                "VALUES (?, ?, ?, '', ?)",
                (project_id, tenant_id, aid, now_iso),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM projects WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        ).fetchone()
        return _hydrate_project(conn, row)


def existing_agent_ids(tenant_id: str, agent_ids: list[str]) -> set[str]:
    if not agent_ids:
        return set()
    placeholders = ",".join("?" for _ in agent_ids)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT agent_id FROM agents WHERE tenant_id = ? AND agent_id IN ({placeholders})",
            (tenant_id, *agent_ids),
        ).fetchall()
    return {r["agent_id"] for r in rows}


def list_projects(
    tenant_id: str,
    *,
    include_archived: bool = False,
    member_agent_id: str | None = None,
) -> list[dict]:
    conds = ["tenant_id = ?"]
    params: list = [tenant_id]
    if not include_archived:
        conds.append("archived = 0")
    if member_agent_id:
        conds.append(
            "project_id IN (SELECT project_id FROM project_members WHERE tenant_id = ? AND agent_id = ?)"
        )
        params.extend([tenant_id, member_agent_id])
    where = " AND ".join(conds)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM projects WHERE {where} "
            "ORDER BY (sort_order IS NULL), sort_order, created_at ASC, rowid ASC",
            tuple(params),
        ).fetchall()
        return [_hydrate_project(conn, r) for r in rows]


def set_project_order(tenant_id: str, project_ids: list[str]) -> list[str] | None:
    """Persist the owner's project-pill order: listed projects get
    sort_order 0..n-1 in the given sequence, in one transaction, with a
    project.reordered hub event so other clients refresh. Projects not
    listed keep their previous sort_order. Returns the tenant's full
    ordered id list, or None when any listed id is not a project of this
    tenant (nothing is written then)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        known = {r[0] for r in conn.execute(
            "SELECT project_id FROM projects WHERE tenant_id = ?",
            (tenant_id,)).fetchall()}
        if any(pid not in known for pid in project_ids):
            return None
        for i, project_id in enumerate(project_ids):
            conn.execute(
                "UPDATE projects SET sort_order = ? "
                "WHERE project_id = ? AND tenant_id = ?",
                (i, project_id, tenant_id))
        from app.messaging import build_envelope

        envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id="console",
            recipient_agent_id="console",
            task_id="projects-order",
            event_type="project.reordered",
            payload={"project_ids": list(project_ids)},
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id="projects-order",
            event_type="project.reordered", envelope=envelope,
        )
        conn.commit()
    return [p["project_id"] for p in list_projects(
        tenant_id, include_archived=True)]


def get_project(tenant_id: str, project_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        ).fetchone()
        if not row:
            return None
        return _hydrate_project(conn, row)


def update_project(
    tenant_id: str,
    project_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    archived: bool | None = None,
    agent_ids: list[str] | None = None,
    now_iso: str,
) -> dict | None:
    with connect() as conn:
        existing = conn.execute(
            "SELECT * FROM projects WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        ).fetchone()
        if not existing:
            return None
        new_name = name if name is not None else existing["name"]
        new_desc = description if description is not None else existing["description"]
        new_arch = (1 if archived else 0) if archived is not None else existing["archived"]
        conn.execute(
            "UPDATE projects SET name = ?, description = ?, archived = ?, updated_at = ? "
            "WHERE tenant_id = ? AND project_id = ?",
            (new_name, new_desc, new_arch, now_iso, tenant_id, project_id),
        )
        if agent_ids is not None:
            conn.execute(
                "DELETE FROM project_members WHERE tenant_id = ? AND project_id = ?",
                (tenant_id, project_id),
            )
            for aid in agent_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO project_members "
                    "(project_id, tenant_id, agent_id, role, added_at) "
                    "VALUES (?, ?, ?, '', ?)",
                    (project_id, tenant_id, aid, now_iso),
                )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM projects WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        ).fetchone()
        return _hydrate_project(conn, row)


def delete_project(tenant_id: str, project_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM projects WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            "DELETE FROM project_members WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        )
        conn.execute(
            "UPDATE tasks SET project_id = NULL WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        )
        conn.execute(
            "UPDATE blackboard_posts SET project_id = NULL WHERE tenant_id = ? AND project_id = ?",
            (tenant_id, project_id),
        )
        conn.commit()
        return True
