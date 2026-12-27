"""Audit S3 permissions: missing approval operations (items 1-12).

main.py is untouched; the parent wires this router with one
include_router line. Paths that would collide with main's
GET /approvals/{approval_id} use distinct names (/approval-search,
/approval-export) so include order cannot shadow them.

Auth: tenant key decides/manages; agent keys may only withdraw or
answer their own requests, comment on rows they are party to, and
vote when delegated/assigned (never on their own request).
"""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import PlainTextResponse

from app import approvals as svc
from app import mcp_policy, storage as db, tenant_isolation
from app import observability as audit
from app.identity import require_api_key, require_tenant_auth
from app.messaging import now_iso

router = APIRouter()


def _err(exc: ValueError):
    msg = str(exc)
    if msg == "not found":
        raise HTTPException(status_code=404, detail="not_found")
    if msg in ("already_used", "quorum_required"):
        raise HTTPException(status_code=409, detail=msg)
    raise HTTPException(status_code=400, detail=msg)


def _tenant(auth):
    return auth["tenant_id"]


def _actor(auth):
    return auth.get("agent_id") or auth["tenant_id"]


def _row_or_404(tenant_id, approval_id):
    svc.expire_stale(tenant_id)
    row = svc.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not_found")
    return row


# 1 revoke granted / 2 withdraw + reassign ---------------------------

@router.post("/approvals/{approval_id}/revoke")
def revoke_approval(approval_id: str, body: dict = Body(default={}),
                    auth=Depends(require_tenant_auth)):
    try:
        out = svc.revoke_granted(_tenant(auth), approval_id, _actor(auth),
                                 reason=str(body.get("reason") or ""))
    except ValueError as exc:
        _err(exc)
    audit.record(_tenant(auth), "approval.revoked", approval_id,
                 {"principal": _actor(auth)})
    return out


@router.post("/approvals/{approval_id}/withdraw")
def withdraw_approval(approval_id: str, body: dict = Body(default={}),
                      auth=Depends(require_api_key)):
    row = _row_or_404(_tenant(auth), approval_id)
    if auth.get("auth_kind") == "agent" \
            and auth.get("agent_id") != row.get("requested_by"):
        raise HTTPException(status_code=403, detail="not_requester")
    try:
        out = svc.withdraw_approval(_tenant(auth), approval_id, _actor(auth),
                                    reason=str(body.get("reason") or ""))
    except ValueError as exc:
        _err(exc)
    audit.record(_tenant(auth), "approval.withdrawn", approval_id,
                 {"principal": _actor(auth)})
    return out


@router.post("/approvals/{approval_id}/reassign")
def reassign_approval(approval_id: str, body: dict = Body(...),
                      auth=Depends(require_tenant_auth)):
    try:
        out = svc.reassign_approval(
            _tenant(auth), approval_id, body.get("assigned_to"))
    except ValueError as exc:
        _err(exc)
    audit.record(_tenant(auth), "approval.reassigned", approval_id,
                 {"assigned_to": out.get("assigned_to")})
    return out


# 3 batch decision ----------------------------------------------------

@router.post("/approvals/batch-decide")
def batch_decide(body: dict = Body(...), auth=Depends(require_tenant_auth)):
    ids = body.get("approval_ids")
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="approval_ids_required")
    if not isinstance(body.get("granted"), bool):
        raise HTTPException(status_code=400, detail="granted_required")
    out = svc.batch_decide(_tenant(auth), ids, body["granted"],
                           _actor(auth),
                           reason=str(body.get("reason") or ""))
    audit.record(_tenant(auth), "approval.batch_decided", _tenant(auth),
                 {"decided": out["decided"], "failed": out["failed"],
                  "granted": body["granted"]})
    return out


# 4 standing grants: create / edit (list+delete already in main) -----

