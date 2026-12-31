"""Approval storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/
insert_hub_event stay in the package __init__ and are resolved lazily
so monkeypatching storage.<name> still takes effect.
"""


def connect():
    from app.storage import connect as _connect
    return _connect()


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _insert_hub_event
    return _insert_hub_event(*args, **kwargs)


def insert_approval(approval_id, tenant_id, operation, target, requested_by, reason, status, created_at,
                    reviewer_agent_id=None):
    with connect() as conn:
        insert_approval_in_txn(
            conn, approval_id, tenant_id, operation, target, requested_by, reason,
            status, created_at, reviewer_agent_id=reviewer_agent_id,
        )
        conn.commit()


def insert_approval_in_txn(conn, approval_id, tenant_id, operation, target, requested_by,
                           reason, status, created_at, reviewer_agent_id=None):
    """insert_approval on an ALREADY-OPEN connection (no commit): the P0
    action-card path writes the approval in the same transaction as the
    board write that created the card, so a card can never exist without
    its approval (or the other way round)."""
    conn.execute(
        "INSERT INTO approvals (approval_id, tenant_id, operation, target, requested_by, reason, status, created_at, reviewer_agent_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (approval_id, tenant_id, operation, target, requested_by, reason, status, created_at,
         reviewer_agent_id),
    )
    # #yrqyzz: approval.requested, same transaction (legacy issue 2).
    # task_id per legacy issue 7: `target` when it resolves to a real
    # task in this tenant, else approval_id itself (never blank).
    # The lookup is tenant-scoped on this same connection (Codex P2,
    # PR #49): an unscoped get_task() would resolve another tenant's
    # task ID and leak its existence into this tenant's stream.
    # recipient is "console" (tenant-level event, no assignee agent).
    from app.messaging import build_envelope

    target_row = conn.execute(
        "SELECT 1 FROM tasks WHERE task_id = ? AND tenant_id = ?",
        (target, tenant_id),
    ).fetchone()
    resolved_task_id = target if target_row else approval_id
    approval_envelope = build_envelope(
        tenant_id=tenant_id,
        sender_agent_id=requested_by,
        recipient_agent_id="console",
        task_id=resolved_task_id,
        event_type="approval.requested",
        payload={
            "approval_id": approval_id,
            "operation": operation,
            "target": target,
            "requested_by": requested_by,
        },
    )
    insert_hub_event(
        conn, tenant_id=tenant_id, task_id=resolved_task_id,
        event_type="approval.requested", envelope=approval_envelope,
    )


def get_approval(approval_id, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id=? AND tenant_id=?",
                (approval_id, tenant_id),
            ).fetchone()
        return dict(row) if row else None


def list_approvals(tenant_id=None, status=None, limit=None, offset=0):
    with connect() as conn:
        where, params = [], []
        if tenant_id is not None:
            where.append("tenant_id=?")
            params.append(tenant_id)
        if status is not None:
            where.append("status=?")
            params.append(status)
        sql = "SELECT * FROM approvals"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if limit is not None:
            sql += " ORDER BY created_at DESC, approval_id DESC LIMIT ? OFFSET ?"
            params += [int(limit), int(offset or 0)]
        else:
            sql += " ORDER BY created_at, approval_id"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def approval_counts(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM approvals "
            "WHERE tenant_id=? GROUP BY status",
            (tenant_id,),
        ).fetchall()
        return {r["status"]: r["count"] for r in rows}


def insert_approval_grant(grant_id, tenant_id, requested_by, operation,
                          created_by, created_at):
    """Create a standing "always allow" grant. INSERT OR IGNORE keeps the
    UNIQUE(tenant_id, requested_by, operation) constraint from raising;
    the existing row wins and is returned."""
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO approval_grants "
            "(grant_id, tenant_id, requested_by, operation, created_by, "
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (grant_id, tenant_id, requested_by, operation, created_by,
             created_at))
    return get_approval_grant(tenant_id, requested_by, operation)


def list_approval_grants(tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM approval_grants WHERE tenant_id = ? "
            "ORDER BY created_at",
            (tenant_id,)).fetchall()
        return [dict(r) for r in rows]


def get_approval_grant(tenant_id, requested_by, operation):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM approval_grants WHERE tenant_id = ? "
            "AND requested_by = ? AND operation = ?",
            (tenant_id, requested_by, operation)).fetchone()
        return dict(row) if row is not None else None


