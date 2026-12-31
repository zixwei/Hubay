"""Task ledger + delivery ACK storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged (including the
WAKE_LEVELS / REPLY_DEADLINE_SECONDS / REPLY_STATES constants).
connect/_iso_days_ago stay in the package __init__ and are resolved
lazily so monkeypatching storage.<name> still takes effect.
"""
import hashlib
import json
import os
from datetime import datetime, timezone

from app import delivery_wake
from app.messaging import (clean_surrogates, clean_surrogates_deep,
                           loads_stored_json)


def connect():
    from app.storage import connect as _connect
    return _connect()


def _iso_days_ago(days):
    from app.storage import _iso_days_ago as _impl
    return _impl(days)


# ---------- task ledger + delivery ACK (realtime step 1) ----------

def _ledger_now():
    return datetime.now(timezone.utc).isoformat()


def ack_retry_base_seconds():
    try:
        return max(0, int(os.environ.get("AI_FLEET_ACK_RETRY_BASE_SECONDS", "30")))
    except ValueError:
        return 30


def ack_max_attempts():
    try:
        return max(1, int(os.environ.get("AI_FLEET_ACK_MAX_ATTEMPTS", "5")))
    except ValueError:
        return 5


def ack_backoff_seconds(attempt):
    """Exponential backoff for the retry after `attempt` (1-based)."""
    return min(ack_retry_base_seconds() * (2 ** max(0, attempt - 1)), 900)


def _plus_seconds(iso, seconds):
    from datetime import timedelta
    try:
        base = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        base = datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return (base + timedelta(seconds=seconds)).isoformat()


