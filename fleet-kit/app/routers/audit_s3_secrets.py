"""Audit S3 secret-vault management routes (tenant/admin key only).

New endpoints beside the existing /secrets routes in app.main
(which this module does not touch; main must include_router it):

  PATCH  /secrets/{name}/metadata            note + tags
  PATCH  /secrets/{name}/enabled             disable / enable
  PUT    /secrets/{name}/grants/{agent_id}   one member's grant,
                                             optional expires_at
                                             (temporary grant)
  DELETE /secrets/{name}/grants/{agent_id}   revoke one member
  GET    /secrets/{name}/versions            version history
  POST   /secrets/{name}/versions/{v}/rollback
  GET    /secrets/trash/list                 trash (soft-deleted)
  POST   /secrets/{name}/restore             trash -> active
  DELETE /secrets/{name}/purge               permanent, trash only
  GET    /secrets/{name}/audit               per-secret audit +
                                             last_accessed_*

Every path has two+ segments after /secrets, so none can shadow
GET/DELETE /secrets/{name} for a legal secret name (names carry
no slash) regardless of include order -- same trick as
/secrets/expiry/reminders. Bodies are untyped dicts: a pydantic
422 echoes offending input, and vault-adjacent input must never
be echoed; error details are fixed codes. Mutations audit by
name only, never values.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app import observability as audit
from app import secret_vault as vault_service
from app.identity import require_tenant_auth

router = APIRouter(tags=["secrets-audit-s3"])

_ERROR_STATUS = {
    "invalid_secret_name": 400,
    "invalid_secret_value": 400,
    "invalid_agent_id": 400,
    "invalid_metadata": 400,
    "invalid_enabled": 400,
    "invalid_grant_expiry": 400,
    "unknown_agent": 400,
    "hub_only_secret": 400,
    "managed_secret": 400,
    "secret_not_found": 404,
    "secret_grant_not_found": 404,
    "secret_version_not_found": 404,
    "secret_in_trash": 409,
    "secret_not_in_trash": 409,
    "secret_vault_unavailable": 503,
    "secret_decrypt_failed": 503,
}


def _http(exc: vault_service.VaultError) -> HTTPException:
    code = str(exc)
    return HTTPException(
        status_code=_ERROR_STATUS.get(code, 400), detail=code)


def _call(fn, *args):
    try:
        return fn(*args)
    except vault_service.VaultError as exc:
        raise _http(exc) from None


def _record(auth, action, name, detail=None):
    audit.record(auth["tenant_id"], action, name,
                 {**(detail or {}),
                  "principal": audit.principal(auth)})


@router.patch("/secrets/{name}/metadata")
def patch_secret_metadata(name: str, body: dict = Body(default=None),
                          auth=Depends(require_tenant_auth)):
    body = body if isinstance(body, dict) else {}
    keep = vault_service.METADATA_KEEP
    meta = _call(vault_service.update_metadata, auth["tenant_id"], name,
                 body.get("note", keep), body.get("tags", keep))
    _record(auth, "secret.metadata", name,
            {"tags": meta["tags"], "has_note": bool(meta["note"])})
    return meta


@router.patch("/secrets/{name}/enabled")
def patch_secret_enabled(name: str, body: dict = Body(default=None),
                         auth=Depends(require_tenant_auth)):
    body = body if isinstance(body, dict) else {}
    meta = _call(vault_service.set_enabled, auth["tenant_id"], name,
                 body.get("enabled"))
    _record(auth, "secret.enabled" if meta["enabled"]
            else "secret.disabled", name, {"enabled": meta["enabled"]})
    return meta


@router.put("/secrets/{name}/grants/{agent_id}")
def put_secret_grant(name: str, agent_id: str,
                     body: dict = Body(default=None),
                     auth=Depends(require_tenant_auth)):
    body = body if isinstance(body, dict) else {}
    # Absent expires_at = permanent grant (same as explicit null).
    meta = _call(vault_service.set_grant_expiry, auth["tenant_id"],
                 name, agent_id, body.get("expires_at"))
    grant = next((g for g in meta["grants"]
                   if g["agent_id"] == agent_id), {})
    _record(auth, "secret.grants", name,
            {"agent_id": agent_id,
             "grant_expires_at": grant.get("expires_at")})
    return meta


@router.delete("/secrets/{name}/grants/{agent_id}")
def delete_secret_grant(name: str, agent_id: str,
                        auth=Depends(require_tenant_auth)):
    meta = _call(vault_service.remove_grant, auth["tenant_id"],
                 name, agent_id)
    _record(auth, "secret.grants", name,
            {"agent_id": agent_id, "revoked": True})
    return meta


@router.get("/secrets/{name}/versions")
def get_secret_versions(name: str, auth=Depends(require_tenant_auth)):
    return _call(vault_service.list_versions, auth["tenant_id"], name)


@router.post("/secrets/{name}/versions/{version}/rollback")
def rollback_secret_version(name: str, version: int,
                            auth=Depends(require_tenant_auth)):
    meta = _call(vault_service.rollback_version, auth["tenant_id"],
                 name, version)
    _record(auth, "secret.rollback", name,
            {"from_version": version, "to_version": meta["version"]})
    return meta


@router.get("/secrets/trash/list")
def list_secret_trash(auth=Depends(require_tenant_auth)):
    return {"secrets": vault_service.list_trash(auth["tenant_id"])}


@router.post("/secrets/{name}/restore")
def restore_secret(name: str, auth=Depends(require_tenant_auth)):
    meta = _call(vault_service.restore_secret, auth["tenant_id"], name)
    _record(auth, "secret.restore", name)
    return meta


@router.delete("/secrets/{name}/purge")
def purge_secret(name: str, auth=Depends(require_tenant_auth)):
    result = _call(vault_service.purge_secret, auth["tenant_id"], name)
    _record(auth, "secret.purge", name)
    return result


@router.get("/secrets/{name}/audit")
def get_secret_audit(name: str,
                     limit: int = Query(100, ge=1, le=500),
                     auth=Depends(require_tenant_auth)):
    return _call(vault_service.secret_audit, auth["tenant_id"],
                 name, limit)