def delete_approval_grant(grant_id, tenant_id):
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM approval_grants WHERE grant_id = ? "
            "AND tenant_id = ?",
            (grant_id, tenant_id))
        return cur.rowcount > 0


# --- Audit S3 perms storage -------------------------------------------
# Lifecycle transitions are CAS on the expected current status so a
# revoke/withdraw/expire racing a decision can never resurrect or
# double-decide a row. Callers (app.approvals) own policy checks.

def transition_approval_status(approval_id, tenant_id, from_statuses,
                               to_status, updated_at, extra=None):
    """CAS status move; extra is a {column: value} dict from a fixed
    caller-side whitelist (never request keys). Returns row or None."""
    allowed = {"decision_reason", "decided_by", "decided_at",
               "assigned_to", "expires_at",
               "last_reminded_at", "reminder_count"}
    sets = ["status=?", "updated_at=?"]
    params = [to_status, updated_at]
    for col, val in (extra or {}).items():
        if col not in allowed:
            raise ValueError(f"bad approval column {col}")
        sets.append(f"{col}=?")
        params.append(val)
    marks = ",".join("?" for _ in from_statuses)
    params += [approval_id, tenant_id, *from_statuses]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE approvals SET {', '.join(sets)} "
            f"WHERE approval_id=? AND tenant_id=? AND status IN ({marks})",
            params)
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_approval(approval_id, tenant_id=tenant_id)


def update_approval_fields(approval_id, tenant_id, updated_at, extra):
    """Non-status field update (reassign/remind) on a live row."""
    allowed = {"assigned_to", "expires_at",
               "last_reminded_at", "reminder_count", "reviewer_agent_id"}
    sets, params = ["updated_at=?"], [updated_at]
    for col, val in (extra or {}).items():
        if col not in allowed:
            raise ValueError(f"bad approval column {col}")
        sets.append(f"{col}=?")
        params.append(val)
    params += [approval_id, tenant_id]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE approvals SET {', '.join(sets)} "
            "WHERE approval_id=? AND tenant_id=?", params)
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_approval(approval_id, tenant_id=tenant_id)


def expire_pending_approvals(tenant_id, now_iso_str):
    """pending/needs_info past expires_at -> expired. Returns ids."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "UPDATE approvals SET status='expired', updated_at=? "
            "WHERE tenant_id=? AND status IN ('pending','needs_info') "
            "AND expires_at IS NOT NULL AND expires_at<=? "
            "RETURNING approval_id",
            (now_iso_str, tenant_id, now_iso_str)).fetchall()
        conn.commit()
        return [r["approval_id"] for r in rows]


def search_approvals(tenant_id, q="", status=None, operation=None,
                     requested_by=None, created_from=None, created_to=None,
                     limit=200, offset=0):
    where, params = ["tenant_id=?"], [tenant_id]
    if status:
        where.append("status=?"); params.append(status)
    if operation:
        where.append("operation=?"); params.append(operation)
    if requested_by:
        where.append("requested_by=?"); params.append(requested_by)
    if created_from:
        where.append("created_at>=?"); params.append(created_from)
    if created_to:
        where.append("created_at<=?"); params.append(created_to)
    if q:
        like = "%" + q.replace("%", "").replace("_", "") + "%"
        where.append("(approval_id LIKE ? OR operation LIKE ? OR "
                     "target LIKE ? OR requested_by LIKE ? OR "
                     "reason LIKE ? OR decision_reason LIKE ?)")
        params += [like] * 6
    sql = ("SELECT * FROM approvals WHERE " + " AND ".join(where) +
           " ORDER BY created_at DESC, approval_id DESC LIMIT ? OFFSET ?")
    params += [int(limit), int(offset or 0)]
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def insert_approval_comment(comment_id, approval_id, tenant_id, author,
                            kind, body, created_at):
    with connect() as conn:
        conn.execute(
            "INSERT INTO approval_comments (comment_id, approval_id, "
            "tenant_id, author, kind, body, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (comment_id, approval_id, tenant_id, author, kind, body,
             created_at))
        conn.commit()
    return {"comment_id": comment_id, "approval_id": approval_id,
            "tenant_id": tenant_id, "author": author, "kind": kind,
            "body": body, "created_at": created_at}


def list_approval_comments(approval_id, tenant_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM approval_comments WHERE approval_id=? "
            "AND tenant_id=? ORDER BY created_at, comment_id",
            (approval_id, tenant_id)).fetchall()
        return [dict(r) for r in rows]


def get_approval_grant_by_id(grant_id, tenant_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM approval_grants WHERE grant_id=? AND tenant_id=?",
            (grant_id, tenant_id)).fetchone()
        return dict(row) if row is not None else None


def update_approval_grant(grant_id, tenant_id, updated_at, extra):
    allowed = {"expires_at", "target_scope", "max_uses", "paused",
               "requested_by", "operation"}
    sets, params = ["updated_at=?"], [updated_at]
    for col, val in (extra or {}).items():
        if col not in allowed:
            raise ValueError(f"bad grant column {col}")
        sets.append(f"{col}=?")
        params.append(val)
    params += [grant_id, tenant_id]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE approval_grants SET {', '.join(sets)} "
            "WHERE grant_id=? AND tenant_id=?", params)
        conn.commit()
        if cur.rowcount == 0:
            return None
    return get_approval_grant_by_id(grant_id, tenant_id)


def consume_standing_grant_use(grant_id, tenant_id, now_iso_str):
    """Atomically spend one use: only while unpaused, unexpired and
    under max_uses (NULL max = unlimited). Returns True when spent."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approval_grants SET used_count=used_count+1, "
            "updated_at=? WHERE grant_id=? AND tenant_id=? AND paused=0 "
            "AND (expires_at IS NULL OR expires_at>?) "
            "AND (max_uses IS NULL OR used_count<max_uses)",
            (now_iso_str, grant_id, tenant_id, now_iso_str))
        conn.commit()
        return cur.rowcount > 0