def insert_ledger_in_txn(conn, *, tenant_id, task_id, event_type, actor="",
                         recipient="", detail=None, idempotency_key=None,
                         created_at=None):
    """Append one ledger row on an open transaction. Idempotent when a
    key is given (INSERT OR IGNORE); returns True if a row landed."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO task_ledger "
        "(tenant_id, task_id, event_type, actor, recipient, detail_json, "
        "idempotency_key, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (clean_surrogates(tenant_id), clean_surrogates(task_id),
         clean_surrogates(event_type),
         clean_surrogates(actor or ""), clean_surrogates(recipient or ""),
         json.dumps(clean_surrogates_deep(detail or {}),
                    ensure_ascii=False),
         clean_surrogates(idempotency_key),
         created_at or _ledger_now()),
    )
    return cur.rowcount > 0


def record_ledger(*, tenant_id, task_id, event_type, actor="", recipient="",
                  detail=None, idempotency_key=None, created_at=None):
    with connect() as conn:
        landed = insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id, event_type=event_type,
            actor=actor, recipient=recipient, detail=detail,
            idempotency_key=idempotency_key, created_at=created_at)
        conn.commit()
        return landed


def list_task_ledger(tenant_id, task_id, limit=500):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM task_ledger WHERE tenant_id = ? AND task_id = ? "
            "ORDER BY seq LIMIT ?",
            (tenant_id, task_id, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = clean_surrogates_deep(
            loads_stored_json(d.pop("detail_json"),
                              {"_unparseable_detail": True}))
        d.pop("idempotency_key", None)
        out.append(clean_surrogates_deep(d))
    return out


def delivery_id_for(tenant_id, kind, ref_id, recipient_agent_id):
    raw = clean_surrogates(
        f"{tenant_id}|{kind}|{ref_id}|{recipient_agent_id}").encode()
    return "dlv-" + hashlib.sha256(raw).hexdigest()[:32]


WAKE_LEVELS = ("urgent", "normal", "notice")


def normalize_level(level):
    """Wake level, default normal (dispatch default). Raises ValueError
    on anything outside urgent/normal/notice -- callers at the API edge
    validate with a pattern too, this is the storage-side guard."""
    level = (level or "normal").strip().lower()
    if level not in WAKE_LEVELS:
        raise ValueError(f"invalid level {level!r}")
    return level


REPLY_DEADLINE_SECONDS = {"urgent": 60, "normal": 900}
REPLY_STATES = ("awaiting", "acked", "replied", "escalated")


def create_delivery_in_txn(conn, *, tenant_id, task_id, recipient_agent_id,
                           kind, ref_id, created_at=None, level="normal",
                           sender_agent_id=""):
    """Create (or fold into) the delivery for one push. Attempt 1 is the
    original push; the first retry is due after one backoff. A notice
    delivery is ledger-only: status 'notice', no retry is ever due and
    the long-poll watch never returns it."""
    level = normalize_level(level)
    now = created_at or _ledger_now()
    did = delivery_id_for(tenant_id, kind, ref_id, recipient_agent_id)
    status = "notice" if level == "notice" else "pending"
    next_retry = None if level == "notice" else _plus_seconds(
        now, ack_backoff_seconds(1))
    reply_deadline = None if level == "notice" else _plus_seconds(
        now, REPLY_DEADLINE_SECONDS[level])
    conn.execute(
        "INSERT OR IGNORE INTO deliveries "
        "(delivery_id, tenant_id, task_id, recipient_agent_id, kind, ref_id, "
        "level, status, attempts, max_attempts, next_retry_at, "
        "last_attempt_at, created_at, updated_at, sender_agent_id, "
        "reply_state, reply_deadline) "
        "VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?)",
        (did, tenant_id, task_id, recipient_agent_id, kind, ref_id, level,
         status, ack_max_attempts(), next_retry, now, now, now,
         sender_agent_id or "", "awaiting", reply_deadline))
    if status == "pending":
        # Wake the recipient's long-poll once this row is visible:
        # after commit when the connection supports it, else now
        # (watch fallback recheck bounds any early-wake miss).
        wake = lambda: delivery_wake.notify(tenant_id, recipient_agent_id)
        on_commit = getattr(conn, "on_commit", None)
        if on_commit is not None:
            on_commit(wake)
        else:
            wake()
    return did


def create_delivery(**kw):
    with connect() as conn:
        did = create_delivery_in_txn(conn, **kw)
        conn.commit()
        return did


def get_delivery(tenant_id, delivery_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM deliveries WHERE tenant_id = ? AND delivery_id = ?",
            (tenant_id, delivery_id)).fetchone()
    return dict(row) if row else None


_INT64_MIN, _INT64_MAX = -(2**63), 2**63 - 1


def _int64_cursor(value):
    """Cursor integers outside sqlite int64 raise ValueError (422),
    never OverflowError 500 (B4')."""
    value = int(value)
    if not _INT64_MIN <= value <= _INT64_MAX:
        raise ValueError("invalid cursor")
    return value


def list_deliveries(tenant_id, recipient_agent_id=None, status=None,
                    task_id=None, limit=200, before_cursor=None,
                    since_cursor=None):
    """Newest first (2026-12-19: oldest-first hid new deliveries
    behind 200 stale rows). Each row carries `cursor` (rowid); pass
    the last row's cursor as before_cursor for the next older page."""
    sql = "SELECT rowid AS cursor, * FROM deliveries WHERE tenant_id = ?"
    params = [tenant_id]
    if task_id:
        sql += " AND task_id = ?"
        params.append(task_id)
    if recipient_agent_id:
        sql += " AND recipient_agent_id = ?"
        params.append(recipient_agent_id)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if before_cursor is not None:
        sql += " AND rowid < ?"
        params.append(_int64_cursor(before_cursor))
    if since_cursor is not None:
        # #jty691 M2: incremental, ascending from the cursor.
        sql += " AND rowid > ?"
        params.append(_int64_cursor(since_cursor))
        sql += " ORDER BY rowid ASC LIMIT ?"
    else:
        sql += " ORDER BY rowid DESC LIMIT ?"
    params.append(max(1, min(int(limit), 500)))
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def count_deliveries_filtered(tenant_id, recipient_agent_id=None,
                              status=None, before_cursor=None):
    """Total for the GET /deliveries/mine pagination contract."""
    sql = "SELECT COUNT(*) AS n FROM deliveries WHERE tenant_id = ?"
    params = [tenant_id]
    if recipient_agent_id:
        sql += " AND recipient_agent_id = ?"; params.append(recipient_agent_id)
    if status:
        sql += " AND status = ?"; params.append(status)
    if before_cursor is not None:
        sql += " AND rowid < ?"; params.append(_int64_cursor(before_cursor))
    with connect() as conn:
        return int(conn.execute(sql, params).fetchone()["n"])


def prune_deliveries(acked_days=30, notice_days=30, undelivered_days=90):
    """Delete terminal delivery rows past retention so the table (and
    every list/watch scan) stays small. Pending rows are never
    pruned. Returns deleted count."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM deliveries WHERE "
            "(status = 'acked' AND acked_at IS NOT NULL AND acked_at < ?) "
            "OR (status = 'notice' AND created_at < ?) "
            "OR (status = 'undelivered' AND updated_at < ?)",
            (_iso_days_ago(acked_days), _iso_days_ago(notice_days),
             _iso_days_ago(undelivered_days)))
        conn.commit()
        return cur.rowcount


def watch_deliveries(tenant_id, recipient_agent_id, since=0, limit=50):
    """Pending push deliveries for one agent past a rowid cursor, oldest
    first -- the long-poll (GET /deliveries/watch) event source. Notice
    rows never appear (status 'notice', not 'pending'). Each row carries
    `cursor` (its rowid): pass the last one back as `since` so an
    un-ACKed batch is not re-delivered by the next watch, while the
    delivery itself stays pending until ACK (at-least-once)."""
    with connect() as conn:
        # Explicit legacy column set: item-6 reply columns stay off the
        # long-poll wire so watch traffic does not grow (sender reads
        # reply_state via the ETag-cached list endpoint instead).
        rows = conn.execute(
            "SELECT rowid AS cursor, delivery_id, tenant_id, task_id, "
            "recipient_agent_id, kind, ref_id, level, status, attempts, "
            "max_attempts, next_retry_at, last_attempt_at, acked_at, "
            "created_at, updated_at FROM deliveries "
            "WHERE tenant_id = ? AND recipient_agent_id = ? "
            "AND status = 'pending' AND rowid > ? "
            "ORDER BY rowid LIMIT ?",
            (tenant_id, recipient_agent_id, int(since or 0), limit)).fetchall()
    return [dict(r) for r in rows]


def count_pending_deliveries(tenant_id, recipient_agent_id):
    """True pending total for heartbeat pending_count (the delivered
    batch itself stays capped at 50)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM deliveries WHERE tenant_id = ? "
            "AND recipient_agent_id = ? AND status = 'pending'",
            (tenant_id, recipient_agent_id)).fetchone()
    return int(row["n"])


