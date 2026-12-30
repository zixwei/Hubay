"""Admin session route (main.py split, move-only).

Moved verbatim from app/main.py: POST /admin/sessions/revoke-all, a
1-route prefix (the smallest remaining handler in the PR1 inventory).
No behavior change; observability is imported under the same alias
main.py uses (audit), so the existing monkeypatch surface
(main.audit.record) keeps affecting this route.
"""
from fastapi import APIRouter, Depends, HTTPException

from app import observability as audit
from app.identity import require_operator_auth, require_tenant_auth

router = APIRouter()


@router.post("/admin/sessions/revoke-all")
def revoke_all_browser_sessions(auth=Depends(require_tenant_auth)):
    from app import browser_sessions as _bs
    n = _bs.revoke_all(auth["tenant_id"], reason="admin_revoke_all")
    try:
        audit.record(auth["tenant_id"], "session.revoke_all",
                     auth["tenant_id"], {"revoked": n})
    except Exception:
        pass
    return {"revoked": n}


@router.post("/ops/backup/b2-restore-check")
def ops_backup_b2_restore_check(body: dict,
                                auth=Depends(require_operator_auth)):
    """Operator-only offsite restore spot-check: download the named B2
    backup + manifest, verify, restore into a temp DB, report counts.
    The live database is never overwritten."""
    from app import backup_b2

    key = str((body or {}).get("key") or "")
    try:
        result = backup_b2.restore_check(key)
    except backup_b2.B2Error as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record("sys:operator", "ops.backup.b2_restore_check", key,
                 {"ok": result["ok"]})
    return result
