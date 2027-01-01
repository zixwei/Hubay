"""Task core + agent heartbeat storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. External names
(connect, insert_hub_event, now_iso, _iso_days_ago, _notify_list_view_write, _task_participant_clause, ack_deliveries_for_task_in_txn, create_delivery_in_txn, insert_ledger_in_txn, normalize_level) stay in / are re-exported by the package
__init__ and are resolved lazily so monkeypatching storage.<name>
still takes effect.
"""
import base64
import json
import re
import sqlite3
from datetime import datetime, timezone

from app.messaging import clean_surrogates, clean_surrogates_deep


def connect(*args, **kwargs):
    from app.storage import connect as _impl
    return _impl(*args, **kwargs)


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _impl
    return _impl(*args, **kwargs)


def now_iso(*args, **kwargs):
    from app.storage import now_iso as _impl
    return _impl(*args, **kwargs)


def _iso_days_ago(*args, **kwargs):
    from app.storage import _iso_days_ago as _impl
    return _impl(*args, **kwargs)


def _notify_list_view_write(*args, **kwargs):
    from app.storage import _notify_list_view_write as _impl
    return _impl(*args, **kwargs)


def _task_participant_clause(*args, **kwargs):
    from app.storage import _task_participant_clause as _impl
    return _impl(*args, **kwargs)


def ack_deliveries_for_task_in_txn(*args, **kwargs):
    from app.storage import ack_deliveries_for_task_in_txn as _impl
    return _impl(*args, **kwargs)


def create_delivery_in_txn(*args, **kwargs):
    from app.storage import create_delivery_in_txn as _impl
    return _impl(*args, **kwargs)


def insert_ledger_in_txn(*args, **kwargs):
    from app.storage import insert_ledger_in_txn as _impl
    return _impl(*args, **kwargs)


def normalize_level(*args, **kwargs):
    from app.storage import normalize_level as _impl
    return _impl(*args, **kwargs)


def _insert_message_row_via_package(*args, **kwargs):
    # insert_task's internal call goes through the package so
    # monkeypatching storage._insert_message_row still takes effect
    # (test_k0v13z_async_dispatch d6 rollback pin).
    from app.storage import _insert_message_row as _impl
    return _impl(*args, **kwargs)


def record_agent_heartbeat(agent_id, last_seen_at, tenant_id=None,
                           reconnected=False, disconnect_reason=None,
                           reconnect_event_id=None, runtime_location=None,
                           model_name=None, model_provider=None):
    """One heartbeat write. A reconnect recovery increments the ledger
    exactly once per disconnect event: the client retries the recovery
    report until it lands, carrying the same event id, and only an id
    not already in agent_reconnect_events counts -- retries cannot
    double-count (even after a newer episode) and a failed first
    report is not lost. A legacy report with no event id always counts
    (pre-idempotency clients); it cannot be deduped. tenant_id=None
    scopes by agent_id alone (the PK), same as a plain heartbeat --
    never a silent no-op (M3)."""
    with connect() as conn:
        if reconnected:
            scope = "agent_id = ?" + (" AND tenant_id = ?" if tenant_id else "")
            scope_params = [agent_id] + ([tenant_id] if tenant_id else [])
            exists = conn.execute(
                f"SELECT 1 FROM agents WHERE {scope}", scope_params
            ).fetchone()
            if not exists:
                return False
            if reconnect_event_id:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS agent_reconnect_events ("
                    "agent_id TEXT NOT NULL, event_id TEXT NOT NULL, "
                    "recorded_at TEXT, PRIMARY KEY (agent_id, event_id))"
                )
                seen = conn.execute(
                    "INSERT OR IGNORE INTO agent_reconnect_events "
                    "(agent_id, event_id, recorded_at) VALUES (?, ?, ?)",
                    (agent_id, reconnect_event_id, last_seen_at),
                )
                if seen.rowcount == 0:
                    # Duplicate retry of an already-counted event:
                    # still a heartbeat, just no second increment.
                    cur = conn.execute(
                        f"UPDATE agents SET last_seen_at = ? WHERE {scope}",
                        [last_seen_at] + scope_params,
                    )
                    conn.commit()
                    return cur.rowcount > 0
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ?, "
                "reconnect_count = reconnect_count + 1, "
                "last_reconnect_at = ?, "
                "last_disconnect_reason = COALESCE(?, last_disconnect_reason), "
                "last_reconnect_event_id = "
                "COALESCE(?, last_reconnect_event_id) "
                f"WHERE {scope}",
                [last_seen_at, last_seen_at, disconnect_reason,
                 reconnect_event_id] + scope_params,
            )
        elif tenant_id is None:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ?",
                (last_seen_at, agent_id),
            )
        else:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? "
                "WHERE agent_id = ? AND tenant_id = ?",
                (last_seen_at, agent_id, tenant_id),
            )
        # Member self-report rides the heartbeat; only fields actually
        # sent change, empty/invalid values never clear a prior report.
        _sets, _params = [], []
        if runtime_location in ("cloud", "local"):
            _sets.append("runtime_location = ?")
            _params.append(runtime_location)
        for _col, _val in (("model_name", model_name),
                           ("model_provider", model_provider)):
            if isinstance(_val, str) and _val.strip():
                _sets.append(f"{_col} = ?")
                _params.append(_val.strip()[:120])
        if _sets and cur.rowcount > 0:
            _scope = "agent_id = ?" + (" AND tenant_id = ?" if tenant_id else "")
            conn.execute(
                f"UPDATE agents SET {', '.join(_sets)} WHERE {_scope}",
                _params + [agent_id] + ([tenant_id] if tenant_id else []),
            )
        conn.commit()
        return cur.rowcount > 0


