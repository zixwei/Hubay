# --- tasks router split part (move-only, 2026-12-31): tasks_timeline.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 986-1270); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
def _strip_audit_chain_fields(rows):
    """Agent-bound audit rows without global chain fields: seq gaps
    count hidden entries exactly (B1-R5). Rows are already
    visibility-filtered, de-duplicated and seq-sorted by the caller;
    the builders' agent_view omits the derived latest_*/broken_at
    keys as the second line."""
    return [{k: v for k, v in row.items()
             if k not in ("seq", "prev_hash", "entry_hash")}
            for row in rows]



def _timeline_entry_key(e):
    """Merged-order key: (unparseable-last, at, ledger-before-heartbeat,
    source seq). Unique per entry; cursor carries it so a heartbeat
    page head is never a dead null cursor (B5')."""
    at = e.get("at")
    ts = timeline_service._parse_ts(at)
    is_hb = e.get("category") == "heartbeat"
    seq = (e.get("detail") or {}).get("heartbeat_seq") if is_hb else e.get("seq")
    return (1 if ts is None else 0, ts.timestamp() if ts else 0.0,
            1 if is_hb else 0, seq if isinstance(seq, int) else 0)


def _encode_timeline_cursor(e):
    import base64 as _b64
    import json as _json
    raw = _json.dumps([e.get("at"),
                       1 if e.get("category") == "heartbeat" else 0,
                       _timeline_entry_key(e)[3]],
                      separators=(",", ":")).encode()
    return "v1." + _b64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_timeline_cursor(cursor):
    import base64 as _b64
    import json as _json
    try:
        raw = _b64.urlsafe_b64decode(cursor[3:] + "=" * (-len(cursor[3:]) % 4))
        at, kind, seq = _json.loads(raw)
        if kind not in (0, 1) or not isinstance(seq, int) \
                or not -(2**63) <= seq < 2**63 \
                or not (at is None or isinstance(at, str)):
            raise ValueError
    except Exception:
        raise HTTPException(status_code=422, detail="invalid cursor") from None
    ts = timeline_service._parse_ts(at)
    return (1 if ts is None else 0, ts.timestamp() if ts else 0.0, kind, seq)


def _timeline_payload(tenant_id, task_id, fleet_task_obj=None,
                      agent_id=None, limit=200, before_seq=None):
    """Merge ledger + deliveries + fleet lease/attempts + heartbeat
    (current row and append-only history) + audit + cost for one task
    (Buildathon #b9f7g0). A hub task linked to a fleet task picks up
    the fleet side automatically; ledger, audit, cost and heartbeat
    history rows are gathered under both ids and de-duplicated.
    Agent callers (``agent_id`` given) get audit rows through the
    material-visibility filter and no chain fields: gathering by
    target alone exposed hidden material rows to a colliding fleet
    task id and global seq bracket-counted hidden events (B1-R5)."""
    board = fleet_service.read_board(tenant_id)
    # Only this task's link row, not the tenant's whole link table.
    fleet_task = None
    fleet_id = None
    if fleet_task_obj is not None:
        fleet_id = fleet_task_obj.id
        hub_id = db.get_fleet_task_link_for_fleet(tenant_id, fleet_id)
        links = {fleet_id: hub_id} if hub_id else {}
        fleet_task = fleet_service.task_view(fleet_task_obj, links)
    else:
        fid = db.get_fleet_task_link_for_hub(tenant_id, task_id)
        if fid and fid in board.tasks:
            fleet_id = fid
            fleet_task = fleet_service.task_view(
                board.tasks[fid], {fid: task_id})
    heartbeat = None
    holder = (fleet_task or {}).get("holder")
    if holder:
        hb = board.status_table.get(holder)
        if hb is not None:
            heartbeat = fleet_service.heartbeat_view(
                hb, fleet_service._utc_now(), tenant_id)
    targets = [task_id] + ([fleet_id] if fleet_id and fleet_id != task_id
                           else [])
    # Fleet ledger rows are written under the fleet task id, hub rows
    # under the hub id: a linked pair is one chain, merge both.
    ledger_rows = {}
    delivery_rows = {}
    for target in targets:
        for row in db.list_task_ledger(tenant_id, target):
            ledger_rows[row["seq"]] = row
        for row in db.list_deliveries(tenant_id, task_id=target):
            delivery_rows[row["delivery_id"]] = row
    audit_rows = {}
    for target in targets:
        for row in db.list_audit_for_target(tenant_id, target,
                                            agent_id=agent_id):
            audit_rows[row["seq"]] = row
    # Heartbeat history rows are keyed by the fleet task id (the beat's
    # attempt); gather under both ids like the ledger rows above.
    history_rows = {}
    for target in targets:
        for row in db.list_heartbeat_history(tenant_id, task_id=target):
            history_rows[row["seq"]] = row
    audit_sorted = sorted(audit_rows.values(), key=lambda r: r["seq"])
    if agent_id is not None:
        audit_sorted = _strip_audit_chain_fields(audit_sorted)
    payload = timeline_service.build_timeline(
        task_id=task_id,
        ledger=sorted(ledger_rows.values(), key=lambda r: r["seq"]),
        deliveries=list(delivery_rows.values()),
        fleet_task=fleet_task,
        heartbeat=heartbeat,
        heartbeat_history=sorted(history_rows.values(),
                                 key=lambda r: r["seq"]),
        audit_entries=audit_sorted,
        agent_view=agent_id is not None,
    )
    entries = payload.get("entries") or []
    total = len(entries)
    if before_seq is not None:
        if isinstance(before_seq, str) and before_seq.startswith("v1."):
            key = _decode_timeline_cursor(before_seq)
            entries = [e for e in entries if _timeline_entry_key(e) < key]
        else:  # legacy bare seq, exact match
            try:
                legacy = int(before_seq)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422,
                                    detail="invalid cursor") from None
            if not -(2**63) <= legacy < 2**63:
                raise HTTPException(status_code=422, detail="invalid cursor")
            idx = next((i for i, e in enumerate(entries)
                        if e.get("seq") == legacy), None)
            if idx is None:
                raise HTTPException(status_code=422, detail="invalid cursor")
            entries = entries[:idx]
    remaining = len(entries)
    payload["entries"] = entries[-limit:] if remaining > limit else entries
    payload["total"] = total
    payload["has_more"] = remaining > len(payload["entries"])
    payload["next_cursor"] = (
        _encode_timeline_cursor(payload["entries"][0])
        if payload["has_more"] and payload["entries"] else None)
    return payload


