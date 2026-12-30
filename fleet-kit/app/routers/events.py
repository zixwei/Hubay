"""Event stream / catch-up routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /events/stream and GET /events
plus their _resolve_event_cursor helper. No behavior change; app
modules are imported under the same aliases main.py uses (storage
as db, events as events_service, outbox as outbox_service), so the
existing monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app import events as events_service
from app import mcp_policy
from app import outbox as outbox_service
from app import storage as db
from app.identity import require_api_key
from app.messaging import loads_stored_json

router = APIRouter()


def _resolve_event_cursor(request, after_seq, since, tenant_id_param):
    """#ppdhtn: tenant only from auth (param present -> 400); cursor
    priority after_seq > Last-Event-ID > legacy since > snapshot."""
    if tenant_id_param is not None:
        raise HTTPException(status_code=400, detail="tenant_id parameter not accepted")
    try:
        return outbox_service.resolve_cursor(
            after_seq=after_seq,
            last_event_id=request.headers.get("last-event-id") if request else None,
            since=since)
    except outbox_service.OutboxValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/events/stream")
async def events_stream(
    request: Request,
    since: str | None = Query(default=None),
    after_seq: str | None = Query(default=None),
    tenant_id: str | None = Query(default=None),
    tasks: str | None = Query(default=None),
    auth=Depends(require_api_key),
):
    """#yrqyzz Stage 1 (Hub side), design §1.2/§2.1. SSE, fetch-driven on
    the client side (Stage 2, not here); zero new deps (StreamingResponse
    is already fastapi.responses).

    Legacy issue 1: require_api_key alone lets an agent credential through
    (auth_kind="agent"); the design (A3) requires 401 for that, and no
    existing dependency produces it, so it is checked explicitly here
    rather than reusing require_tenant_auth's 403 or require_agent_auth's
    wording (ruling: "tenant credential required", not "agent credential
    required", to avoid implying the opposite of what's being enforced).
    Operator key is already 401 out of require_api_key (existing,
    tested behaviour) -- no extra check needed for it.
    """
    if auth.get("agent_id") is not None:
        raise HTTPException(status_code=401, detail="tenant credential required")
    cursor = _resolve_event_cursor(request, after_seq, since, tenant_id)
    tenant_id = auth["tenant_id"]
    task_filter = events_service.parse_tasks_param(tasks)
    # Legacy issue 4: the design's normative value is 400 (not the 404
    # that GET /tasks/{id} uses for the same existence/ownership check);
    # implemented as written, not "corrected" to 404.
    if task_filter is not None:
        for tid in task_filter:
            t = db.get_task(tid)
            if t is None or t["tenant_id"] != tenant_id:
                raise HTTPException(status_code=400, detail=f"unknown task {tid}")
    _check = None
    if auth.get("auth_kind") == "session":
        from app import browser_sessions as _bs
        _tok = _bs.session_token_from_scope(request.scope) or ""
        # Stop-aware: emergency stop closes the stream and revokes in
        # DB, so lifting the stop never revives the session.
        _check = lambda: _bs.session_alive(_tok)  # noqa: E731
    return StreamingResponse(
        events_service.stream_response_body(
            tenant_id, cursor, task_filter, session_check=_check),
        media_type="text/event-stream",
        headers=dict(outbox_service.SSE_HEADERS),
    )


@router.get("/events")
def events_catchup(
    request: Request,
    since: str | None = Query(default=None),
    after_seq: str | None = Query(default=None),
    tenant_id: str | None = Query(default=None),
    tasks: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth=Depends(require_api_key),
):
    """REST catch-up / degraded-polling companion to GET /events/stream
    (design §1.2). Same tenant-only + explicit-agent-401 rule (legacy
    issue 1), same tasks-filter validation (legacy issue 4), same outbox
    table and cursor semantics -- no second source of truth.

    Each item carries the row's OUTBOX event_type and tenant_seq
    alongside its envelope (Codex P2, PR #49): the envelope's own
    event_type is the inner message type ("note", "reply", ...), so a
    REST consumer that only saw envelopes could not dispatch an event
    consistently as "task.message" the way SSE consumers can from the
    `event:` line. `resync` (Codex P2, PR #49) mirrors the stream's
    resync signal: when the cursor is older than the 7-day retention
    window, the returned rows are only the retained remainder, so the
    client must do a full refresh instead of treating the page as a
    complete catch-up.

    #k0v13z D16 (design §3 revision, 2026-12-08): an agent credential may
    use this catch-up, scoped to its OWN tasks only, so an MCP agent (which
    holds only an agent key) can collect its dispatch results with one
    read. It must pass `tasks`; every listed task must exist, belong to
    the agent's tenant, and have the agent as assignee (agent_id) or
    creator (created_by_agent_id) -- anything else is the same 400
    "unknown task" (existence is not leaked, legacy issue 4 wording).
    Cursor, replay and resync semantics are unchanged; the rows are the
    same outbox rows, filtered to those tasks. The tenant-credential path
    is unchanged (no `tasks` = whole tenant). GET /events/stream still
    rejects agent credentials with 401."""
    cursor = _resolve_event_cursor(request, after_seq, since, tenant_id)
    tenant_id = auth["tenant_id"]
    task_filter = events_service.parse_tasks_param(tasks)
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        if task_filter is None:
            raise HTTPException(
                status_code=400,
                detail="unknown task (tasks required for agent credential)",
            )
        for tid in task_filter:
            t = db.get_task(tid)
            if (
                t is None
                or t["tenant_id"] != tenant_id
                or agent_id not in (t["agent_id"], t.get("created_by_agent_id"))
            ):
                raise HTTPException(status_code=400, detail=f"unknown task {tid}")
    elif task_filter is not None:
        for tid in task_filter:
            t = db.get_task(tid)
            if t is None or t["tenant_id"] != tenant_id:
                raise HTTPException(status_code=400, detail=f"unknown task {tid}")
    rows = db.list_hub_events_after(
        cursor or 0, tenant_id=tenant_id, tasks=task_filter, limit=limit + 1
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    out_events = []
    for r in rows:
        envelope = mcp_policy.clean_surrogates_deep(
            loads_stored_json(r["envelope_json"],
                {"_unparseable_envelope": True}))
        # #ppdhtn: unknown schema_version skipped+warned, latest_seq
        # below still advances past it (rows[-1], pre-filter).
        if events_service._skip_unknown_version(envelope, r["tenant_seq"]):
            continue
        out_events.append({
            "event_type": r["event_type"],
            "seq": r["tenant_seq"],
            "envelope": envelope,
        })
    latest_seq = rows[-1]["tenant_seq"] if rows else (cursor or 0)
    resync = db.hub_event_seq_is_outside_retention(tenant_id, cursor or 0)
    return {
        "events": out_events,
        "latest_seq": latest_seq,
        "has_more": has_more,
        "resync": resync,
        "resync_required": resync,
    }