def set_agent_last_seen(agent_id, last_seen_at, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ?",
                (last_seen_at, agent_id),
            )
        else:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ? AND tenant_id = ?",
                (last_seen_at, agent_id, tenant_id),
            )
        conn.commit()
        return cur.rowcount > 0


_LEDGER_STATUS_EVENT = {
    "working": "claimed", "completed": "delivered", "failed": "failed",
    "cancelled": "cancelled", "submitted": "rework",
}


def _ledger_status_event(conn, *, tenant_id, task_id, from_status, to_status,
                         actor, assignee, reason=None, updated_at=None):
    """One ledger row per hub status move, in the CAS transaction.
    Starting work ACKs the dispatch; a rework (failed -> submitted)
    opens a fresh delivery the assignee must ACK again."""
    event_type = _LEDGER_STATUS_EVENT.get(to_status, to_status)
    insert_ledger_in_txn(
        conn, tenant_id=tenant_id, task_id=task_id, event_type=event_type,
        actor=actor, recipient=assignee,
        detail={"from": from_status, "to": to_status,
                **({"reason": reason} if reason else {})},
        created_at=updated_at)
    if to_status == "working":
        ack_deliveries_for_task_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=assignee,
            kinds=("dispatch", "fleet_dispatch", "fleet_wake"),
            now=updated_at)
    elif to_status == "submitted" and from_status == "failed":
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=assignee, kind="dispatch",
            ref_id=f"{task_id}:rework:{updated_at}", created_at=updated_at)


def set_task_status_atomic(
    task_id, from_status, to_status, updated_at, acting_agent_id=None,
    reason=None,
):
    """CAS status update. Returns True if a row moved.

    #k0v13z (design §2.3): the push must carry the result, so the
    task.status.changed payload gains `reason` (to=failed, when a reason
    was given) and `report_message_id` (to=completed, when the task agent
    has a message). Both are written/read inside THIS CAS transaction:
    failure_reason is set by the same UPDATE (no second connection), and
    a completion records the task agent's own latest message as the
    report with the same subquery complete_task_with_report uses (#cj8ni3),
    so the manual and the session-derived completed paths emit the same
    payload shape. A retry (failed -> submitted) clears the reason and
    counts the attempt in the same UPDATE as well (S1C12 semantics
    unchanged). Fields are omitted, never null placeholders.
    F6r-residual: reason is surrogate-cleaned before the bind, so a
    granted cancel/return cannot fail on the codec and burn its grant.
    """
    reason = clean_surrogates(reason)
    acting_agent_id = clean_surrogates(acting_agent_id)
    task_id = clean_surrogates(task_id)
    from_status = clean_surrogates(from_status)
    to_status = clean_surrogates(to_status)
    updated_at = clean_surrogates(updated_at)
    with connect() as conn:
        if to_status in ("failed", "cancelled"):
            # #qsbm6z: a returned dispatch lands as cancelled with the
            # assignee's reason in failure_reason (same column, same CAS).
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "failure_reason = COALESCE(?, failure_reason) "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, reason, task_id, from_status),
            )
        elif to_status == "completed":
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "report_message_id = (SELECT m.message_id FROM messages m "
                "WHERE m.task_id = tasks.task_id AND m.sender_agent_id = tasks.agent_id "
                "ORDER BY m.rowid DESC LIMIT 1) "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        elif from_status == "failed" and to_status == "submitted":
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "failure_reason = NULL, attempt_count = attempt_count + 1 "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        else:
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        moved = cur.rowcount > 0
        if moved:
            # #yrqyzz: task.status.changed outbox row in the same CAS
            # transaction (legacy issue 2), only when the CAS actually
            # won. #k0v13z: reason / report_message_id are read back from
            # the row this transaction just wrote.
            row = conn.execute(
                "SELECT tenant_id, agent_id, trace_id, failure_reason, "
                "report_message_id FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            from app.messaging import build_envelope

            payload = {
                "task_id": task_id,
                "from": from_status,
                "to": to_status,
                "agent_id": row["agent_id"],
            }
            if to_status in ("failed", "cancelled") and row["failure_reason"] is not None:
                payload["reason"] = row["failure_reason"]
            if to_status == "completed" and row["report_message_id"] is not None:
                payload["report_message_id"] = row["report_message_id"]
            envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id=acting_agent_id or "console",
                recipient_agent_id=row["agent_id"],
                task_id=task_id,
                event_type="task.status.changed",
                payload=payload,
                trace_id=row["trace_id"],
            )
            insert_hub_event(
                conn,
                tenant_id=row["tenant_id"],
                task_id=task_id,
                event_type="task.status.changed",
                envelope=envelope,
            )
            _ledger_status_event(
                conn, tenant_id=row["tenant_id"], task_id=task_id,
                from_status=from_status, to_status=to_status,
                actor=acting_agent_id or "console",
                assignee=row["agent_id"], reason=reason,
                updated_at=updated_at)
        conn.commit()
        if moved:
            _notify_list_view_write(row["tenant_id"])
        return moved


