"""Import route (main.py split, move-only).

Moved verbatim from app/main.py: POST /import, a 1-route prefix.
No behavior change; thin_client, storage and observability are
imported under the same aliases main.py uses (thin_client_service,
db, audit), so the existing monkeypatch surface keeps affecting
this route.
"""
from fastapi import APIRouter, Body, Depends, HTTPException

from app import _p0_path  # noqa: F401  (repo-root octopus package on sys.path)
from app import observability as audit
from app import storage as db
from app import thin_client as thin_client_service
from app.identity import require_tenant_auth
from octopus.fleet.constants import RESERVED_AGENT_IDS

router = APIRouter()


@router.post("/import")
def import_thin_client_package(body: dict = Body(...),
                               auth=Depends(require_tenant_auth)):
    """P7 (#x892lb): import one retired embedded-Hub export package.

    Tenant-auth only; the version/sync-protocol gate middleware has
    already refused too-old clients with 426. Manifest validation
    (seven categories, counts, sha256) runs before any write, so a
    mismatch aborts with no half import. Re-importing the same
    package is idempotent; imported agents land Pending (non-Active)
    awaiting re-redeem. The import event joins the cloud audit chain
    linked to the source package sha256; if recording it fails, an
    idempotent retry records it then.
    """
    try:
        package = thin_client_service.validate_package(
            body, tenant_id=auth["tenant_id"],
            reserved_agent_ids=RESERVED_AGENT_IDS)
    except thin_client_service.ThinClientError as e:
        raise HTTPException(status_code=422, detail=e.code)
    with db.connect() as conn:
        result = thin_client_service.import_package(
            conn, tenant_id=auth["tenant_id"], package=package,
            now_iso=db.now_iso())
    if result.pop("needs_audit"):
        audit.record(
            auth["tenant_id"], "thin_client.import",
            result["package_sha256"],
            {"package_sha256": result["package_sha256"],
             "counts": result["counts"], "status": result["status"],
             "principal": audit.principal(auth)})
        with db.connect() as conn:
            thin_client_service.mark_audit_recorded(
                conn, tenant_id=auth["tenant_id"],
                package_sha256=result["package_sha256"])
    return result