def ack_delivery(tenant_id, delivery_id, recipient_agent_id, now=None):
    """Idempotent ACK. Returns (delivery, first) or (None, False) when the
    delivery is unknown in this tenant; raises ValueError('recipient
    mismatch') when another agent tries to ack it. A late ACK after the
    retry cap still counts (status undelivered -> acked)."""
    now = now or _ledger_now()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM deliveries WHERE tenant_id = ? AND delivery_id = ?",
            (tenant_id, delivery_id)).fetchone()
        if row is None:
            return None, False
        if row["recipient_agent_id"] != recipient_agent_id:
            raise ValueError("recipient mismatch")
        if row["status"] == "acked":
            return dict(row), False
        cur = conn.execute(
            "UPDATE deliveries SET status = 'acked', acked_at = ?, "
            "next_retry_at = NULL, updated_at = ?, "
            "reply_state = CASE WHEN reply_state IN "
            "('awaiting') THEN 'acked' ELSE reply_state END "
            "WHERE delivery_id = ? AND status != 'acked'",
            (now, now, delivery_id))
        if cur.rowcount == 0:
            # Lost a concurrent ACK race: the other writer flipped it and
            # wrote the one ledger ack row; we are the duplicate.
            fresh = conn.execute(
                "SELECT * FROM deliveries WHERE delivery_id = ?",
                (delivery_id,)).fetchone()
            return dict(fresh), False
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=row["task_id"],
            event_type="ack", actor=recipient_agent_id,
            recipient=recipient_agent_id,
            detail={"delivery_id": delivery_id, "kind": row["kind"],
                    "ref_id": row["ref_id"], "attempts": row["attempts"],
                    "late": row["status"] == "undelivered"},
            idempotency_key=f"ack:{delivery_id}", created_at=now)
        conn.commit()
        fresh = conn.execute(
            "SELECT * FROM deliveries WHERE delivery_id = ?",
            (delivery_id,)).fetchone()
        return dict(fresh), True


