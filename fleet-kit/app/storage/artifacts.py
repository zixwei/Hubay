"""Artifact storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect, _now_iso and
insert_hub_event stay outside this module and are resolved lazily
through the package so monkeypatching storage.<name> still takes effect.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


def _now_iso():
    from app.storage import _now_iso as _fn
    return _fn()


def insert_hub_event(conn, *, tenant_id, task_id, event_type, envelope):
    from app.storage import insert_hub_event as _fn
    return _fn(conn, tenant_id=tenant_id, task_id=task_id,
               event_type=event_type, envelope=envelope)


# --- T14 artifacts (chunked upload, integrity verification) ---


def insert_artifact(artifact_id, task_id, tenant_id, content_type, total_size, trace_id=None):
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO artifacts "
            "(artifact_id, task_id, tenant_id, content_type, total_size, "
            " received_size, chunk_count, last_chunk_received, status, "
            " created_at, updated_at, trace_id) "
            "VALUES (?, ?, ?, ?, ?, 0, 0, 0, 'UPLOADING', ?, ?, ?)",
            (artifact_id, task_id, tenant_id, content_type, total_size, now, now, trace_id),
        )
        conn.commit()


def get_artifact(artifact_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def list_artifacts_for_task(task_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM artifacts WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def insert_artifact_chunk(chunk_id, artifact_id, task_id, tenant_id, chunk_index,
                          sha256, size, content_type, is_last, data):
    now = _now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO artifact_chunks "
            "(chunk_id, artifact_id, task_id, tenant_id, chunk_index, sha256, "
            " size, content_type, is_last, data, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chunk_id, artifact_id, task_id, tenant_id, chunk_index, sha256,
             size, content_type, 1 if is_last else 0, data, now),
        )
        conn.execute(
            "UPDATE artifacts SET received_size = received_size + ?, "
            "chunk_count = chunk_count + 1, "
            "last_chunk_received = CASE WHEN ? THEN 1 ELSE last_chunk_received END, "
            "updated_at = ? WHERE artifact_id = ?",
            (size, 1 if is_last else 0, now, artifact_id),
        )
        conn.commit()


def list_artifact_chunks(artifact_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM artifact_chunks WHERE artifact_id = ? "
            "ORDER BY chunk_index ASC",
            (artifact_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def set_artifact_status_cas(artifact_id, expected_status, new_status):
    """Compare-and-set: move only when the current status is expected_status.
    Returns True when a row moved."""
    now = _now_iso()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE artifacts SET status = ?, updated_at = ? "
            "WHERE artifact_id = ? AND status = ?",
            (new_status, now, artifact_id, expected_status),
        )
        if cur.rowcount > 0 and new_status == "COMPLETED":
            # #yrqyzz: artifact.completed, same transaction, only on the
            # branch that actually reaches COMPLETED (legacy issue 2) --
            # set_artifact_status_cas is also used by _fail() for
            # VALIDATION_FAILED/TRANSFER_FAILED, which must NOT emit this
            # event. task_id/tenant_id read back from the artifacts row
            # inside this same block/connection.
            row = conn.execute(
                "SELECT task_id, tenant_id, content_type, total_size "
                "FROM artifacts WHERE artifact_id = ?",
                (artifact_id,),
            ).fetchone()
            from app.messaging import build_envelope

            task_row = conn.execute(
                "SELECT agent_id FROM tasks WHERE task_id = ?", (row["task_id"],)
            ).fetchone()
            artifact_envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id="console",
                recipient_agent_id=task_row["agent_id"] if task_row else "console",
                task_id=row["task_id"],
                event_type="artifact.completed",
                payload={
                    "artifact_id": artifact_id,
                    "task_id": row["task_id"],
        "project_id": row["project_id"] if "project_id" in row.keys() else None,
                    "content_type": row["content_type"],
                    "total_size": row["total_size"],
                },
            )
            insert_hub_event(
                conn, tenant_id=row["tenant_id"], task_id=row["task_id"],
                event_type="artifact.completed", envelope=artifact_envelope,
            )
        conn.commit()
        return cur.rowcount > 0