def complete_task_with_report(task_id, agent_id, from_status, updated_at):
    """Complete a task and record its latest message as the report, atomically.

    A single UPDATE statement: the report is the latest message as of the
    moment the status moves, because the subquery runs inside the same
    statement as the CAS. A message landing between a separate SELECT and
    the CAS can no longer be missed (#y8q360 rework, issue 3). Returns
    True if a row moved. No messages yet leaves report_message_id NULL.

    The report is the task agent's own latest message (#cj8ni3): a message
    from anyone else (e.g. a dispatcher note landing after the agent's
    final reply) is not the report, so the subquery filters by
    sender_agent_id.

    #yrqyzz: a normal session end is also a status change, so the same
    transaction writes the task.status.changed outbox row when the UPDATE
    moved a row (D6 -- without this, the most common lifecycle transition
    never reaches subscribers). Sender/recipient are the task's agent
    (the session that just ended belongs to it), matching
    set_task_status_atomic's payload shape.
    """
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tasks SET status = 'completed', "
            "report_message_id = (SELECT message_id FROM messages "
            "WHERE task_id = ? AND sender_agent_id = ? ORDER BY rowid DESC LIMIT 1), "
            "updated_at = ? WHERE task_id = ? AND status = ?",
            (task_id, agent_id, updated_at, task_id, from_status),
        )
        if cur.rowcount > 0:
            row = conn.execute(
                "SELECT tenant_id, trace_id, report_message_id FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            from app.messaging import build_envelope

            payload = {
                "task_id": task_id,
                "from": from_status,
                "to": "completed",
                "agent_id": agent_id,
            }
            # #k0v13z (design §2.3): the report computed by the UPDATE
            # above rides the push; omitted when the agent sent nothing.
            if row["report_message_id"] is not None:
                payload["report_message_id"] = row["report_message_id"]
            envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id=agent_id,
                recipient_agent_id=agent_id,
                task_id=task_id,
                event_type="task.status.changed",
                payload=payload,
                trace_id=row["trace_id"],
            )
            insert_hub_event(
                conn,
                tenant_id=row["tenant_id"],
                task_id=task_id,
                event_type="task.status.changed",
                envelope=envelope,
            )
            _ledger_status_event(
                conn, tenant_id=row["tenant_id"], task_id=task_id,
                from_status=from_status, to_status="completed",
                actor=agent_id, assignee=agent_id, updated_at=updated_at)
        conn.commit()
        if cur.rowcount > 0:
            _notify_list_view_write(row["tenant_id"])
        return cur.rowcount > 0


def set_task_failure_reason(task_id, reason):
    """Record the most recent failure reason for a task."""
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET failure_reason = ? WHERE task_id = ?",
            (reason, task_id),
        )
        conn.commit()