def ack_deliveries_for_task_in_txn(conn, *, tenant_id, task_id,
                                   recipient_agent_id, kinds=None, now=None,
                                   via="claim"):
    """Claiming / starting a task is itself the ACK for its dispatch and
    wake deliveries. Returns how many flipped pending -> acked."""
    now = now or _ledger_now()
    sql = ("SELECT * FROM deliveries WHERE tenant_id = ? AND task_id = ? "
           "AND recipient_agent_id = ? AND status = 'pending'")
    params = [tenant_id, task_id, recipient_agent_id]
    if kinds:
        sql += f" AND kind IN ({','.join('?' for _ in kinds)})"
        params.extend(kinds)
    rows = conn.execute(sql, params).fetchall()
    flipped = 0
    for row in rows:
        cur = conn.execute(
            "UPDATE deliveries SET status = 'acked', acked_at = ?, "
            "next_retry_at = NULL, updated_at = ?, "
            "reply_state = CASE WHEN reply_state IN "
            "('awaiting') THEN 'acked' ELSE reply_state END "
            "WHERE delivery_id = ? AND status = 'pending'",
            (now, now, row["delivery_id"]))
        if cur.rowcount == 0:
            continue  # concurrently ACKed; its writer owns the ledger row
        flipped += 1
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id, event_type="ack",
            actor=recipient_agent_id, recipient=recipient_agent_id,
            detail={"delivery_id": row["delivery_id"], "kind": row["kind"],
                    "ref_id": row["ref_id"], "via": via},
            idempotency_key=f"ack:{row['delivery_id']}", created_at=now)
    return flipped


def due_deliveries(now, tenant_id=None, limit=200):
    sql = ("SELECT * FROM deliveries WHERE status = 'pending' "
           "AND next_retry_at IS NOT NULL AND next_retry_at <= ?")
    params = [now]
    if tenant_id:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    sql += " ORDER BY next_retry_at LIMIT ?"
    params.append(limit)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def mark_delivery_retry(delivery_id, attempts, next_retry_at, now,
                        expected_attempts=None):
    # Guard on the attempts value the caller read: a concurrent sweep /
    # retry-due that already bumped it makes rowcount 0, so the loser
    # does not re-emit delivery.retry / re-wake for the same attempt.
    if expected_attempts is None:
        expected_attempts = attempts - 1
    with connect() as conn:
        # A retry escalates the row itself to urgent, so watch batches
        # report the true highest_level instead of the original level.
        cur = conn.execute(
            "UPDATE deliveries SET attempts = ?, next_retry_at = ?, "
            "last_attempt_at = ?, updated_at = ?, level = 'urgent' "
            "WHERE delivery_id = ? AND status = 'pending' "
            "AND attempts = ?",
            (attempts, next_retry_at, now, now, delivery_id,
             expected_attempts))
        conn.commit()
        return cur.rowcount > 0


def mark_delivery_undelivered(delivery_id, now):
    with connect() as conn:
        cur = conn.execute(
            "UPDATE deliveries SET status = 'undelivered', "
            "next_retry_at = NULL, updated_at = ? "
            "WHERE delivery_id = ? AND status = 'pending'",
            (now, delivery_id))
        conn.commit()
        return cur.rowcount > 0


def mark_replied_for_task(tenant_id, task_id, recipient_agent_id,
                          reply_ref_id, now=None):
    """Substantive reply from recipient_agent_id on this task closes
    every open delivery addressed to them on it (awaiting/acked/
    escalated -> replied, CAS per row; late reply counts). Returns
    flipped delivery ids. Auto-ack text never reaches here (caller
    classifies); a misjudge is correctable via correct_reply_state."""
    now = now or _ledger_now()
    flipped = []
    with connect() as conn:
        rows = conn.execute(
            "SELECT delivery_id FROM deliveries WHERE tenant_id = ? "
            "AND task_id = ? AND recipient_agent_id = ? "
            "AND reply_state IN ('awaiting', 'acked', 'escalated')",
            (tenant_id, task_id, recipient_agent_id)).fetchall()
        for row in rows:
            cur = conn.execute(
                "UPDATE deliveries SET reply_state = 'replied', "
                "replied_at = ?, reply_ref_id = ?, updated_at = ? "
                "WHERE delivery_id = ? AND reply_state IN "
                "('awaiting', 'acked', 'escalated')",
                (now, reply_ref_id or "", now, row["delivery_id"]))
            if cur.rowcount:
                flipped.append(row["delivery_id"])
                insert_ledger_in_txn(
                    conn, tenant_id=tenant_id, task_id=task_id,
                    event_type="delivery_replied",
                    actor=recipient_agent_id, recipient=recipient_agent_id,
                    detail={"delivery_id": row["delivery_id"],
                            "reply_ref_id": reply_ref_id or ""},
                    idempotency_key=f"replied:{row['delivery_id']}",
                    created_at=now)
        conn.commit()
    return flipped


