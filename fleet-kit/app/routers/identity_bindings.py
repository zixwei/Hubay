"""Identity bindings route (main.py split, move-only).

Moved verbatim from app/main.py: GET /identity/bindings, a
1-route prefix (the smallest remaining handler span). The shared
_check_identity_ref helper and ACCOUNT_REF_HASH_PATTERN moved
with it and are re-exported from main.py, so the agents identity
handlers keep using the same definitions. No behavior change;
storage is imported under the same alias main.py uses (db), so
the existing monkeypatch surface keeps affecting this route.
"""
import re

from fastapi import APIRouter, Depends, HTTPException, Query

from app import storage as db
from app.identity import require_tenant_auth

router = APIRouter()

ACCOUNT_REF_HASH_PATTERN = r"[0-9a-f]{64}"


def _check_identity_ref(vendor: str, account_ref_hash: str) -> None:
    if vendor not in db.IDENTITY_VENDORS:
        raise HTTPException(
            status_code=400,
            detail="vendor must be one of: " + ", ".join(db.IDENTITY_VENDORS),
        )
    if re.fullmatch(ACCOUNT_REF_HASH_PATTERN, account_ref_hash) is None:
        raise HTTPException(status_code=400, detail="account_ref_hash must be 64 lowercase hex")


@router.get("/identity/bindings")
def list_identity_bindings(vendor: str = Query(...), account_ref_hash: str = Query(...),
                           auth=Depends(require_tenant_auth)):
    """The members this login identity owns in this tenant (bindings in
    force only). Other tenants' bindings are never listed."""
    _check_identity_ref(vendor, account_ref_hash)
    tenant_id = auth["tenant_id"]
    return {
        "vendor": vendor,
        "account_ref_hash": account_ref_hash,
        "bindings": db.list_login_identity_bindings(tenant_id, vendor, account_ref_hash),
    }