def clear_failure_reason_and_bump_attempts(task_id):
    """Clear the failure reason and count one performed retry."""
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET failure_reason = NULL, attempt_count = attempt_count + 1 WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()

def get_dispatch_task_id(tenant_id, client_idempotency_key, max_age_days=7):
    """#k0v13z (design §2.4): task id a dispatch key maps to in THIS tenant,
    or None. Scoped by tenant first, so another tenant's identical key is
    never found (no existence leak, T08). Rows older than the 7-day window
    count as absent even before the startup purge removes them."""
    cutoff = _iso_days_ago(max_age_days)
    with connect() as conn:
        row = conn.execute(
            "SELECT task_id FROM task_dispatch_keys "
            "WHERE tenant_id = ? AND client_idempotency_key = ? AND created_at >= ?",
            (tenant_id, client_idempotency_key, cutoff),
        ).fetchone()
        return row["task_id"] if row else None


def purge_task_dispatch_keys_older_than(days: int = 7) -> int:
    """#k0v13z: startup sweep of expired dispatch keys. Only deletes key
    rows; the tasks they pointed at are untouched. Returns rows deleted."""
    cutoff = _iso_days_ago(days)
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM task_dispatch_keys WHERE created_at < ?", (cutoff,)
        )
        conn.commit()
        return cur.rowcount


def _insert_message_row(conn, envelope):
    """INSERT one message + its task.message outbox row on an ALREADY-OPEN
    connection (no commit). Shared by insert_message and the atomic
    dispatch path in insert_task, so both write the same row shape.
    Raises sqlite3.IntegrityError on a duplicate idempotency key."""
    # Normalization layer: direct/republish callers bypassing
    # build_envelope still cannot persist a raw surrogate; cleaning
    # in place keeps the caller's returned message renderable.
    envelope.update(clean_surrogates_deep(envelope))
    conn.execute(
        "INSERT INTO messages (idempotency_key, message_id, event_id, task_id, tenant_id, sender_agent_id, recipient_agent_id, event_type, payload, created_at, context_id, correlation_id, trace_id, protocol, protocol_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            envelope["idempotency_key"],
            envelope["message_id"],
            envelope["event_id"],
            envelope["task_id"],
            envelope["tenant_id"],
            envelope["sender_agent_id"],
            envelope["recipient_agent_id"],
            envelope["event_type"],
            json.dumps(envelope["payload"]),
            envelope["created_at"],
            envelope.get("context_id"),
            envelope.get("correlation_id"),
            envelope.get("trace_id"),
            envelope.get("protocol"),
            envelope.get("protocol_version"),
        ),
    )
    # #yrqyzz: task.message outbox row, same transaction, only on
    # the newly-stored branch (legacy issue 2; design §1.4/§2.4 --
    # stored=False duplicates must never produce a second event).
    insert_hub_event(
        conn,
        tenant_id=envelope["tenant_id"],
        task_id=envelope["task_id"],
        event_type="task.message",
        envelope=envelope,
    )