def list_agent_key_scopes(tenant_id, agent_id):
    """Non-revoked issued-key scope sets for one agent (raw JSON text
    or None for legacy keys)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT scopes, created_at FROM issued_agent_keys "
            "WHERE tenant_id=? AND agent_id=? AND revoked_at IS NULL "
            "ORDER BY created_at DESC", (tenant_id, agent_id)).fetchall()
        return [dict(r) for r in rows]


def update_agent_key_scopes(tenant_id, agent_id, scopes_json):
    """Rewrite scopes on every live key of the agent; returns count.
    Takes effect on the next request (identity reads the row)."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE issued_agent_keys SET scopes=? WHERE tenant_id=? "
            "AND agent_id=? AND revoked_at IS NULL",
            (scopes_json, tenant_id, agent_id))
        conn.commit()
        return cur.rowcount


def _bulk_decide_pending_approvals(operations, status, decided_by,
                                   decided_at, tenant_id=None):
    """Bulk-decide pending approvals for exactly these operations.
    Original reason text is kept; only status/decision fields move.
    Returns the decided rows (dicts). tenant_id=None spans tenants
    (startup void only); the one-click approve path always scopes.

    Audit parity with set_approval_decision (wuse B1, PR #354): every
    decided row emits an approval.decided hub event in the same
    transaction, same envelope shape, so the bulk decision leaves the
    same audit trail (and console refresh signal) as deciding each
    row one by one. Idempotent: a second run matches no pending
    rows and emits no events.

    Correspondence (wuse B1-R2): BEGIN IMMEDIATE takes the write lock
    before any read, so no concurrent grant/insert can swap rows
    between selection and update; and the UPDATE ... RETURNING set
    -- the rows this statement actually decided -- is the only set
    events are emitted for. Event set == decided set by construction,
    not by a rowcount assert (a count-preserving swap defeats one).
    """
    if status not in ("granted", "denied"):
        raise ValueError("bulk decision status must be granted/denied")
    ops = [o for o in operations if isinstance(o, str) and o]
    if not ops:
        return []
    marks = ",".join("?" for _ in ops)
    tenant_clause = " AND tenant_id=?" if tenant_id is not None else ""
    params = [status, decided_by, decided_at]
    if tenant_id is not None:
        params.append(tenant_id)
    params.extend(ops)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "UPDATE approvals SET status=?, decided_by=?, "
            "decided_at=? WHERE status='pending'"
            f"{tenant_clause} AND operation IN ({marks}) "
            "RETURNING approval_id, tenant_id, operation, target, "
            "requested_by, reason",
            params,
        ).fetchall()
        if not rows:
            conn.commit()
            return []
        from app.messaging import build_envelope

        for row in rows:
            # Tenant-scoped target resolution, same as
            # set_approval_decision: only a task of the row's own
            # tenant may be the envelope task_id.
            target_row = conn.execute(
                "SELECT 1 FROM tasks WHERE task_id = ? AND tenant_id = ?",
                (row["target"], row["tenant_id"]),
            ).fetchone()
            resolved_task_id = (
                row["target"] if target_row else row["approval_id"]
            )
            envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id=decided_by,
                recipient_agent_id="console",
                task_id=resolved_task_id,
                event_type="approval.decided",
                payload={
                    "approval_id": row["approval_id"],
                    "decision": status,
                    "reason": row["reason"],
                    "decided_by": decided_by,
                },
            )
            insert_hub_event(
                conn, tenant_id=row["tenant_id"],
                task_id=resolved_task_id,
                event_type="approval.decided", envelope=envelope,
            )
        conn.commit()
        return [dict(row) for row in rows]