def correct_reply_state(tenant_id, delivery_id, new_state, actor,
                        now=None):
    """Sender/manual correction of a misjudged reply_state (guse
    condition). Legal moves only: replied -> acked/awaiting (false
    positive), awaiting/acked/escalated -> replied (false negative),
    escalated -> acked. Idempotent: same state is a no-op success.
    Returns (delivery, changed) or (None, False) unknown delivery.
    Every real change lands in the ledger with the actor."""
    if new_state not in REPLY_STATES:
        raise ValueError(f"invalid reply_state {new_state!r}")
    now = now or _ledger_now()
    legal = {
        "replied": ("acked", "awaiting"),
        "awaiting": ("replied",),
        "acked": ("replied",),
        "escalated": ("replied", "acked"),
    }
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM deliveries WHERE tenant_id = ? "
            "AND delivery_id = ?", (tenant_id, delivery_id)).fetchone()
        if row is None:
            return None, False
        if row["reply_state"] == new_state:
            return dict(row), False
        if new_state not in legal.get(row["reply_state"], ()):
            raise ValueError(
                f"illegal reply_state move {row['reply_state']} -> "
                f"{new_state}")
        cur = conn.execute(
            "UPDATE deliveries SET reply_state = ?, updated_at = ?, "
            "replied_at = CASE WHEN ? = 'replied' THEN ? "
            "ELSE replied_at END "
            "WHERE delivery_id = ? AND reply_state = ?",
            (new_state, now, new_state, now, delivery_id,
             row["reply_state"]))
        if not cur.rowcount:
            fresh = conn.execute(
                "SELECT * FROM deliveries WHERE delivery_id = ?",
                (delivery_id,)).fetchone()
            return dict(fresh), False
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=row["task_id"],
            event_type="delivery_reply_corrected", actor=actor,
            recipient=row["recipient_agent_id"],
            detail={"delivery_id": delivery_id,
                    "from": row["reply_state"], "to": new_state},
            idempotency_key=(
                f"reply-corrected:{delivery_id}:{row['reply_state']}"
                f":{new_state}:{now}"),
            created_at=now)
        conn.commit()
        fresh = conn.execute(
            "SELECT * FROM deliveries WHERE delivery_id = ?",
            (delivery_id,)).fetchone()
        return dict(fresh), True


