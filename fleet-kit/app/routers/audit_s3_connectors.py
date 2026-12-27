"""Audit S3: Hub connector missing operations (8 items).

1 DELETE /connectors/{id}            5 GET /connectors/{id} (detail,
2 PATCH  /connectors/{id} (edit)       incl. created_at; UI refresh)
3 POST   /connectors/{id}/test       6 GET /connectors/{id}/history
   (ssrf_guard probe, persists       7 POST /connectors/{id}/reauth
   last_checked_at)                    (vault reference NAME only)
4 GET    /connectors?q=&status=&     8 GET /connectors/export +
   vendor=&api_type=&limit=&offset=    POST /connectors/import

Wiring (main session): include this router BEFORE the legacy
GET /connectors and GET /connectors/{connector_id} routes in main.py
(e.g. with the other include_router calls near the top), otherwise
FastAPI matches the legacy routes first and /connectors/export is
swallowed as a connector_id. Writes are tenant-auth only, like
register/enable/disable; reads accept any key in the tenant.
Cross-tenant ids are 404, never 403.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from app import connectors as connector_service
from app import observability as audit
from app.identity import require_api_key, require_tenant_auth

router = APIRouter()


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except connector_service.ConnectorNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _audit(auth, action, target, detail=None):
    audit.record(auth["tenant_id"], action, target,
                 {**(detail or {}), "principal": audit.principal(auth)})


# 4: search / filter / pagination. NOTE: envelope shape
# {connectors, total, limit, offset} replaces the legacy bare list
# when this router is wired in; the app reads it via the generic
# api_client.get (connectors_page.dart).
@router.get("/connectors")
def list_connectors(q: str = "", status: str = "", vendor: str = "",
                    api_type: str = "",
                    limit: int = Query(50, ge=1, le=200),
                    offset: int = Query(0, ge=0),
                    auth=Depends(require_api_key)):
    return _call(connector_service.search_connectors, auth["tenant_id"],
                 q=q, status=status, vendor=vendor, api_type=api_type,
                 limit=limit, offset=offset)


# 8a: export. Declared before /connectors/{connector_id}.
@router.get("/connectors/export")
def export_connectors(auth=Depends(require_tenant_auth)):
    bundle = connector_service.export_connectors(auth["tenant_id"])
    _audit(auth, "connector.export", auth["tenant_id"],
           {"count": len(bundle["connectors"])})
    return bundle


# 8b: import an export bundle (or {"connectors": [...], "mode": ...}).
@router.post("/connectors/import")
def import_connectors(body: dict = Body(...),
                      auth=Depends(require_tenant_auth)):
    items = body.get("connectors")
    if items is None and isinstance(body.get("items"), list):
        items = body["items"]
    result = _call(connector_service.import_connectors,
                   auth["tenant_id"], items,
                   mode=str(body.get("mode") or "skip"))
    _audit(auth, "connector.import", auth["tenant_id"], {
        "created": result["created"], "updated": result["updated"],
        "skipped": result["skipped"]})
    return result


# 5: detail (row carries created_at / updated_at / last_checked_at).
@router.get("/connectors/{connector_id}")
def get_connector(connector_id: str, auth=Depends(require_api_key)):
    connector = connector_service.get_connector(
        connector_id, tenant_id=auth["tenant_id"])
    if not connector:
        raise HTTPException(
            status_code=404,
            detail=f"connector {connector_id} not found")
    return connector


class ConnectorPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor: str | None = None
    api_type: str | None = None
    protocol_version: str | None = None
    sdk_version: str | None = None
    connector_version: str | None = None
    auth_method: str | None = None
    endpoint: str | None = None
    test_evidence: str | None = None
    known_limits: str | None = None


# 2: edit (partial; connector_id/status/vault_ref are not patchable).
@router.patch("/connectors/{connector_id}")
def patch_connector(connector_id: str, body: ConnectorPatchIn,
                    auth=Depends(require_tenant_auth)):
    fields = body.model_dump(exclude_unset=True)
    connector = _call(connector_service.update_connector,
                      auth["tenant_id"], connector_id, fields)
    _audit(auth, "connector.update", connector_id,
           {"fields": sorted(fields)})
    return connector


# 1: delete.
@router.delete("/connectors/{connector_id}")
def delete_connector(connector_id: str,
                     auth=Depends(require_tenant_auth)):
    result = _call(connector_service.delete_connector,
                   auth["tenant_id"], connector_id)
    _audit(auth, "connector.delete", connector_id)
    return result


# 3: health test (ssrf_guard probe; outcome persisted, failure is a
# 200 result with ok=false, not an HTTP error).
@router.post("/connectors/{connector_id}/test")
def test_connector(connector_id: str, auth=Depends(require_tenant_auth)):
    result = _call(connector_service.test_connector,
                   auth["tenant_id"], connector_id)
    _audit(auth, "connector.test", connector_id,
           {"ok": result["ok"], "error": result["error"]})
    return result


# 6: history (registered/status/updated/tested/reauth/imported/deleted).
@router.get("/connectors/{connector_id}/history")
def connector_history(connector_id: str,
                      limit: int = Query(50, ge=1, le=200),
                      offset: int = Query(0, ge=0),
                      auth=Depends(require_api_key)):
    return _call(connector_service.connector_history, auth["tenant_id"],
                 connector_id, limit=limit, offset=offset)


class ConnectorReauthIn(BaseModel):
    # Only a secret-vault reference name is accepted; there is
    # deliberately no field that could carry a secret value.
    model_config = ConfigDict(extra="forbid")

    vault_ref: str
    auth_method: str | None = None


# 7: reauth by vault reference name (entry must exist in the vault).
@router.post("/connectors/{connector_id}/reauth")
def reauth_connector(connector_id: str, body: ConnectorReauthIn,
                     auth=Depends(require_tenant_auth)):
    connector = _call(connector_service.reauth_connector,
                      auth["tenant_id"], connector_id, body.vault_ref,
                      auth_method=body.auth_method)
    _audit(auth, "connector.reauth", connector_id,
           {"vault_ref": connector["vault_ref"]})
    return connector
