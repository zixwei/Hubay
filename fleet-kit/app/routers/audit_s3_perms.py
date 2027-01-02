"""Audit S3 permissions: missing approval operations.

main.py is untouched; the parent wires this router with one
include_router line. Paths that would collide with main's
GET /approvals/{approval_id} use distinct names (/approval-search,
/approval-export) so include order cannot shadow them.

Auth: tenant key decides/manages; agent keys may only withdraw or
answer their own requests and comment on rows they are party to.
"""
import csv
import io
import json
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
    if msg == "already_used":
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
            "all_scopes": sorted(tenant_isolation.SCOPES),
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
    # Admin scope makes an agent credential tenant-admin-equivalent
    # (identity.is_tenant_admin). Only a non-agent tenant admin (the
    # owner session / tenant key) may grant or revoke it: an
    # admin-scope agent can manage ordinary scopes but can never
    # propagate admin to another agent or demote an admin agent.
    if auth.get("auth_kind") == "agent":
        current = set()
        for key in db.list_agent_key_scopes(_tenant(auth), agent_id):
            raw = key.get("scopes")
            if raw:
                try:
                    current |= set(json.loads(raw))
                except (TypeError, ValueError):
                    pass
        if "admin" in scopes or "admin" in current:
            raise HTTPException(
                status_code=403,
                detail="admin_scope_grant_forbidden")
    updated = db.update_agent_key_scopes(
        _tenant(auth), agent_id, json.dumps(sorted(scopes)))
    if updated == 0:
        raise HTTPException(status_code=409, detail="no_live_keys")
    audit.record(_tenant(auth), "agent.scopes_updated", agent_id,
                 {"scopes": sorted(scopes), "keys": updated,
                  "principal": audit.principal(auth)})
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


# 12 detail / timeline / target -------------------------------------------

@router.get("/approvals/{approval_id}/detail")
def approval_detail(approval_id: str, auth=Depends(require_api_key)):
    row = _row_or_404(_tenant(auth), approval_id)
    _party_or_403(auth, row)
    return svc.approval_detail(_tenant(auth), approval_id)
