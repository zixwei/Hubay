"""Task message + receipt storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. External names
(connect, _insert_message_row, _notify_list_view_write, _sanitize_nonfinite, ack_deliveries_for_task_in_txn, create_delivery_in_txn, delivery_id_for, insert_ledger_in_txn, normalize_level) stay in / are re-exported by the package
__init__ and are resolved lazily so monkeypatching storage.<name>
still takes effect.
"""
import math
import sqlite3
from datetime import datetime, timezone

from app.messaging import clean_surrogates_deep, loads_stored_json

# Defined at the top of the package __init__ before this module is
# imported from there; single source, same values.
from app.storage import MAX_REPORTED_DURATION_SECONDS, MAX_REPORTED_STEPS  # noqa: F401


def connect(*args, **kwargs):
    from app.storage import connect as _impl
    return _impl(*args, **kwargs)


def _insert_message_row(*args, **kwargs):
    from app.storage import _insert_message_row as _impl
    return _impl(*args, **kwargs)


def _notify_list_view_write(*args, **kwargs):
    from app.storage import _notify_list_view_write as _impl
    return _impl(*args, **kwargs)


def _sanitize_nonfinite(*args, **kwargs):
    from app.storage import _sanitize_nonfinite as _impl
    return _impl(*args, **kwargs)


def ack_deliveries_for_task_in_txn(*args, **kwargs):
    from app.storage import ack_deliveries_for_task_in_txn as _impl
    return _impl(*args, **kwargs)


def create_delivery_in_txn(*args, **kwargs):
    from app.storage import create_delivery_in_txn as _impl
    return _impl(*args, **kwargs)


def delivery_id_for(*args, **kwargs):
    from app.storage import delivery_id_for as _impl
    return _impl(*args, **kwargs)


def insert_ledger_in_txn(*args, **kwargs):
    from app.storage import insert_ledger_in_txn as _impl
    return _impl(*args, **kwargs)


def normalize_level(*args, **kwargs):
    from app.storage import normalize_level as _impl
    return _impl(*args, **kwargs)


class ThirdPartyParticipantError(Exception):
    pass


