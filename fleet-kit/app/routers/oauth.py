"""OAuth routes (main.py split, move-only).

Moved verbatim from app/main.py: POST /oauth/{provider}/start,
GET /oauth/{provider}/callback, GET /oauth/providers,
GET /oauth/bindings, POST /oauth/{provider}/paste-token,
POST /oauth/{provider}/advanced-credential,
POST /oauth/{provider}/secret-switch,
POST /oauth/{provider}/secret-rollback,
POST /oauth/{provider}/refresh, DELETE /oauth/{provider}/binding,
plus OAuthStartIn/OAuthPasteIn/OAuthSecretSwitchIn/
OAuthSecretRollbackIn models and _oauth_http/_oauth_audit_hook
helpers and _OAUTH_NO_STORE (main.py re-exports them;
_oauth_audit_hook is also used by the oauth refresh startup
loop in main.py). No behavior change; audit/oauth_service are
imported under the same aliases main.py uses, so the existing
monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import oauth_hub as oauth_service
from app import observability as audit
from app.identity import require_tenant_auth

router = APIRouter()


# --- Secret vault (docs/secret-vault.md) ---

_OAUTH_NO_STORE = {"Cache-Control": "no-store",
                   "Referrer-Policy": "no-referrer"}


def _oauth_http(exc):
    return HTTPException(status_code=exc.status, detail=exc.code,
                         headers=_OAUTH_NO_STORE)


def _oauth_audit_hook(action, principal=None):
    def hook(tenant_id, provider, account):
        detail = {"account": account}
        if principal is not None:
            detail["principal"] = principal
        audit.record(tenant_id, action, provider, detail)
    return hook


class OAuthStartIn(BaseModel):
    redirect_uri: object = None


class OAuthPasteIn(BaseModel):
    account: object = None
    token: object = None


@router.post("/oauth/{provider}/start")
def oauth_start(provider: str, body: OAuthStartIn,
                auth=Depends(require_tenant_auth)):
    try:
        # Audit-before-commit inside start(): an audit failure is
        # 503 oauth_audit_failed with no state row minted.
        url, session = oauth_service.start(
            auth["tenant_id"], provider, body.redirect_uri,
            audit_hook=_oauth_audit_hook(
                "oauth.start", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    resp = JSONResponse({"authorize_url": url},
                        headers=_OAUTH_NO_STORE)
    resp.set_cookie(oauth_service.SESSION_COOKIE, session,
                    max_age=oauth_service.STATE_TTL_SECONDS,
                    httponly=True, samesite="lax", path="/oauth/")
    return resp


@router.get("/oauth/{provider}/callback")
def oauth_callback(provider: str, request: Request,
                   code: str = "", state: str = ""):
    # Query carries code/state: never logged, never echoed. Errors
    # return fixed codes with the same no-store/no-referrer heads.
    try:
        result = oauth_service.callback(
            provider, code, state,
            request.cookies.get(oauth_service.SESSION_COOKIE, ""),
            oauth_service.admin_still_valid,
            audit_hook=_oauth_audit_hook("oauth.bind"))
    except oauth_service.OAuthError as exc:
        return JSONResponse({"detail": exc.code},
                            status_code=exc.status,
                            headers=_OAUTH_NO_STORE)
    resp = JSONResponse({"bound": True, "provider": provider,
                         "account": result["account"]},
                        headers=_OAUTH_NO_STORE)
    resp.delete_cookie(oauth_service.SESSION_COOKIE, path="/oauth/")
    return resp


@router.get("/oauth/providers")
def oauth_providers(auth=Depends(require_tenant_auth)):
    return JSONResponse(
        {"providers": [oauth_service.provider_status(name)
                       for name in oauth_service.PROVIDERS]},
        headers=_OAUTH_NO_STORE)


@router.get("/oauth/bindings")
def oauth_bindings(auth=Depends(require_tenant_auth)):
    return JSONResponse(
        {"bindings": oauth_service.list_bindings(auth["tenant_id"])},
        headers=_OAUTH_NO_STORE)


@router.post("/oauth/{provider}/paste-token")
def oauth_paste(provider: str, body: OAuthPasteIn,
                auth=Depends(require_tenant_auth)):
    try:
        result = oauth_service.paste_token(
            auth["tenant_id"], provider,
            body.account if isinstance(body.account, str) else "",
            body.token if isinstance(body.token, str) else "",
            audit_hook=_oauth_audit_hook(
                "oauth.paste_bind", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)


@router.post("/oauth/{provider}/advanced-credential")
def oauth_advanced(provider: str, body: OAuthPasteIn,
                   auth=Depends(require_tenant_auth)):
    # B-WIRE/C5: long-term credential advanced fallback, Hub
    # envelope only, never presented as OAuth-connected.
    try:
        result = oauth_service.advanced_credential(
            auth["tenant_id"], provider,
            body.account if isinstance(body.account, str) else "",
            body.token if isinstance(body.token, str) else "",
            audit_hook=_oauth_audit_hook(
                "oauth.advanced_bind", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)


class OAuthSecretSwitchIn(BaseModel):
    old_secret: object = None
    new_secret: object = None


@router.post("/oauth/{provider}/secret-switch")
def oauth_secret_switch(provider: str, body: OAuthSecretSwitchIn,
                        auth=Depends(require_tenant_auth)):
    # B-C7: record 72h dual-read window (hashes only) + audit.
    try:
        result = oauth_service.begin_secret_switch(
            provider,
            body.old_secret if isinstance(body.old_secret, str)
            else "",
            body.new_secret if isinstance(body.new_secret, str)
            else "",
            audit.principal(auth),
            audit_hook=_oauth_audit_hook(
                "oauth.secret_switch", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)


class OAuthSecretRollbackIn(BaseModel):
    secret: object = None


@router.post("/oauth/{provider}/secret-rollback")
def oauth_secret_rollback(provider: str,
                          body: OAuthSecretRollbackIn,
                          auth=Depends(require_tenant_auth)):
    # B-C7 r2: explicit rollback route; inside the 72h window
    # only, audited, refused outside (reissue instead).
    try:
        result = oauth_service.rollback_secret(
            provider,
            body.secret if isinstance(body.secret, str) else "",
            audit_hook=_oauth_audit_hook(
                "oauth.secret_rollback", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)


@router.post("/oauth/{provider}/refresh")
def oauth_refresh(provider: str, body: OAuthPasteIn,
                  auth=Depends(require_tenant_auth)):
    try:
        result = oauth_service.refresh(
            auth["tenant_id"], provider,
            body.account if isinstance(body.account, str) else "",
            audit_hook=_oauth_audit_hook(
                "oauth.refresh", audit.principal(auth)),
            replay_audit_hook=_oauth_audit_hook(
                "oauth.refresh_replay_revoked",
                audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)


@router.delete("/oauth/{provider}/binding")
def oauth_disconnect(provider: str, account: str = "",
                     auth=Depends(require_tenant_auth)):
    try:
        result = oauth_service.disconnect(
            auth["tenant_id"], provider, account,
            audit_hook=_oauth_audit_hook(
                "oauth.unbind", audit.principal(auth)))
    except oauth_service.OAuthError as exc:
        raise _oauth_http(exc)
    return JSONResponse(result, headers=_OAUTH_NO_STORE)
