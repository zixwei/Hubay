"""Deliveries routes (main.py split, move-only).

Moved verbatim from app/main.py: the /deliveries prefix (9 routes:
mine/watch/ack/stream/health/dual-run-reconcile/retry-due/
reply-state/resend), the _watch_batch helper and the ReplyStateIn
model (re-exported by main.py). Same aliases as main.py
(storage as db, observability as audit, room_ops as
room_ops_service, ledger as ledger_service, events as
events_service, outbox as outbox_service) so existing monkeypatch
surfaces on the shared modules keep working. See docs/code-map.md.
"""
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app import config, delivery_wake, identity, wake_notify
from app import events as events_service
from app import ledger as ledger_service
from app import observability as audit
from app import outbox as outbox_service
from app import room_ops as room_ops_service
from app import storage as db
from app.identity import (require_agent_auth, require_api_key,
                          require_tenant_auth)

router = APIRouter()


@router.get("/deliveries/mine")
def my_deliveries(request: Request,
                  status: str | None = None,
                  limit: int = Query(default=50, ge=1, le=500),
                  before_cursor: int | None = Query(default=None, ge=0, le=9223372036854775807),
                  since_cursor: int | None = Query(default=None, ge=0, le=9223372036854775807),
                  auth=Depends(require_agent_auth)):
    """Newest first; page older with before_cursor=<last cursor>.
    Each row carries send_state (room-ops three-state). Pagination
    contract rides in headers (body stays a bare list)."""
    # #jty691 D2/M2: since_cursor = only rows newer than the cursor,
    # ascending, advance point = last row. Exclusive with paging.
    if since_cursor is not None:
        if len(request.query_params.getlist("since_cursor")) > 1:
            raise HTTPException(status_code=422,
                                detail="duplicate since_cursor")
        if before_cursor is not None:
            raise HTTPException(
                status_code=422,
                detail="since_cursor and before_cursor are exclusive")
    rows = [room_ops_service.with_send_state(row)
            for row in db.list_deliveries(
                auth["tenant_id"],
                recipient_agent_id=auth["agent_id"],
                status=status,
                limit=limit + 1 if since_cursor is not None else limit,
                before_cursor=before_cursor, since_cursor=since_cursor)]
    total = db.count_deliveries_filtered(
        auth["tenant_id"], recipient_agent_id=auth["agent_id"], status=status)
    remaining = db.count_deliveries_filtered(
        auth["tenant_id"], recipient_agent_id=auth["agent_id"], status=status,
        before_cursor=before_cursor)
    if since_cursor is not None:
        has_more = len(rows) > limit
        rows = rows[:limit]
        total = remaining = len(rows) + (1 if has_more else 0)
        next_cursor = str(rows[-1]["cursor"]) if rows else str(since_cursor)
    else:
        has_more = remaining > len(rows)
        next_cursor = str(rows[-1]["cursor"]) if has_more and rows else ""
    return JSONResponse(
        content=jsonable_encoder(rows),
        headers={
            "X-Total-Count": str(total),
            "X-Has-More": "true" if has_more else "false",
            "X-Next-Cursor": next_cursor,
        })


def _watch_batch(events, batched):
    """Merged view of one long-poll batch: deduped task ids / kinds /
    levels plus the highest level, so one wake carries the whole batch
    instead of one wake per message."""
    rank = {"notice": 0, "normal": 1, "urgent": 2}
    task_ids, kinds, levels = [], [], []
    for e in events:
        if e["task_id"] not in task_ids:
            task_ids.append(e["task_id"])
        if e["kind"] not in kinds:
            kinds.append(e["kind"])
        if e.get("level", "normal") not in levels:
            levels.append(e.get("level", "normal"))
    return {
        "count": len(events),
        "task_ids": task_ids,
        "kinds": kinds,
        "levels": levels,
        "highest_level": max(levels, key=lambda lv: rank.get(lv, 1),
                             default=None),
        "batched_wakes": batched,
    }