def insert_message(envelope, direct_guard_agent_id=None):
    """Insert a message. Returns True if inserted, False if the
    idempotency key already exists (duplicate delivery).

    A row stored under the key's legacy (pre-encoding) form is the same
    message: its key is moved to the encoded form in place (same row, same
    message_id) and False is returned, so the caller fetches that row."""
    from app.messaging import legacy_form_of_key

    envelope.update(clean_surrogates_deep(envelope))
    key = envelope["idempotency_key"]
    legacy = legacy_form_of_key(key)
    with connect() as conn:
        if direct_guard_agent_id is not None:
            conn.execute("BEGIN IMMEDIATE")
            dup = conn.execute(
                "SELECT 1 FROM messages WHERE idempotency_key IN (?, ?)",
                (key, legacy)).fetchone()
            if dup:
                conn.rollback()
                return False
            rows = conn.execute(
                "SELECT sender_agent_id, recipient_agent_id FROM messages"
                " WHERE task_id = ?", (envelope["task_id"],)).fetchall()
            parties = {envelope["recipient_agent_id"]}
            for row in rows:
                parties.add(row[0]); parties.add(row[1])
            trow = conn.execute(
                "SELECT agent_id, created_by_agent_id FROM tasks"
                " WHERE task_id = ?", (envelope["task_id"],)).fetchone()
            if trow:
                parties.add(trow[0]); parties.add(trow[1])
            parties = {i for i in parties if i}
            if not parties <= {"console", direct_guard_agent_id}:
                conn.rollback()
                raise ThirdPartyParticipantError(
                    "task has third-party participants")
        if legacy != key:
            try:
                cur = conn.execute(
                    "UPDATE messages SET idempotency_key = ? WHERE idempotency_key = ?",
                    (key, legacy),
                )
            except sqlite3.IntegrityError:
                # Both forms exist; the row under the encoded key is the original.
                return False
            if cur.rowcount > 0:
                conn.commit()
                return False
        try:
            _insert_message_row(conn, envelope)
            # Realtime step 1: a stored message is a push the recipient
            # ACKs (receipt or delivery ACK); ledger keeps the chain.
            insert_ledger_in_txn(
                conn, tenant_id=envelope["tenant_id"],
                task_id=envelope["task_id"], event_type="message",
                actor=envelope["sender_agent_id"],
                recipient=envelope["recipient_agent_id"],
                detail={"message_id": envelope["message_id"],
                        "message_event_type": envelope["event_type"],
                        "level": normalize_level(envelope.get("level"))},
                idempotency_key=f"message:{envelope['message_id']}",
                created_at=envelope.get("created_at"))
            # Replying is proof of receipt: implicitly ACK the sender's
            # pending deliveries on this task so retries stop (owner
            # 2026-12-14 ledger noise after replies).
            if envelope["sender_agent_id"] not in (None, "", "console"):
                ack_deliveries_for_task_in_txn(
                    conn, tenant_id=envelope["tenant_id"],
                    task_id=envelope["task_id"],
                    recipient_agent_id=envelope["sender_agent_id"],
                    via="reply")
            if envelope["recipient_agent_id"] != envelope["sender_agent_id"]:
                create_delivery_in_txn(
                    conn, tenant_id=envelope["tenant_id"],
                    task_id=envelope["task_id"],
                    recipient_agent_id=envelope["recipient_agent_id"],
                    kind="message", ref_id=envelope["message_id"],
                    created_at=envelope.get("created_at"),
                    level=envelope.get("level") or "normal",
                    sender_agent_id=envelope.get("sender_agent_id") or "")
            conn.commit()
            _notify_list_view_write(envelope["tenant_id"])
            return True
        except sqlite3.IntegrityError:
            return False


def get_message_by_key(idempotency_key):
    """Exact key first, then its legacy (pre-encoding) form, so a row stored
    before key components were percent-encoded is still found."""
    from app.messaging import legacy_form_of_key

    legacy = legacy_form_of_key(idempotency_key)
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM messages WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if not row and legacy != idempotency_key:
            row = conn.execute(
                "SELECT * FROM messages WHERE idempotency_key = ?",
                (legacy,),
            ).fetchone()
    if not row:
        return None
    d = clean_surrogates_deep(dict(row))
    d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
    return d


def get_message_by_id(message_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM messages WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    if not row:
        return None
    d = clean_surrogates_deep(dict(row))
    d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
    return d


def record_receipt(message_id, recipient_agent_id, tenant_id, received_at):
    """Record a delivery receipt. Returns True if recorded, False if this
    recipient already receipted the message (duplicate receipt is a no-op,
    same at-least-once rule as duplicate deliveries)."""
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO message_receipts VALUES (?,?,?,?)",
                (message_id, recipient_agent_id, tenant_id, received_at),
            )
            # A receipt IS the delivery ACK for that message (idempotent:
            # this whole block only runs for the first receipt).
            msg = conn.execute(
                "SELECT task_id FROM messages WHERE message_id = ?",
                (message_id,)).fetchone()
            if msg is not None:
                did = delivery_id_for(tenant_id, "message", message_id,
                                      recipient_agent_id)
                conn.execute(
                    "UPDATE deliveries SET status = 'acked', acked_at = ?, "
                    "next_retry_at = NULL, updated_at = ? "
                    "WHERE delivery_id = ? AND status != 'acked'",
                    (received_at, received_at, did))
                insert_ledger_in_txn(
                    conn, tenant_id=tenant_id, task_id=msg["task_id"],
                    event_type="ack", actor=recipient_agent_id,
                    recipient=recipient_agent_id,
                    detail={"delivery_id": did, "kind": "message",
                            "ref_id": message_id, "via": "receipt"},
                    idempotency_key=f"ack:{did}", created_at=received_at)
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def get_receipt(message_id):
    with connect() as conn:
        # Pin the selection rule: schema allows one row per recipient,
        # so a multi-recipient message resolves to the lowest
        # recipient_agent_id, matching list_messages (#337 B1).
        row = conn.execute(
            "SELECT * FROM message_receipts WHERE message_id = ? "
            "ORDER BY recipient_agent_id LIMIT 1",
            (message_id,),
        ).fetchone()
    return dict(row) if row else None