@router.post("/approval-grants")
def create_grant(body: dict = Body(...), auth=Depends(require_tenant_auth)):
    try:
        grant = svc.create_standing_grant(
            _tenant(auth), body.get("requested_by"), body.get("operation"),
            created_by=_actor(auth), expires_at=body.get("expires_at"),
            target_scope=str(body.get("target_scope") or ""),
            max_uses=body.get("max_uses"),
            paused=bool(body.get("paused")))
    except (ValueError, TypeError) as exc:
        _err(exc if isinstance(exc, ValueError)
             else ValueError("invalid_grant"))
    audit.record(_tenant(auth), "approvals.standing_grant_created",
                 grant["grant_id"], {"requested_by": grant["requested_by"],
                                     "operation": grant["operation"]})
    return {"grant": grant}


@router.patch("/approval-grants/{grant_id}")
def patch_grant(grant_id: str, body: dict = Body(...),
                auth=Depends(require_tenant_auth)):
    fields = {k: body[k] for k in
              ("expires_at", "target_scope", "max_uses", "paused")
              if k in body}
    try:
        grant = svc.update_standing_grant(_tenant(auth), grant_id, **fields)
    except (ValueError, TypeError) as exc:
        _err(exc if isinstance(exc, ValueError)
             else ValueError("invalid_grant"))
    if grant is None:
        raise HTTPException(status_code=404, detail="not_found")
    audit.record(_tenant(auth), "approvals.standing_grant_updated",
                 grant_id, {"fields": sorted(fields)})
    return {"grant": grant}


# 5 MCP policy read-only ----------------------------------------------

@router.get("/mcp-policy")
def mcp_policy_view(auth=Depends(require_api_key)):
    snap = mcp_policy.policy_snapshot()
    snap["always_allow_operations"] = sorted(svc.ALWAYS_ALLOW_OPERATIONS)
    snap["approval_statuses"] = list(svc.STATUSES)
    return snap


# 6 emergency stop ------------------------------------------------------

@router.get("/emergency-stop")
def emergency_stop_view(auth=Depends(require_api_key)):
    return mcp_policy.emergency_stop_state()


@router.post("/emergency-stop")
def emergency_stop_set(body: dict = Body(...),
                       auth=Depends(require_tenant_auth)):
    """Flip the DB switch. Turning ON needs explicit confirm=true
    (the UI's second confirmation) and auto-expires: ttl_minutes
    defaults to 60, capped at 24h. The env flag still wins and
    cannot be cleared from here."""
    active = body.get("active")
    if not isinstance(active, bool):
        raise HTTPException(status_code=400, detail="active_required")
    expires_at = None
    if active:
        if body.get("confirm") is not True:
            raise HTTPException(status_code=400,
                                detail="confirm_required")
        ttl = body.get("ttl_minutes", 60)
        if not isinstance(ttl, (int, float)) or isinstance(ttl, bool) \
                or ttl <= 0 or ttl > 24 * 60:
            raise HTTPException(status_code=400, detail="ttl_out_of_range")
        expires_at = (datetime.now(timezone.utc)
                      + timedelta(minutes=float(ttl))).isoformat()
    db.set_emergency_stop_state(
        active, _actor(auth), str(body.get("reason") or ""), now_iso(),
        expires_at)
    audit.record(_tenant(auth), "mcp.emergency_stop_set", _tenant(auth),
                 {"active": active, "expires_at": expires_at,
                  "principal": _actor(auth)})
    return mcp_policy.emergency_stop_state()


# 7 agent scopes --------------------------------------------------------

@router.get("/agents/{agent_id}/scopes")
def agent_scopes(agent_id: str, auth=Depends(require_tenant_auth)):
    if db.get_agent(agent_id, tenant_id=_tenant(auth)) is None:
        raise HTTPException(status_code=404, detail="not_found")
    keys = db.list_agent_key_scopes(_tenant(auth), agent_id)
    current = None
    legacy = False
    if keys:
        raw = keys[0].get("scopes")
        if raw is None:
            legacy = True
            current = sorted(tenant_isolation.DEFAULT_AGENT_SCOPES)
        else:
            try:
                current = sorted(json.loads(raw))
            except (TypeError, ValueError):
                current = []
    return {"agent_id": agent_id, "scopes": current, "legacy": legacy,
            "live_keys": len(keys),
            "all_scopes": sorted(tenant_isolation.SCOPES - {"admin"}),
            "default_scopes": sorted(tenant_isolation.DEFAULT_AGENT_SCOPES)}


