"""Tenant export / deletion routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /tenants/me/export and
DELETE /tenants/me. No behavior change; observability is imported
under the same alias main.py uses (audit), so the existing
monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse

from app import observability as audit
from app.identity import require_tenant_auth

router = APIRouter()


@router.get("/tenants/me/export")
def export_my_tenant(auth=Depends(require_tenant_auth)):
    """Full export of the caller's own tenant (tenant-admin only).

    The tenant comes from the auth principal; there is no tenant
    parameter to point at another tenant. Secrets export as metadata
    only (values/ciphertext redacted); the manifest carries row
    counts and a sha256 over the canonical payload.
    """
    from app import tenant_export_delete as _ted

    payload = _ted.export_tenant(auth["tenant_id"])
    audit.record(auth["tenant_id"], "tenant.export", auth["tenant_id"],
                 {"total_rows": payload["manifest"]["total_rows"],
                  "shared_file_count":
                      payload["manifest"]["shared_file_count"],
                  "sha256": payload["manifest"]["sha256"],
                  "principal": audit.principal(auth)})
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


@router.delete("/tenants/me")
def delete_my_tenant(body: dict = Body(...),
                     auth=Depends(require_tenant_auth)):
    """Delete the caller's own tenant (tenant-admin only).

    Explicit confirmation: the body must echo the tenant id and the
    word DELETE ({"confirm_tenant_id": ..., "confirm": "DELETE"}).
    Purges every tenant-scoped table and the shared-file bytes,
    revokes sessions and tombstones the tenant key hashes; the
    receipt discloses what is retained (audit tombstone, revocation
    records, backup snapshots until rotation).
    """
    from app import tenant_export_delete as _ted

    if (not isinstance(body, dict)
            or body.get("confirm") != "DELETE"
            or body.get("confirm_tenant_id") != auth["tenant_id"]):
        raise HTTPException(
            status_code=400,
            detail="confirmation required: "
                   "{\"confirm_tenant_id\": <your tenant id>, "
                   "\"confirm\": \"DELETE\"}")
    receipt = _ted.delete_tenant(auth["tenant_id"])
    audit.record(auth["tenant_id"], "tenant.delete", auth["tenant_id"],
                 {"total_rows_purged": receipt["total_rows_purged"],
                  "shared_files_removed": receipt["shared_files_removed"],
                  "sessions_revoked": receipt["sessions_revoked"],
                  "backup_retention_snapshots":
                      _ted.BACKUP_RETENTION_SNAPSHOTS,
                  "principal": audit.principal(auth)})
    return JSONResponse(receipt, headers={"Cache-Control": "no-store"})
