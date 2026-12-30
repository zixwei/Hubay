"""Tenant-key route (main.py split, move-only).

Moved verbatim from app/main.py: POST /tenant-key/rotate, a
1-route prefix (the smallest remaining handler). No behavior
change; config and audit are imported under the same aliases
main.py uses (config, audit), so the existing monkeypatch
surface keeps affecting this route.
"""
from fastapi import APIRouter, Depends, HTTPException

from app import config
from app import observability as audit
from app.identity import require_tenant_auth

router = APIRouter()


@router.post("/tenant-key/rotate")
def rotate_tenant_key(auth=Depends(require_tenant_auth)):
    """One-click tenant key rotation for the desktop: generates a fresh
    tenant key, revokes every earlier tenant key for this tenant, and
    returns the new key once to this authenticated request. The desktop
    writes it to secure storage; it is never shown or logged."""
    if auth.get("auth_kind") != "tenant":
        raise HTTPException(status_code=403, detail="tenant key required")
    from app import identity as _identity
    from app import tenant_key_rotate as _tkr

    tenant_id = auth["tenant_id"]
    env_hashes = [
        h for h, t in _identity._hashed_entries(_identity._tenant_key_map())
        if t == tenant_id
    ]
    single = _identity._single_key_hash()
    if single and tenant_id == config.DEFAULT_TENANT:
        env_hashes.append(single)
    new_key = _tkr.rotate(tenant_id, env_hashes, pepper=_identity._pepper())
    audit.record(tenant_id, "tenant_key.rotate", tenant_id,
                 {"principal": audit.principal(auth)})
    return {"tenant_id": tenant_id, "tenant_key": new_key}