def list_messages(task_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT rowid AS seq, * FROM messages WHERE task_id = ? ORDER BY created_at, rowid",
            (task_id,),
        ).fetchall()
        # Receipts in one query on the same connection: the old
        # per-message get_receipt borrowed a pool connection per row
        # (Hub hemostasis round 4, GET /tasks/{id}/messages was the
        # top borrow route after round 2).
        receipts = {}
        ids = [r["message_id"] for r in rows]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for rr in conn.execute(
                    f"SELECT * FROM message_receipts "
                    f"WHERE message_id IN ({marks}) "
                    f"ORDER BY message_id, recipient_agent_id", chunk):
                # First-wins: multi-recipient rows resolve to the
                # lowest recipient_agent_id, as get_receipt does;
                # last-wins flipped the observable choice (#337 B1).
                receipts.setdefault(rr["message_id"], dict(rr))
    out = []
    first_at = None
    agent_steps = 0
    for r in rows:
        # F6r-residual: tolerate already-stored poison (a surrogate
        # message persisted before this fix) instead of 500ing the
        # whole list on render.
        d = clean_surrogates_deep(dict(r))
        d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
        # Delivery receipt, if the recipient has confirmed receipt.
        d["receipt"] = receipts.get(d["message_id"])
        # Reply meta for the bubble footer (owner 2026-12-14: steps /
        # duration must be real, not "未知"): steps = agent messages
        # in this task up to and including this one; duration =
        # seconds from the task's first message to this one. An
        # agent-reported payload steps/duration_seconds wins.
        try:
            created = datetime.fromisoformat(
                str(d["created_at"]).replace("Z", "+00:00"))
            if created.tzinfo is None:
                # Agent envelopes may carry naive ISO times; treat as
                # UTC so mixed rows never crash the whole list.
                created = created.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            created = None
        if first_at is None:
            first_at = created
        if d.get("sender_agent_id") not in (None, "", "console"):
            agent_steps += 1
        duration = None
        if created is not None and first_at is not None:
            duration = max(0, int((created - first_at).total_seconds()))
        payload = d["payload"] if isinstance(d["payload"], dict) else {}
        # #malx5y: label provenance. Hub-derived steps are agent
        # message count, not tool steps, and Hub-derived duration is
        # elapsed time including waiting; only agent-reported payload
        # values may be shown as 步骤/用时.
        steps = payload.get("steps")
        steps_source = "reported"
        if not isinstance(steps, int) or isinstance(steps, bool) \
                or steps > MAX_REPORTED_STEPS:
            steps = agent_steps
            steps_source = "messages"
        steps = max(0, steps)
        reported = payload.get("duration_seconds")
        duration_source = "elapsed"
        # Non-finite floats (NaN/Inf, incl. JSON NaN/1e400) must fall
        # back to elapsed: int() on them raises and would brick the
        # whole message list. Ints are always finite; isfinite() on a
        # huge int itself raises OverflowError, so only floats check.
        # Huge ints above the cap also fall back (F2): emitted raw
        # they decode as Infinity in Dart and crash the client list.
        if isinstance(reported, (int, float)) and not isinstance(
                reported, bool) and (
                isinstance(reported, int) or math.isfinite(reported)) \
                and reported <= MAX_REPORTED_DURATION_SECONDS:
            duration = max(0, int(reported))
            duration_source = "reported"
        d["meta"] = {"steps": steps, "duration_seconds": duration,
                     "steps_source": steps_source,
                     "duration_source": duration_source}
        out.append(d)
    return out
