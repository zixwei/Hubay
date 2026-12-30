"""Standing approval-grant routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /approval-grants and
DELETE /approval-grants/{grant_id}. No behavior change; approvals
and observability are imported under the same aliases main.py uses
(approvals_service, audit), so the existing monkeypatch surface
keeps affecting these routes. POST/PATCH /approval-grants already
live in routers/audit_s3_perms.py. See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException

from app import approvals as approvals_service
from app import observability as audit
from app.identity import require_api_key

router = APIRouter()


@router.get("/approval-grants")
def list_approval_grants_route(auth=Depends(require_api_key)):
    if auth.get("auth_kind") != "tenant":
        raise HTTPException(status_code=403, detail="tenant_key_required")
    return {"grants": approvals_service.list_standing_grants(
        auth["tenant_id"])}


@router.delete("/approval-grants/{grant_id}")
def revoke_approval_grant_route(grant_id: str,
                                auth=Depends(require_api_key)):
    if auth.get("auth_kind") != "tenant":
        raise HTTPException(status_code=403, detail="tenant_key_required")
    tenant_id = auth["tenant_id"]
    if not approvals_service.revoke_standing_grant(tenant_id, grant_id):
        raise HTTPException(status_code=404, detail="not_found")
    audit.record(tenant_id, "approvals.standing_grant_revoked",
                 grant_id, {"grant_id": grant_id})
    return {"revoked": True}
