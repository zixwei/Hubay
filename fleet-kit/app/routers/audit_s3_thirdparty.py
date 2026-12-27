"""Audit-s3 third-party missing operations: Hub-side routes.

Only the routes main.py does not already own live here, so
including this router never shadows an existing /oauth route:

- GET  /oauth/{provider}/secret-switch   switch status (#7)
- POST /internal/oauth/token             agent token read (#8)

The other six operations already have Hub routes in main.py
(bindings, DELETE binding, refresh, paste-token,
advanced-credential, secret-switch/secret-rollback POSTs);
audit-s3 wires them into the client instead of duplicating
them here. main.py is untouched by this change: the parent
wires this router with one include_router line (or install()).

Token read contract (#8): tenant identity comes only from the
authenticated principal (agent key or tenant key in the same
tenant; cross-tenant is indistinguishable 404 oauth_not_bound).
Body is {provider, account, write}; write must be a JSON bool.
Only the access token is returned -- the refresh token never
leaves the Hub -- with no-store/no-referrer heads, an audit
record that carries no token, and OAuthError codes mapped
verbatim ({detail, error, needs_reauth}) so consumers branch
on codes, not prose.
"""
from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from app import oauth_hub as oauth_service
from app import observability as audit
from app.identity import require_api_key, require_tenant_auth

router = APIRouter()

_NO_STORE = {"Cache-Control": "no-store",
             "Referrer-Policy": "no-referrer"}


def _error(exc):
    return JSONResponse(
        {"detail": exc.code, "error": exc.code,
         "needs_reauth": exc.code == "oauth_reauth_required"},
        status_code=exc.status, headers=_NO_STORE)


def _audit_hook(action, principal, extra=None):
    def hook(tenant_id, provider, account):
        detail = {"account": account, "principal": principal}
        if extra:
            detail.update(extra)
        audit.record(tenant_id, action, provider, detail)
    return hook


@router.get("/oauth/{provider}/secret-switch")
def oauth_secret_switch_status(provider: str,
                               auth=Depends(require_tenant_auth)):
    """Admin-only status read: window/rollback state, never a
    secret value or hash (see oauth_hub.secret_switch_status)."""
    try:
        result = oauth_service.secret_switch_status(provider)
    except oauth_service.OAuthError as exc:
        return _error(exc)
    return JSONResponse(result, headers=_NO_STORE)


@router.post("/internal/oauth/token")
def internal_oauth_token(body: dict = Body(...),
                         auth=Depends(require_api_key)):
    provider = body.get("provider")
    account = body.get("account")
    write = body.get("write", False)
    if not isinstance(provider, str) or not provider \
            or not isinstance(account, str) or not account \
            or not isinstance(write, bool):
        return _error(oauth_service.OAuthError(
            "oauth_token_request_invalid", 400))
    principal = audit.principal(auth)
    try:
        result = oauth_service.get_token_for_agent(
            auth["tenant_id"], provider, account, write=write,
            audit_hook=_audit_hook(
                "oauth.token_issue", principal, {"write": write}),
            refresh_audit_hook=_audit_hook(
                "oauth.refresh", principal),
            replay_audit_hook=_audit_hook(
                "oauth.refresh_replay_revoked", principal))
    except oauth_service.OAuthError as exc:
        return _error(exc)
    return JSONResponse(result, headers=_NO_STORE)


def install(app):
    """One-line wiring for the parent (main.py stays untouched
    in this change): install(app) == include_router(router)."""
    app.include_router(router)
    return app
