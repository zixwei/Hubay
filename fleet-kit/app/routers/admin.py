"""Admin session route (main.py split, move-only).

Moved verbatim from app/main.py: POST /admin/sessions/revoke-all, a
1-route prefix (the smallest remaining handler in the PR1 inventory).
No behavior change; observability is imported under the same alias
main.py uses (audit), so the existing monkeypatch surface
(main.audit.record) keeps affecting this route.
"""
from fastapi import APIRouter, Depends

from app import observability as audit
from app.identity import require_tenant_auth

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