@router.get("/deliveries/watch")
async def watch_deliveries(
    wait: float = Query(default=25, ge=0, le=3600),
    since: int = Query(default=0, ge=0, le=9223372036854775807),
    limit: int = Query(default=50, ge=1, le=200),
    auth=Depends(require_agent_auth),
):
    """Realtime step 2 long-poll: one hanging connection replaces
    high-frequency inbox polling. Returns as soon as pending deliveries
    (urgent + normal, merged into one batch) land past the `since`
    cursor; with nothing new it hangs up to `wait` seconds (clamped to
    AI_FLEET_LONGPOLL_MAX_WAIT_SECONDS, default 55) and then returns an
    empty batch -- a timeout consumes nothing (no wake budget, no
    ledger row, cursor unchanged). Notice deliveries are ledger-only
    and never appear here. Deliveries stay pending until ACK; pass the
    returned next_cursor as the next `since` so the same un-ACKed batch
    is not handed out twice. A batched normal wake with no delivery row
    (e.g. a downgraded urgent) also returns immediately, merged."""
    tenant_id, agent_id = auth["tenant_id"], auth["agent_id"]
    max_wait = max(0, int(getattr(config, "LONGPOLL_MAX_WAIT_SECONDS", 55)))
    wait = min(float(wait), float(max_wait))
    deadline = time.monotonic() + wait
    started = time.monotonic()
    last_presence_touch = started
    while True:
        # Capture the wake generation BEFORE querying: a delivery
        # landing between capture and wait still wakes us.
        gen = delivery_wake.generation(tenant_id, agent_id)
        # A hanging long-poll is proof of life for its whole duration,
        # not just at auth time: renew last_seen every ~25s (the touch
        # itself is throttled) so a connected agent never flickers
        # offline while its connection is open (2026-12-16 muse/guse).
        if time.monotonic() - last_presence_touch >= 25:
            last_presence_touch = time.monotonic()
            await run_in_threadpool(
                identity.touch_presence, tenant_id, agent_id)
        events = await run_in_threadpool(
            db.watch_deliveries, tenant_id, agent_id, since, limit)
        batched_peek = wake_notify.peek_batched(tenant_id, agent_id)
        if events or batched_peek:
            batched = wake_notify.take_batched(tenant_id, agent_id)
            return {
                "events": events,
                "batch": _watch_batch(events, batched),
                "next_cursor": events[-1]["cursor"] if events else since,
                "timed_out": False,
                "waited_seconds": round(time.monotonic() - started, 3),
            }
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {
                "events": [],
                "batch": _watch_batch([], None),
                "next_cursor": since,
                "timed_out": True,
                "waited_seconds": round(time.monotonic() - started, 3),
            }
        # Event wake: sleep until a delivery for this agent lands
        # (delivery_wake.notify on commit), rechecking the DB at
        # most every 5s as a missed-notify safety net. This replaces
        # the old 0.2s-per-agent DB polling that saturated the pool.
        await run_in_threadpool(
            delivery_wake.wait, tenant_id, agent_id, gen,
            min(5.0, remaining))


@router.post("/deliveries/{delivery_id}/ack")
def ack_delivery(delivery_id: str, auth=Depends(require_agent_auth)):
    """ACK is idempotent: a repeat returns stored=false with the same
    delivery; another agent's delivery is 403, unknown is 404."""
    try:
        delivery, first = ledger_service.ack(
            auth["tenant_id"], delivery_id, auth["agent_id"])
    except ValueError:
        raise HTTPException(status_code=403,
                            detail="authenticated agent is not the delivery recipient")
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery not found")
    audit.record(auth["tenant_id"],
                 "delivery.ack" if first else "delivery.ack.duplicate",
                 delivery["task_id"],
                 {"delivery_id": delivery_id, "stored": first,
                  "principal": audit.principal(auth)})
    return {"stored": first,
            "delivery": room_ops_service.with_send_state(delivery)}