@router.get("/tasks/{task_id}/timeline")
def task_timeline(task_id: str,
                  limit: int = Query(default=200, ge=1, le=500),
                  before_seq: str | None = Query(default=None),
                  auth=Depends(require_api_key)):
    """Dispatch timeline for a hub task (ledger chain + ACK + fleet
    lease/attempts + heartbeat + audit/cost summaries). Same
    visibility as GET /tasks/{id}/ledger."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _timeline_payload(auth["tenant_id"], task_id,
                             agent_id=agent_id, limit=limit,
                             before_seq=before_seq)


@router.get("/fleet/tasks/{task_id}/timeline")
def fleet_task_timeline(task_id: str,
                        limit: int = Query(default=200, ge=1, le=500),
                        before_seq: str | None = Query(default=None),
                        auth=Depends(require_api_key)):
    """Dispatch timeline for a P0 fleet task. Same visibility as
    GET /fleet/tasks/{id}/ledger."""
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return _timeline_payload(auth["tenant_id"], task_id, fleet_task_obj=t,
                             agent_id=agent_id, limit=limit,
                             before_seq=before_seq)


def _audit_page_payload(auth, task_id, fleet_task_obj=None):
    """Result + audit page read model for one task (Buildathon
    #b9f7g0 attempt 4). Rows are gathered under both the hub and
    fleet ids of a linked pair, like _timeline_payload. The chain
    verdict follows the /audit/verify split: tenant keys get the
    whole-chain verdict reduced to ok/broken_at_seq; agent keys get
    a per-task-entry recomputation so an agent cannot trigger a
    full-chain scan through this page. Agent audit rows go through
    the material-visibility filter and carry no chain fields
    (B1-R5, same口径 as _timeline_payload)."""
    tenant_id = auth["tenant_id"]
    agent_id = auth.get("agent_id")
    fleet_id = fleet_task_obj.id if fleet_task_obj is not None else None
    if fleet_id is None:
        links = db.list_fleet_task_links(tenant_id)
        for fid, hid in links.items():
            if hid == task_id:
                fleet_id = fid
                break
    targets = [task_id] + ([fleet_id] if fleet_id and fleet_id != task_id
                           else [])
    ledger_rows = {}
    delivery_rows = {}
    audit_rows = {}
    for target in targets:
        for row in db.list_task_ledger(tenant_id, target):
            ledger_rows[row["seq"]] = row
        for row in db.list_deliveries(tenant_id, task_id=target):
            delivery_rows[row["delivery_id"]] = row
        for row in db.list_audit_for_target(tenant_id, target,
                                            agent_id=agent_id):
            audit_rows[row["seq"]] = row
    audit_sorted = [{
        **row,
        "hash_ok": audit.entry_hash_matches(row),
    } for row in sorted(audit_rows.values(), key=lambda r: r["seq"])]
    if agent_id is None:
        _flush_denials()
        verdict = audit.verify_chain()
        chain_result = {"ok": verdict["ok"]}
        if not verdict["ok"] and verdict.get("broken_at_seq") is not None:
            chain_result["broken_at_seq"] = verdict["broken_at_seq"]
        chain_scope = "tenant_chain"
    else:
        chain_result = audit.verify_task_entries(audit_sorted)
        chain_scope = "task_entries"
        # Hash recomputation needed the stored chain fields; the
        # agent-bound rows must not carry them out (B1-R5).
        audit_sorted = _strip_audit_chain_fields(audit_sorted)
    # Timeline read model contributes attempts, the full event export
    # (router events included) and the result snapshot. It re-gathers
    # the same rows; the overlap is deliberate so the two read models
    # can never disagree about linkage or visibility inputs.
    timeline = _timeline_payload(tenant_id, task_id, fleet_task_obj,
                                 agent_id=agent_id)
    return audit_page_service.build_audit_page(
        task_id=task_id,
        ledger=sorted(ledger_rows.values(), key=lambda r: r["seq"]),
        deliveries=list(delivery_rows.values()),
        audit_entries=audit_sorted,
        chain_result=chain_result,
        chain_scope=chain_scope,
        timeline=timeline,
        nexus=nexus_service.nexus_status(tenant_id),
        agent_view=agent_id is not None,
    )


@router.get("/tasks/{task_id}/audit-page")
def task_audit_page(task_id: str, auth=Depends(require_api_key)):
    """Result + audit page for a hub task. Same visibility as
    GET /tasks/{id}/timeline."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _audit_page_payload(auth, task_id)


@router.get("/fleet/tasks/{task_id}/audit-page")
def fleet_task_audit_page(task_id: str, auth=Depends(require_api_key)):
    """Result + audit page for a P0 fleet task. Same visibility as
    GET /fleet/tasks/{id}/timeline."""
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return _audit_page_payload(auth, task_id, fleet_task_obj=t)