def urgent_reply_candidates(now_iso_str, limit=200):
    """Fast-sweep input: urgent deliveries still awaiting a reply
    whose deadline window has started (created <= now-20s is checked
    by the caller per stage). Indexed on (level, reply_state,
    reply_deadline); empty result = zero outbound traffic."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM deliveries WHERE level = 'urgent' "
            "AND reply_state IN ('awaiting', 'acked') "
            "AND escalated_at IS NULL "
            "AND reply_deadline IS NOT NULL AND reply_deadline <= ? "
            "ORDER BY reply_deadline LIMIT ?",
            (_plus_seconds(now_iso_str, 40), limit)).fetchall()
    return [dict(r) for r in rows]


def delivery_cursor_gone(tenant_id, recipient_agent_id, since):
    """True when `since` can no longer be caught up incrementally:
    ahead of everything retained, or behind the oldest retained row
    for this recipient (pruned gap). Caller answers 410 -> client
    does one full reconcile. since=0 is always catchable."""
    since = int(since or 0)
    if since == 0:
        return False
    with connect() as conn:
        row = conn.execute(
            "SELECT MIN(rowid) AS mn, MAX(rowid) AS mx FROM deliveries "
            "WHERE tenant_id = ? AND recipient_agent_id = ?",
            (tenant_id, recipient_agent_id)).fetchone()
    if row["mx"] is None:
        return True
    return since > row["mx"] or since < row["mn"] - 1


def delivery_health(tenant_id, recipient_agent_id=None):
    """Hub-side reply-closure health: counts by reply_state plus the
    oldest still-awaiting deadline. One indexed aggregate, no scan
    of message bodies."""
    sql = ("SELECT reply_state, COUNT(*) AS n, "
           "MIN(reply_deadline) AS oldest_deadline FROM deliveries "
           "WHERE tenant_id = ? AND reply_deadline IS NOT NULL")
    params = [tenant_id]
    if recipient_agent_id:
        sql += " AND recipient_agent_id = ?"
        params.append(recipient_agent_id)
    sql += " GROUP BY reply_state"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {r["reply_state"]: {"count": r["n"],
                               "oldest_deadline": r["oldest_deadline"]}
            for r in rows}


def dual_run_reconcile(tenant_id, recipient_agent_id, since=0):
    """Phase-A dual-run evidence: push path (watch rows past cursor)
    vs poll path (list since_cursor) must agree on the pending set.
    Both paths are paged to exhaustion (500/page) -- a silently
    truncated sample must never report zero-missing (wuse B4).
    A gone cursor raises ValueError('delivery_cursor_gone') so the
    endpoint answers 410, same as the stream. Returns
    missing/extra/duplicates; all empty + truncated False = safe
    to retire this agent's old listener (per-person evidence)."""
    since = int(since or 0)
    if delivery_cursor_gone(tenant_id, recipient_agent_id, since):
        raise ValueError("delivery_cursor_gone")
    push, cursor = [], since
    while True:
        page = watch_deliveries(tenant_id, recipient_agent_id,
                                since=cursor, limit=500)
        if not page:
            break
        push.extend(page)
        nxt = max(r["cursor"] for r in page)
        if nxt <= cursor:
            break
        cursor = nxt
        if len(page) < 500:
            break
    poll, cursor = [], since
    while True:
        page = list_deliveries(
            tenant_id, recipient_agent_id=recipient_agent_id,
            status="pending", limit=500, since_cursor=cursor)
        if not page:
            break
        poll.extend(page)
        nxt = max(r["cursor"] for r in page)
        if nxt <= cursor:
            break
        cursor = nxt
        if len(page) < 500:
            break
    from collections import Counter
    push_ids = [r["delivery_id"] for r in push]
    poll_ids = [r["delivery_id"] for r in poll]
    counts = Counter(push_ids)
    return {
        "since": since,
        "push_count": len(push_ids),
        "poll_count": len(poll_ids),
        "missing_in_push": sorted(set(poll_ids) - set(push_ids)),
        "extra_in_push": sorted(set(push_ids) - set(poll_ids)),
        "duplicates_in_push": sorted(
            i for i, n in counts.items() if n > 1),
        "truncated": False,
        "next_cursor": max([since] + [r["cursor"] for r in push]),
    }

def claim_delivery_stage(delivery_id, column, now):
    """Once-only CAS claim for a ladder stage stamp (repush_at /
    second_channel_at / escalated_at). Exactly one caller across
    concurrent sweeps and restarts wins; losers must not re-send.
    Claim-before-send = at-most-once (guse: second channel once)."""
    if column not in ("repush_at", "second_channel_at", "escalated_at"):
        raise ValueError(f"invalid stage column {column!r}")
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE deliveries SET {column} = ?, updated_at = ? "
            f"WHERE delivery_id = ? AND {column} IS NULL "
            "AND reply_state IN ('awaiting', 'acked')",
            (now, now, delivery_id))
        conn.commit()
        return cur.rowcount > 0


def escalate_delivery(delivery_id, now):
    """60s deadline passed unreplied: awaiting/acked -> escalated,
    once (CAS + escalated_at claim in one statement)."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE deliveries SET reply_state = 'escalated', "
            "escalated_at = ?, updated_at = ? "
            "WHERE delivery_id = ? AND escalated_at IS NULL "
            "AND reply_state IN ('awaiting', 'acked')",
            (now, now, delivery_id))
        conn.commit()
        return cur.rowcount > 0