def insert_task(
    task_id, tenant_id, agent_id, title, status, created_at, updated_at,
    created_by_agent_id=None, trace_id=None, task_class="REQUIRED",
    group_id=None, relayed_from_task_id=None,
    dispatch_key=None, body_envelope=None, level="normal",
    acceptance_criteria="", parent_task_id=None, dispatch_depth=0,
    project_id=None,
):
    """Insert a task and its task.created outbox row in one transaction.

    #k0v13z (whitepaper v1.1 §7.3, design §2.2/§2.4): atomic dispatch.
    When dispatch_key is given, the (tenant_id, dispatch_key) row is
    written FIRST in the same transaction; if the key is already taken by
    a live row, nothing is written and the existing task id is returned
    with stored=False (a retried dispatch, not a new one). When
    body_envelope is given, the task body message and its task.message
    outbox row are written in the same transaction, after task.created,
    so subscribers see created before message. All rows land or none do.

    Returns (task_id, stored). Existing callers ignore the return value.
    """
    with connect() as conn:
        if dispatch_key is not None:
            # An expired row for this key is a new dispatch (7-day window).
            conn.execute(
                "DELETE FROM task_dispatch_keys WHERE tenant_id = ? "
                "AND client_idempotency_key = ? AND created_at < ?",
                (tenant_id, dispatch_key, _iso_days_ago(7)),
            )
            try:
                conn.execute(
                    "INSERT INTO task_dispatch_keys (client_idempotency_key, tenant_id, task_id, created_at) VALUES (?,?,?,?)",
                    (dispatch_key, tenant_id, task_id, created_at),
                )
            except sqlite3.IntegrityError:
                # Lost a race with a concurrent retry of the same dispatch.
                conn.rollback()
                row = conn.execute(
                    "SELECT task_id FROM task_dispatch_keys "
                    "WHERE tenant_id = ? AND client_idempotency_key = ?",
                    (tenant_id, dispatch_key),
                ).fetchone()
                return row["task_id"], False
        conn.execute(
            "INSERT INTO tasks (task_id, tenant_id, agent_id, title, status, created_at, updated_at, created_by_agent_id, trace_id, task_class, group_id, relayed_from_task_id, acceptance_criteria, parent_task_id, dispatch_depth, project_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, tenant_id, agent_id, title, status, created_at, updated_at,
             created_by_agent_id, trace_id, task_class, group_id,
             relayed_from_task_id, acceptance_criteria or "",
             parent_task_id, int(dispatch_depth or 0), project_id),
        )
        # #yrqyzz: task.created in the same transaction as the INSERT
        # (design §1.4; legacy issue 2). Sender = created_by_agent_id when
        # given, else "console" (legacy issue 3; covers operator/tenant-key
        # creation and the un-created-by-agent batch/root-task case).
        from app.messaging import build_envelope

        created_envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id=created_by_agent_id or "console",
            recipient_agent_id=agent_id,
            task_id=task_id,
            event_type="task.created",
            payload={
                "task_id": task_id,
                "agent_id": agent_id,
                "title": title,
                "relayed_from_task_id": relayed_from_task_id,
            },
            trace_id=trace_id,
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="task.created", envelope=created_envelope,
        )
        # #yrqyzz: task.relayed rides the SAME transaction/connection when
        # this task was created by a relay (legacy issue 2 ruling: "共用
        # insert_task 那一次事务", not a second write from the route).
        if relayed_from_task_id is not None:
            relayed_envelope = build_envelope(
                tenant_id=tenant_id,
                sender_agent_id=created_by_agent_id or "console",
                recipient_agent_id=agent_id,
                task_id=relayed_from_task_id,
                event_type="task.relayed",
                payload={
                    "relayed_from": relayed_from_task_id,
                    "new_task_id": task_id,
                    "new_agent_id": agent_id,
                },
                trace_id=trace_id,
            )
            insert_hub_event(
                conn, tenant_id=tenant_id, task_id=relayed_from_task_id,
                event_type="task.relayed", envelope=relayed_envelope,
            )
        # Realtime step 1: dispatch lands in the task ledger and opens a
        # pending delivery the assignee must ACK, same transaction.
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="dispatched",
            actor=created_by_agent_id or "console", recipient=agent_id,
            detail={"title": title, "relayed_from_task_id": relayed_from_task_id,
                    "level": normalize_level(level)},
            idempotency_key=f"dispatch:{tenant_id}:{task_id}",
            created_at=created_at)
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=agent_id, kind="dispatch", ref_id=task_id,
            created_at=created_at, level=level)
        # #k0v13z: the task body rides the same transaction (design §2.2).
        if body_envelope is not None:
            _insert_message_row_via_package(conn, body_envelope)
        conn.commit()
        return task_id, True


