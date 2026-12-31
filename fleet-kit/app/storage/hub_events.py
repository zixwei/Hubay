"""Hub event outbox storage (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/now_iso stay
in the package __init__ and are resolved lazily so monkeypatching
storage.<name> still takes effect.
"""
import json

from app.messaging import clean_surrogates, clean_surrogates_deep


def connect():
    from app.storage import connect as _connect
    return _connect()


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


def insert_hub_event(conn, *, tenant_id, task_id, event_type, envelope) -> int:
    """Write one outbox row using an ALREADY-OPEN connection/transaction
    (does not call connect() or commit() itself) -- the caller's own
    `with connect() as conn:` block owns the commit, so this row lands in
    the exact same SQLite transaction as the business write that caused
    it (design §1.4; legacy issue 2). Returns the new tenant_seq.

    idempotency_key reuses envelope["idempotency_key"] as the outbox
    dedup key too: the same UNIQUE constraint that keeps `messages` from
    double-inserting on a retried delivery keeps hub_events from
    double-inserting an event for the same underlying message/transition.

    `tenant_seq` is the CLIENT-FACING cursor (Codex P2, PR #49): a
    per-tenant dense sequence. It is allocated by an atomic upsert on
    the tenant_cursors table (one statement: INSERT ... ON CONFLICT DO
    UPDATE ... RETURNING), NOT by MAX(tenant_seq)+1 over hub_events --
    two concurrent writers could both read the same MAX before either
    inserted and commit duplicate cursors (Codex P2, PR #49 round 3),
    and a retention purge that removed every row for a tenant would
    restart the counter at 1, silently dropping events for clients
    reconnecting with an older cursor. The tenant_cursors row survives
    purges (purge only deletes hub_events rows), so the counter is
    monotonic for the life of the tenant. A UNIQUE (tenant_id,
    tenant_seq) constraint backs the allocation up. Returns the new
    tenant_seq.
    """
    tenant_id = clean_surrogates(tenant_id)
    task_id = clean_surrogates(task_id)
    event_type = clean_surrogates(event_type)
    if isinstance(envelope, dict):
        envelope.update(clean_surrogates_deep(envelope))
    row = conn.execute(
        "INSERT INTO tenant_cursors (tenant_id, last_tenant_seq) VALUES (?, 1) "
        "ON CONFLICT(tenant_id) DO UPDATE SET last_tenant_seq = last_tenant_seq + 1 "
        "RETURNING last_tenant_seq",
        (tenant_id,),
    ).fetchone()
    tenant_seq = row["last_tenant_seq"]
    cur = conn.execute(
        "INSERT INTO hub_events "
        "(idempotency_key, tenant_id, task_id, event_type, envelope_json, created_at, tenant_seq) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            envelope["idempotency_key"],
            tenant_id,
            task_id,
            event_type,
            json.dumps(clean_surrogates_deep(envelope)),
            envelope.get("created_at") or now_iso(),
            tenant_seq,
        ),
    )
    return tenant_seq


def insert_hub_event_standalone(*, tenant_id, task_id, event_type, envelope) -> int:
    """Independent-transaction variant for the one call site the design
    explicitly authorizes to use one: task.a2a_push_received (no business
    DB write to ride along with). agent.status.changed used to be a
    second authorized user (part 1 fallback); since the follow-up patch
    it writes inside db.set_agent_status's own transaction instead.
    Not used anywhere else."""
    with connect() as conn:
        seq = insert_hub_event(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type=event_type, envelope=envelope,
        )
        conn.commit()
        return seq


def get_max_hub_event_seq(tenant_id=None) -> int:
    """Latest client-facing cursor for a tenant (MAX tenant_seq), or the
    latest INTERNAL row order (MAX seq) when tenant_id is None -- the
    forwarder's tail cursor, never exposed to clients (Codex P2, PR #49:
    global seq gaps would leak other tenants' activity)."""
    with connect() as conn:
        if tenant_id is None:
            row = conn.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM hub_events").fetchone()
        else:
            row = conn.execute(
                "SELECT COALESCE(MAX(tenant_seq), 0) AS m FROM hub_events WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
        return row["m"]


def list_hub_events_after(since_seq, *, tenant_id=None, tasks=None, limit=500):
    """Rows with cursor > since_seq, oldest first. `tasks`, when given,
    filters to those task ids -- applied identically for replay and for
    live fan-out (legacy issue 5: no path may replay what live forwarding
    would withhold).

    Two cursor domains (Codex P2, PR #49): with a tenant, `since_seq`
    is the tenant-scoped tenant_seq and rows come back in tenant_seq
    order -- the only cursor clients ever see, dense per tenant so no
    cross-tenant activity leaks through gaps. With tenant_id None (the
    forwarder tailing the whole table), `since_seq` is the internal
    global seq and rows come back in seq order."""
    cursor_col = "tenant_seq" if tenant_id is not None else "seq"
    sql = f"SELECT * FROM hub_events WHERE {cursor_col} > ?"
    params = [since_seq]
    if tenant_id is not None:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    if tasks:
        placeholders = ",".join("?" for _ in tasks)
        sql += f" AND task_id IN ({placeholders})"
        params.extend(tasks)
    sql += f" ORDER BY {cursor_col} LIMIT ?"
    params.append(limit)
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def hub_event_seq_is_outside_retention(tenant_id, since_seq) -> bool:
    """True when since_seq is older than every row currently retained for
    this tenant (i.e. it was already purged by the 7-day sweep) -- the
    other resync trigger besides the 500-row cap (design §2.5 step 4)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT MIN(tenant_seq) AS mn, MAX(tenant_seq) AS mx "
            "FROM hub_events WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchone()
        oldest, latest = row["mn"], row["mx"]
        if oldest is None:
            # No retained rows for this tenant at all (Codex P2, PR #49):
            # any nonzero cursor points at history that no longer exists
            # (purged by the 7-day sweep), so the client must resync.
            # since_seq == 0 means "from the beginning" with nothing ever
            # retained -- empty replay is correct, no resync needed.
            return since_seq != 0
        if since_seq > latest:
            # Cursor ahead of everything retained (Codex P2, PR #49
            # round 3): the counter restarted, or the cursor comes from
            # another database -- either way this Hub cannot replay from
            # it, so the client must resync instead of getting an empty
            # page it would mistake for "up to date".
            return True
        return since_seq < oldest - 1 and since_seq != 0


def purge_hub_events_older_than(days: int = 7) -> int:
    """Startup sweep (design §1.4: "清理任务随 Hub 启动清理已超 7 天的
    行; 只删 outbox 行, 不碰 messages 表与审计链"). Returns rows deleted."""
    cutoff = _iso_days_ago(days)
    with connect() as conn:
        cur = conn.execute("DELETE FROM hub_events WHERE created_at < ?", (cutoff,))
        conn.commit()
        return cur.rowcount


def _iso_days_ago(days: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