@router.get("/deliveries/stream")
async def deliveries_stream(
    since: int = Query(default=0, ge=0, le=9223372036854775807),
    auth=Depends(require_agent_auth),
):
    """Merged item1+6: SSE single push channel for agents (no WS in
    parallel, guse condition). Incremental delivery events only
    (legacy wire columns, ~473B/event), id: = cursor for reconnect
    catch-up; a pruned/ahead cursor is 410 -> one full reconcile,
    never a silent partial replay. Heartbeat comment every 15s.
    Replay dedups by watermark so an event is handed out once."""
    tenant_id, agent_id = auth["tenant_id"], auth["agent_id"]
    if await run_in_threadpool(
            db.delivery_cursor_gone, tenant_id, agent_id, since):
        raise HTTPException(
            status_code=410,
            detail="cursor gone: full reconcile required")

    async def body():
        delivery_wake.register_connection(tenant_id, agent_id, "sse")
        watermark = since
        try:
            while True:
                gen = delivery_wake.generation(tenant_id, agent_id)
                rows = await run_in_threadpool(
                    db.watch_deliveries, tenant_id, agent_id,
                    watermark, 50)
                fresh = [r for r in rows if r["cursor"] > watermark]
                for r in fresh:
                    watermark = r["cursor"]
                    yield events_service.sse_frame(
                        "delivery", r, event_id=r["cursor"])
                if fresh:
                    continue
                await run_in_threadpool(
                    delivery_wake.wait, tenant_id, agent_id, gen, 15.0)
                # Re-check before heartbeat so a wake is never
                # reported as idle; loop top re-queries either way.
                rows = await run_in_threadpool(
                    db.watch_deliveries, tenant_id, agent_id,
                    watermark, 50)
                if not rows:
                    yield events_service.heartbeat_frame()
        finally:
            delivery_wake.unregister_connection(tenant_id, agent_id,
                                                "sse")

    return StreamingResponse(
        body(), media_type="text/event-stream",
        headers=dict(outbox_service.SSE_HEADERS))


@router.get("/deliveries/health")
def deliveries_health(auth=Depends(require_api_key)):
    """Health收归Hub: live push connections + reply_state counts
    for this tenant (agent key scoped to itself)."""
    agent_id = auth.get("agent_id")
    conns = delivery_wake.connections_snapshot(auth["tenant_id"])
    if agent_id:
        conns = [c for c in conns if c["agent_id"] == agent_id]
    return {
        "connections": conns,
        "reply_health": db.delivery_health(auth["tenant_id"], agent_id),
    }


@router.get("/deliveries/dual-run-reconcile")
def deliveries_dual_run(
    since: int = Query(default=0, ge=0, le=9223372036854775807),
    auth=Depends(require_agent_auth),
):
    """Dual-run evidence for retiring this agent's old listener:
    push set vs poll set past the same cursor."""
    try:
        return db.dual_run_reconcile(
            auth["tenant_id"], auth["agent_id"], since=since)
    except ValueError as exc:
        if str(exc) == "delivery_cursor_gone":
            raise HTTPException(
                status_code=410,
                detail="delivery cursor gone; full reconcile required")
        raise


@router.post("/deliveries/retry-due")
def retry_deliveries(auth=Depends(require_tenant_auth)):
    return ledger_service.retry_due(tenant_id=auth["tenant_id"])


class ReplyStateIn(BaseModel):
    reply_state: str


@router.post("/deliveries/{delivery_id}/reply-state")
def correct_reply_state(delivery_id: str, body: ReplyStateIn,
                        auth=Depends(require_api_key)):
    """Item 6 correction (guse condition): the delivery's sender, or
    a tenant/operator key (manual), may fix a misjudged reply_state.
    Legal moves only (storage enforces); idempotent; ledger-audited."""
    delivery = db.get_delivery(auth["tenant_id"], delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery not found")
    actor = auth.get("agent_id") or auth.get("auth_kind") or "manual"
    if auth.get("auth_kind") == "agent" and \
            auth["agent_id"] != delivery.get("sender_agent_id"):
        raise HTTPException(
            status_code=403,
            detail="only the delivery sender may correct reply_state")
    try:
        updated, changed = db.correct_reply_state(
            auth["tenant_id"], delivery_id, body.reply_state, actor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    audit.record(auth["tenant_id"], "delivery.reply_corrected",
                 delivery["task_id"],
                 {"delivery_id": delivery_id, "changed": changed,
                  "reply_state": updated["reply_state"],
                  "principal": audit.principal(auth)})
    return {"changed": changed,
            "delivery": room_ops_service.with_send_state(updated)}


@router.post("/deliveries/{delivery_id}/resend")
def resend_delivery(delivery_id: str, auth=Depends(require_tenant_auth)):
    delivery, stored = room_ops_service.resend_delivery(
        auth["tenant_id"], delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery not found")
    audit.record(auth["tenant_id"],
                 "delivery.resend" if stored else "delivery.resend.noop",
                 delivery["task_id"],
                 {"delivery_id": delivery_id, "stored": stored,
                  "send_state": delivery["send_state"],
                  "principal": audit.principal(auth)})
    return {"stored": stored, "delivery": delivery}