def get_task(task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    return clean_surrogates_deep(dict(row)) if row else None


def set_task_status(task_id, status, updated_at):
    with connect() as conn:
        row = conn.execute(
            "SELECT tenant_id FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        cur = conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
            (status, updated_at, task_id),
        )
        conn.commit()
        if cur.rowcount > 0 and row is not None:
            _notify_list_view_write(row["tenant_id"])


def set_task_archived(task_id, archived_at):
    """#wff3cu: archive/unarchive. archived_at=None restores."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tasks SET archived_at = ? WHERE task_id = ?",
            (archived_at, task_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_task(task_id):
    """#wff3cu: hard-delete a task and its messages/deliveries/reads.
    The audit log keeps the record; returns False when absent."""
    with connect() as conn:
        row = conn.execute(
            "SELECT tenant_id FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        cur = conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))
        if cur.rowcount == 0:
            conn.rollback()
            return False
        for table in ("messages", "deliveries", "message_reads",
                      "task_dispatch_keys", "group_chat_tasks"):
            cols = {r[1] for r in conn.execute(
                f"PRAGMA table_info({table})").fetchall()}
            if "task_id" in cols:
                conn.execute(
                    f"DELETE FROM {table} WHERE task_id = ?", (task_id,))
        conn.commit()
        if row is not None:
            _notify_list_view_write(row["tenant_id"])
        return True


TERMINAL_TASK_STATUSES = ("completed", "failed", "cancelled")


def update_task_fields(tenant_id, task_id, fields):
    """Edit a non-terminal, unarchived task (tenant-scoped). Fixed
    column allowlist; CAS on archived/terminal so a concurrent
    finish cannot be overwritten. The body is a task.body message,
    appended by the caller, never a column.
    Returns (task, None) or (None, 'not_found'|'terminal')."""
    allowed = {"title", "acceptance_criteria", "agent_id"}
    changes = {k: v for k, v in fields.items() if k in allowed}
    if not changes:
        return None, "not_found"
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (task_id, tenant_id)).fetchone()
        if row is None:
            return None, "not_found"
        if row["archived_at"] or \
                str(row["status"]).lower() in TERMINAL_TASK_STATUSES:
            return None, "terminal"
        sets = ", ".join(f"{k} = ?" for k in changes)
        cur = conn.execute(
            f"UPDATE tasks SET {sets}, updated_at = ?"
            " WHERE task_id = ? AND tenant_id = ?"
            " AND archived_at IS NULL"
            " AND LOWER(status) NOT IN"
            " ('completed','failed','cancelled')",
            tuple(changes.values()) + (now_iso(), task_id, tenant_id))
        moved = cur.rowcount
        conn.commit()
        if moved:
            _notify_list_view_write(tenant_id)
    if not moved:
        return None, "terminal"
    return get_task(task_id), None

def reassign_task(tenant_id, task_id, new_agent_id, *, actor="",
                  reason="", level="normal"):
    """Move a non-terminal task to another agent in the same
    transaction: agent_id flips, status resets to submitted (the new
    assignee has not started), a 'reassigned' ledger row and a fresh
    dispatch delivery for the new assignee land together.
    Returns (task, previous_agent_id) or (None, 'not_found'|
    'terminal'|'same_agent')."""
    now = now_iso()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (task_id, tenant_id)).fetchone()
        if row is None:
            return None, "not_found"
        if str(row["status"]).lower() in TERMINAL_TASK_STATUSES:
            return None, "terminal"
        previous = row["agent_id"]
        if previous == new_agent_id:
            return None, "same_agent"
        cur = conn.execute(
            "UPDATE tasks SET agent_id = ?, status = 'submitted', "
            "updated_at = ? WHERE task_id = ? AND tenant_id = ? "
            "AND LOWER(status) NOT IN ('completed','failed','cancelled')",
            (new_agent_id, now, task_id, tenant_id))
        if cur.rowcount == 0:
            conn.rollback()
            return None, "terminal"
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="reassigned", actor=actor or "console",
            recipient=new_agent_id,
            detail={"from_agent_id": previous,
                    "to_agent_id": new_agent_id,
                    "reason": reason or ""},
            created_at=now)
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=new_agent_id, kind="dispatch",
            ref_id=f"{task_id}:reassign:{now}", created_at=now,
            level=level, sender_agent_id=actor or "console")
        conn.commit()
        _notify_list_view_write(tenant_id)
    return get_task(task_id), previous


def _encode_task_cursor(created_at, rowid):
    raw = json.dumps([created_at, int(rowid)], separators=(",", ":")).encode()
    return "v1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _resolve_task_cursor(conn, tenant_id, cursor):
    """Composite (created_at,rowid) cursor: carries its sort keys, so
    deleting the cursor row cannot silently truncate paging (B3/B4).
    Legacy bare task_id resolves tenant-scoped; unknown/garbage raises
    ValueError (API maps to 422, truncation stays visible)."""
    if isinstance(cursor, str) and cursor.startswith("v1."):
        try:
            raw = base64.urlsafe_b64decode(cursor[3:] + "=" * (-len(cursor[3:]) % 4))
            created_at, rowid = json.loads(raw)
            if not isinstance(created_at, str) or not isinstance(rowid, int) \
                    or not -(2**63) <= rowid < 2**63:
                raise ValueError
            return created_at, rowid
        except Exception:
            raise ValueError("invalid cursor") from None
    if tenant_id:
        row = conn.execute(
            "SELECT created_at, rowid FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (cursor, tenant_id)).fetchone()
    else:
        row = conn.execute(
            "SELECT created_at, rowid FROM tasks WHERE task_id = ?",
            (cursor,)).fetchone()
    if row is None:
        raise ValueError("invalid cursor")
    return row["created_at"], row["rowid"]


def _task_filter(tenant_id, group_id, participant_agent_id, project_id,
                 before_task_id, conn, query=None, statuses=None):
    conditions, params = [], []
    if statuses:
        marks = ", ".join("?" for _ in statuses)
        conditions.append(f"status IN ({marks})")
        params.extend(statuses)
    if tenant_id:
        conditions.append("tenant_id = ?"); params.append(tenant_id)
    if group_id is not None:
        conditions.append("group_id = ?"); params.append(group_id)
    if project_id is not None:
        conditions.append("project_id = ?"); params.append(project_id)
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("tasks"))
        params.extend([participant_agent_id] * 6)
    if query:
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append("(title LIKE ? ESCAPE '\\' OR acceptance_criteria LIKE ? ESCAPE '\\' OR agent_id LIKE ? ESCAPE '\\')")
        params.extend([like] * 3)
    if before_task_id is not None:
        created_at, rowid = _resolve_task_cursor(conn, tenant_id, before_task_id)
        conditions.append("(created_at < ? OR (created_at = ? AND rowid < ?))")
        params.extend([created_at, created_at, rowid])
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    return where, params


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


_TZ_COMPACT = re.compile(r"([+-]\d{2})(\d{2})$")
_TZ_HOUR = re.compile(r"([+-]\d{2})$")


def _iso_epoch_us(value):
    """Exact integer epoch microseconds for a stored ISO timestamp.

    Same normalization caliber as traffic._parse_instant_us (B3):
    surrounding whitespace, space separator, z/Z, +HHMM and +HH
    offsets parse by instant; naive reads as UTC. Unparseable
    -> None (row excluded from incremental pages, as before).
    Integer microseconds: float julianday() quantizes ~40us-1ms
    and cannot parse +HHMM/+HH/space-padded forms at all (NULL),
    which silently dropped rows (B2/B3 root family).
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1:] in ("z", "Z"):
        text = text[:-1] + "+00:00"
    elif len(text) > 10:
        text = _TZ_COMPACT.sub(r"\1:\2", text)
        text = _TZ_HOUR.sub(r"\1:00", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    delta = parsed.astimezone(timezone.utc) - _EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 \
        + delta.microseconds


# B4: epoch-microsecond value computed in SQL (see list_tasks)
# so incremental pages are bounded by LIMIT in the database,
# never fetched whole into Python. SQL caliber mirrors
# _iso_epoch_us: trim, z/Z, +HHMM, +HH normalization, then
# strftime('%s') seconds (tz-aware, naive=UTC) plus exact
# fractional microseconds. Unparseable -> NULL -> excluded.
_EPOCH_US_NORM_SQL = """
CASE
  WHEN substr(trim(updated_at), -1) IN ('z', 'Z')
    THEN substr(trim(updated_at), 1,
                length(trim(updated_at)) - 1) || '+00:00'
  WHEN length(trim(updated_at)) > 10
       AND trim(updated_at) GLOB '*[+-][0-9][0-9][0-9][0-9]'
    THEN substr(trim(updated_at), 1,
                length(trim(updated_at)) - 2) || ':' ||
         substr(trim(updated_at), -2)
  WHEN length(trim(updated_at)) > 10
       AND trim(updated_at) GLOB '*[+-][0-9][0-9]'
    THEN trim(updated_at) || ':00'
  ELSE trim(updated_at)
END
"""
_EPOCH_US_SQL = """
CASE WHEN strftime('%s', _norm) IS NULL THEN NULL ELSE
  CAST(strftime('%s', _norm) AS INTEGER) * 1000000 +
  CASE WHEN instr(_norm, '.') = 0 THEN 0 ELSE
    CAST(substr(_frac, 1, _digits) AS INTEGER) *
    CASE _digits WHEN 0 THEN 0 WHEN 1 THEN 100000
      WHEN 2 THEN 10000 WHEN 3 THEN 1000 WHEN 4 THEN 100
      WHEN 5 THEN 10 ELSE 1 END
  END
END
"""
_EPOCH_US_DIGITS_SQL = """
CASE
  WHEN substr(_frac, 1, 1) NOT GLOB '[0-9]' THEN 0
  WHEN substr(_frac, 2, 1) NOT GLOB '[0-9]' THEN 1
  WHEN substr(_frac, 3, 1) NOT GLOB '[0-9]' THEN 2
  WHEN substr(_frac, 4, 1) NOT GLOB '[0-9]' THEN 3
  WHEN substr(_frac, 5, 1) NOT GLOB '[0-9]' THEN 4
  WHEN substr(_frac, 6, 1) NOT GLOB '[0-9]' THEN 5
  ELSE 6
END
"""


def list_tasks(tenant_id=None, group_id=None, participant_agent_id=None, project_id=None, limit=200, before_task_id=None, with_cursor=False, updated_after=None, query=None, statuses=None):
    with connect() as conn:
        where, params = _task_filter(tenant_id, group_id, participant_agent_id,
                                     project_id, before_task_id, conn, query=query,
                                     statuses=statuses)
        if updated_after is not None:
            # #jty691 M2/B2/B4: (epoch_us, task_id) composite,
            # ascending; same-instant rows neither dropped nor
            # repeated, microsecond differences included. The
            # exact integer comparison, sort and LIMIT all run
            # in SQL: Python receives at most lim rows however
            # old the cursor is (no unbounded fetchall).
            first = updated_after[0]
            cursor_us = first if isinstance(first, int) \
                and not isinstance(first, bool) \
                else _iso_epoch_us(first)
            if cursor_us is None:
                raise ValueError("invalid updated_after cursor")
            lim = max(1, min(int(limit or 50), 1000))
            # Nested selects build _norm -> _frac -> _digits ->
            # _epoch_us in SQL; final LIMIT bounds rows fetched.
            sql = (
                "SELECT * FROM ("
                "SELECT *, "
                f"({_EPOCH_US_SQL}) AS _epoch_us FROM ("
                "SELECT *, "
                f"({_EPOCH_US_DIGITS_SQL}) AS _digits FROM ("
                "SELECT *, "
                "substr(_norm, instr(_norm, '.') + 1) AS _frac "
                "FROM ("
                "SELECT *, rowid AS _rowid, "
                f"({_EPOCH_US_NORM_SQL}) AS _norm "
                f"FROM tasks{where})))) "
                "WHERE _epoch_us IS NOT NULL AND "
                "(_epoch_us > ? OR "
                "(_epoch_us = ? AND task_id > ?)) "
                "ORDER BY _epoch_us, task_id LIMIT ?")
            rows = conn.execute(
                sql,
                tuple(params) + (cursor_us, cursor_us,
                                 updated_after[1], lim)).fetchall()
        elif limit is None:
            rows = conn.execute(
                f"SELECT *, rowid AS _rowid FROM tasks{where} ORDER BY created_at, rowid",
                tuple(params)).fetchall()
        else:
            limit = max(1, min(int(limit), 1000))
            rows = conn.execute(
                f"SELECT * FROM (SELECT *, rowid AS _rowid FROM tasks{where} "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?) "
                "ORDER BY created_at, _rowid",
                tuple(params) + (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        rowid = d.pop("_rowid", None)
        for _helper in ("_norm", "_frac", "_digits", "_epoch_us"):
            d.pop(_helper, None)
        if with_cursor:
            d["_cursor"] = _encode_task_cursor(d.get("created_at"), rowid)
        out.append(clean_surrogates_deep(d))
    return out


def count_tasks_filtered(tenant_id=None, group_id=None,
                         participant_agent_id=None, project_id=None,
                         before_task_id=None, query=None):
    """Total for GET /tasks contract; before cursor counts remaining."""
    with connect() as conn:
        where, params = _task_filter(tenant_id, group_id, participant_agent_id,
                                     project_id, before_task_id, conn, query=query)
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM tasks{where}", tuple(params)).fetchone()
    return int(row["n"])

def count_active_tasks(tenant_id=None, participant_agent_id=None):
    """Badge count without shipping the task list (latency fix).

    Same visibility口径 as list_tasks: tenant scope, plus the
    participant clause for agent credentials. Counts the whole
    table (list_tasks is capped at the most recent 200, so the
    old client-side badge undercounted beyond that). Active =
    unarchived submitted/working, matching the app badge.
    """
    conditions = ["archived_at IS NULL",
                  "status IN ('submitted', 'working')"]
    params = []
    if tenant_id:
        conditions.append("tenant_id = ?")
        params.append(tenant_id)
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("tasks"))
        params.extend([participant_agent_id] * 6)
    where = " WHERE " + " AND ".join(conditions)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT status, COUNT(*) AS count FROM tasks{where} "
            "GROUP BY status",
            tuple(params),
        ).fetchall()
    counts = {r["status"]: r["count"] for r in rows}
    return {
        "active": counts.get("submitted", 0) + counts.get("working", 0),
        "submitted": counts.get("submitted", 0),
        "working": counts.get("working", 0),
    }