def void_pending_approvals(operations, decided_by, decided_at):
    """Bulk-deny (startup internal-messaging void); returns count."""
    return len(_bulk_decide_pending_approvals(
        operations, "denied", decided_by, decided_at))


def bulk_grant_pending_approvals(tenant_id, operations, decided_by,
                                 decided_at):
    """One-click routine approve: grant this tenant's pending rows
    for exactly these operations; returns the granted rows."""
    return _bulk_decide_pending_approvals(
        operations, "granted", decided_by, decided_at,
        tenant_id=tenant_id)


def set_approval_decision(approval_id, status, decided_by, decided_at, reason, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            cur = conn.execute(
                "UPDATE approvals SET status=?, decided_by=?, decided_at=?, decision_reason=?, updated_at=? WHERE approval_id=? AND status IN ('pending','needs_info')",
                (status, decided_by, decided_at, reason, decided_at, approval_id),
            )
        else:
            cur = conn.execute(
                "UPDATE approvals SET status=?, decided_by=?, decided_at=?, decision_reason=?, updated_at=? WHERE approval_id=? AND tenant_id=? AND status IN ('pending','needs_info')",
                (status, decided_by, decided_at, reason, decided_at, approval_id, tenant_id),
            )
        if cur.rowcount > 0:
            # #yrqyzz: approval.decided, same transaction, only when the
            # UPDATE actually matched a row (legacy issue 2). Need the
            # approval's own tenant_id/operation/target for the envelope
            # when the caller didn't pass tenant_id (operator path); read
            # them back inside this same block/connection.
            row = conn.execute(
                "SELECT tenant_id, operation, target FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            from app.messaging import build_envelope

            decided_tenant_id = tenant_id or row["tenant_id"]
            # Tenant-scoped target resolution on this same connection
            # (Codex P2, PR #49 -- see insert_approval): an unscoped
            # get_task() would resolve another tenant's task ID.
            decided_target_row = conn.execute(
                "SELECT 1 FROM tasks WHERE task_id = ? AND tenant_id = ?",
                (row["target"], decided_tenant_id),
            ).fetchone()
            resolved_task_id = (
                row["target"] if decided_target_row else approval_id
            )
            decided_envelope = build_envelope(
                tenant_id=decided_tenant_id,
                sender_agent_id=decided_by,
                recipient_agent_id="console",
                task_id=resolved_task_id,
                event_type="approval.decided",
                payload={
                    "approval_id": approval_id,
                    "decision": "granted" if status == "granted" else "denied",
                    "reason": reason,
                    "decided_by": decided_by,
                },
            )
            insert_hub_event(
                conn, tenant_id=decided_tenant_id, task_id=resolved_task_id,
                event_type="approval.decided", envelope=decided_envelope,
            )
        conn.commit()
        return cur.rowcount > 0


def consume_approval(approval_id):
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET used=1 WHERE approval_id=? AND status='granted' AND used=0",
            (approval_id,),
        )
        conn.commit()
        return cur.rowcount > 0


def unconsume_approval(approval_id):
    """Refund one consumed approval (handler failed after the policy
    gate consumed it). CAS on used=1 so only the holder's own consume
    can be given back, exactly once."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE approvals SET used=0 WHERE approval_id=? AND status='granted' AND used=1",
            (approval_id,),
        )
        conn.commit()
        return cur.rowcount > 0