@router.patch("/agents/{agent_id}/scopes")
def patch_agent_scopes(agent_id: str, body: dict = Body(...),
                       auth=Depends(require_tenant_auth)):
    if db.get_agent(agent_id, tenant_id=_tenant(auth)) is None:
        raise HTTPException(status_code=404, detail="not_found")
    try:
        scopes = tenant_isolation.validate_scopes(body.get("scopes"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if "admin" in scopes:
        raise HTTPException(status_code=400,
                            detail="admin_scope_not_for_agents")
    updated = db.update_agent_key_scopes(
        _tenant(auth), agent_id, json.dumps(sorted(scopes)))
    if updated == 0:
        raise HTTPException(status_code=409, detail="no_live_keys")
    audit.record(_tenant(auth), "agent.scopes_updated", agent_id,
                 {"scopes": sorted(scopes), "keys": updated})
    return {"agent_id": agent_id, "scopes": sorted(scopes),
            "keys_updated": updated}


# 8 search / export -----------------------------------------------------

@router.get("/approval-search")
def approval_search(q: str = "", status: str = None,
                    operation: str = None, requested_by: str = None,
                    created_from: str = None, created_to: str = None,
                    limit: int = 200, offset: int = 0,
                    auth=Depends(require_tenant_auth)):
    if status is not None and status not in svc.STATUSES:
        raise HTTPException(status_code=400, detail="unknown_status")
    rows = svc.search(_tenant(auth), q=q, status=status,
                      operation=operation, requested_by=requested_by,
                      created_from=created_from, created_to=created_to,
                      limit=max(1, min(limit, 500)),
                      offset=max(0, offset))
    return {"approvals": rows, "count": len(rows)}


@router.get("/approval-export")
def approval_export(format: str = "json", status: str = None,
                    auth=Depends(require_tenant_auth)):
    rows = svc.search(_tenant(auth), status=status, limit=500)
    audit.record(_tenant(auth), "approval.exported", _tenant(auth),
                 {"format": format, "count": len(rows)})
    if format == "csv":
        cols = ["approval_id", "operation", "target", "status",
                "requested_by", "decided_by", "reason", "decision_reason",
                "created_at", "decided_at", "expires_at", "used"]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        return PlainTextResponse(
            buf.getvalue(), media_type="text/csv",
            headers={"Content-Disposition":
                     "attachment; filename=approvals.csv"})
    if format != "json":
        raise HTTPException(status_code=400, detail="unknown_format")
    return {"approvals": rows, "count": len(rows),
            "exported_at": now_iso()}


# 9 remind ---------------------------------------------------------------

@router.post("/approvals/{approval_id}/remind")
def remind_approval(approval_id: str, auth=Depends(require_tenant_auth)):
    try:
        return svc.remind(_tenant(auth), approval_id)
    except ValueError as exc:
        _err(exc)


# 10 comments / needs_info ----------------------------------------------

def _party_or_403(auth, row):
    if auth.get("auth_kind") != "agent":
        return
    agent = auth.get("agent_id")
    if agent not in (row.get("requested_by"), row.get("assigned_to"),
                     row.get("reviewer_agent_id")):
        raise HTTPException(status_code=403, detail="not_a_party")


@router.post("/approvals/{approval_id}/comments")
def add_comment(approval_id: str, body: dict = Body(...),
                auth=Depends(require_api_key)):
    row = _row_or_404(_tenant(auth), approval_id)
    _party_or_403(auth, row)
    try:
        return svc.add_comment(_tenant(auth), approval_id, _actor(auth),
                               body.get("body"))
    except ValueError as exc:
        _err(exc)


@router.post("/approvals/{approval_id}/needs-info")
def needs_info(approval_id: str, body: dict = Body(...),
               auth=Depends(require_tenant_auth)):
    _row_or_404(_tenant(auth), approval_id)
    try:
        return svc.request_info(_tenant(auth), approval_id, _actor(auth),
                                body.get("body"))
    except ValueError as exc:
        _err(exc)


@router.post("/approvals/{approval_id}/respond")
def respond(approval_id: str, body: dict = Body(...),
            auth=Depends(require_api_key)):
    row = _row_or_404(_tenant(auth), approval_id)
    if auth.get("auth_kind") == "agent" \
            and auth.get("agent_id") != row.get("requested_by"):
        raise HTTPException(status_code=403, detail="not_requester")
    try:
        return svc.respond_info(_tenant(auth), approval_id, _actor(auth),
                                body.get("body"))
    except ValueError as exc:
        _err(exc)


# 11 quorum / delegation --------------------------------------------------

@router.post("/approvals/{approval_id}/quorum")
def set_quorum(approval_id: str, body: dict = Body(...),
               auth=Depends(require_tenant_auth)):
    try:
        return svc.set_quorum(_tenant(auth), approval_id,
                              body.get("quorum_required"))
    except (ValueError, TypeError) as exc:
        _err(exc if isinstance(exc, ValueError)
             else ValueError("quorum_out_of_range"))


@router.post("/approvals/{approval_id}/vote")
def vote(approval_id: str, body: dict = Body(...),
         auth=Depends(require_api_key)):
    if not isinstance(body.get("granted"), bool):
        raise HTTPException(status_code=400, detail="granted_required")
    row = _row_or_404(_tenant(auth), approval_id)
    via = ""
    if auth.get("auth_kind") == "agent":
        agent = auth.get("agent_id")
        if agent == row.get("requested_by"):
            raise HTTPException(status_code=403, detail="self_vote")
        delegator = svc.active_delegate_for(_tenant(auth), agent)
        if delegator:
            via = delegator
        elif agent not in (row.get("assigned_to"),
                           row.get("reviewer_agent_id")):
            raise HTTPException(status_code=403,
                                detail="not_delegate_or_assignee")
    try:
        out = svc.vote_approval(
            _tenant(auth), approval_id, _actor(auth), body["granted"],
            reason=str(body.get("reason") or ""), via_delegate=via)
    except ValueError as exc:
        _err(exc)
    audit.record(_tenant(auth), "approval.voted", approval_id,
                 {"voter": _actor(auth), "granted": body["granted"],
                  "via_delegate": via, "decided": out["decided"]})
    return out


@router.get("/approval-delegates")
def list_delegates(auth=Depends(require_tenant_auth)):
    return {"delegates": db.list_approval_delegates(_tenant(auth))}


@router.post("/approval-delegates")
def create_delegate(body: dict = Body(...),
                    auth=Depends(require_tenant_auth)):
    delegate = str(body.get("delegate_agent_id") or "").strip()
    if not delegate:
        raise HTTPException(status_code=400,
                            detail="delegate_agent_id_required")
    out = db.upsert_approval_delegate(
        _tenant(auth), _actor(auth), delegate, body.get("expires_at"),
        now_iso())
    audit.record(_tenant(auth), "approval.delegate_set", delegate,
                 {"delegator": _actor(auth)})
    return {"delegates": out}


@router.delete("/approval-delegates/{delegate_agent_id}")
def delete_delegate(delegate_agent_id: str,
                    auth=Depends(require_tenant_auth)):
    if not db.delete_approval_delegate(_tenant(auth), _actor(auth),
                                       delegate_agent_id):
        raise HTTPException(status_code=404, detail="not_found")
    return {"removed": True}


# 12 detail / timeline / target -------------------------------------------

@router.get("/approvals/{approval_id}/detail")
def approval_detail(approval_id: str, auth=Depends(require_api_key)):
    row = _row_or_404(_tenant(auth), approval_id)
    _party_or_403(auth, row)
    return svc.approval_detail(_tenant(auth), approval_id)
