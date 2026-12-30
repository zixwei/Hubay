"""Auth routes (main.py split, move-only).

Moved verbatim from app/main.py: browser-session routes
(POST/GET/DELETE /auth/session, POST /auth/session/exchange,
POST /auth/session/rotate) and login-identity routes
(GET /auth/login/providers, POST /auth/login/challenge,
POST /auth/login/{provider}/start,
GET /auth/login/{provider}/callback, POST /auth/login/exchange,
GET /auth/login/pending, POST /auth/login/approve), plus the
_session_response/_mint_session/_login_* helpers and
_LOGIN_HEADERS (only used by these routes; main.py re-exports
them). No behavior change; audit is imported under the same
alias main.py uses, so the existing monkeypatch surface keeps
affecting these routes. See docs/code-map.md.
"""
import os

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app import observability as audit
from app.identity import require_tenant_auth

router = APIRouter()


# --- P2 (#q4hrx1) browser sessions -------------------------------------
def _session_response(tenant_id, token, csrf, kicked):
    resp = JSONResponse({"tenant_id": tenant_id, "role": "tenant_admin",
                         "csrf_token": csrf, "kicked_sessions": len(kicked)})
    from app import browser_sessions as _bs
    resp.headers["set-cookie"] = _bs.cookie_header(token)
    return resp


def _mint_session(request, auth):
    from app import browser_sessions as _bs
    token, csrf, kicked = _bs.create_session(
        auth["tenant_id"], ua=request.headers.get("user-agent", ""))
    try:
        audit.record(auth["tenant_id"], "session.created", auth["tenant_id"],
                     {"kicked": len(kicked)})
    except Exception:
        pass
    return _session_response(auth["tenant_id"], token, csrf, kicked)


@router.post("/auth/session")
def create_browser_session(request: Request, auth=Depends(require_tenant_auth)):
    """Login: tenant key (header, never stored by PWA) -> session cookie."""
    if auth.get("auth_kind") == "session":
        raise HTTPException(status_code=403, detail="already a session")
    return _mint_session(request, auth)


@router.post("/auth/session/exchange")
def exchange_browser_session(request: Request,
                             auth=Depends(require_tenant_auth)):
    """Migration: valid unrevoked tenant key -> session, then the old
    key is tombstoned. Rate: IP 10/min, tenant 30/min; over-limit
    creates no session and does not revoke the key."""
    from app import browser_sessions as _bs
    from app.identity import keyhash as _kh

    if auth.get("auth_kind") == "session":
        raise HTTPException(status_code=403, detail="already a session")
    ip = request.client.host if request.client else "unknown"
    if not _bs.exchange_limiter.allow(f"ip:{ip}", _bs.EXCHANGE_IP_LIMIT):
        raise HTTPException(status_code=429, detail="exchange rate limited")
    if not _bs.exchange_limiter.allow(
            f"tenant:{auth['tenant_id']}", _bs.EXCHANGE_TENANT_LIMIT):
        raise HTTPException(status_code=429, detail="exchange rate limited")
    resp = _mint_session(request, auth)
    presented = request.headers.get("x-api-key") or ""
    hashes = list(_kh.presented_hashes(
        presented, os.environ.get(_kh.PEPPER_ENV, "")).values()) \
        if presented else []
    _bs.tombstone_tenant_key(hashes, auth["tenant_id"])
    try:
        audit.record(auth["tenant_id"], "session.exchanged",
                     auth["tenant_id"], {"old_key_revoked": bool(hashes)})
    except Exception:
        pass
    return resp


@router.get("/auth/session")
def current_browser_session(request: Request):
    from app import browser_sessions as _bs
    from app.identity import _session_auth
    # Same layer as every session route: stop revokes + 401, no touch
    # during stop (#381 B-STOP-SSE).
    if _session_auth(request) is None:
        raise HTTPException(status_code=401, detail="invalid or expired session")
    token = _bs.session_token_from_scope(request.scope) or ""
    sess = request.state.session
    return {"tenant_id": sess["tenant_id"], "role": sess["role"],
            "csrf_token": _bs.csrf_for(token),
            "session_epoch": sess["session_epoch"],
            "role_epoch": sess["role_epoch"],
            "absolute_deadline": sess["absolute_deadline"]}


@router.delete("/auth/session")
def delete_browser_session(request: Request):
    from app import browser_sessions as _bs
    token = _bs.session_token_from_scope(request.scope) or ""
    sess = _bs.validate_session(token, touch=False)
    _bs.revoke_session(token, reason="logout")
    if sess:
        try:
            audit.record(sess["tenant_id"], "session.revoked",
                         sess["tenant_id"], {"reason": "logout"})
        except Exception:
            pass
    resp = JSONResponse({"revoked": True})
    resp.headers["set-cookie"] = _bs.clear_cookie_header()
    return resp


@router.post("/auth/session/rotate")
def rotate_browser_session(request: Request):
    from app import browser_sessions as _bs
    token = _bs.session_token_from_scope(request.scope) or ""
    out = _bs.rotate_session(token, ua=request.headers.get("user-agent", ""))
    if out is None:
        raise HTTPException(status_code=401, detail="invalid or expired session")
    new_token, csrf, kicked = out
    sess = _bs.validate_session(new_token, touch=False)
    return _session_response(sess["tenant_id"], new_token, csrf, kicked)


# --- Google + ChatGPT login identity (login-identity-design C1-C8) --
# Every login response (success or error) carries no-store +
# no-referrer; errors are JSONResponse, never raised, so no
# error branch can drop the headers. The headers middleware
# covers middleware refusals/500s on /auth/login/* too.
_LOGIN_HEADERS = {"Cache-Control": "no-store",
                  "Referrer-Policy": "no-referrer"}


def _login_error(code, status):
    return JSONResponse({"detail": code}, status_code=status,
                        headers=_LOGIN_HEADERS)


def _login_body(body):
    return body if isinstance(body, dict) else None


def _login_session(request, intent):
    """Session for login routes. intent=login: a stale/invalid
    session is ignored (treated as none, first login must not
    deadlock); intent=link: it refuses. Returns (sess, error)."""
    from app.identity import _session_auth
    try:
        return _session_auth(request), None
    except Exception:
        if intent == "link":
            return None, _login_error("login_link_requires_session", 403)
        return None, None


def _login_owner(request):
    """Approve/pending are owner-only: live session with
    role=tenant_admin (auth_kind=session). Tenant/agent keys and
    member sessions get 403."""
    from app.identity import _session_auth
    try:
        sess = _session_auth(request)
    except Exception:
        sess = None
    if not sess or sess.get("auth_kind") != "session" or \
            sess.get("role") != "tenant_admin":
        return None
    return sess


@router.get("/auth/login/providers")
def login_providers():
    from app import login_identity as _li
    return JSONResponse(
        {"providers": [_li.provider_status(p) for p in _li.PROVIDERS]},
        headers=_LOGIN_HEADERS)


@router.post("/auth/login/challenge")
def login_challenge(request: Request, body=Body(...)):
    from app import login_identity as _li
    body = _login_body(body)
    if body is None:
        return _login_error("login_field_invalid", 400)
    intent = body.get("intent")
    sess, err = _login_session(request, intent)
    if err is not None:
        return err
    tenant_id = body.get("tenant_id")
    if intent == "link":
        # Link challenges pin the session tenant, never a
        # client-asserted one.
        tenant_id = (sess or {}).get("tenant_id")
    try:
        out = _li.issue_challenge(
            body.get("purpose"), body.get("provider"), intent,
            tenant_id=tenant_id,
            exchange_code=body.get("exchange_code"))
    except _li.LoginError as e:
        return _login_error(e.code, e.status)
    return JSONResponse(out, headers=_LOGIN_HEADERS)


@router.post("/auth/login/{provider}/start")
def login_start(provider: str, request: Request, body=Body(...)):
    from app import login_identity as _li
    body = _login_body(body)
    if body is None:
        return _login_error("login_field_invalid", 400)
    intent = body.get("intent", "login")
    sess, err = _login_session(request, intent)
    if err is not None:
        return err
    try:
        url, cookie = _li.start(
            provider, intent,
            body.get("desktop_pubkey"), body.get("challenge"),
            body.get("signature"),
            tenant_id=body.get("tenant_id"),
            session_tenant=(sess or {}).get("tenant_id"))
    except _li.LoginError as e:
        return _login_error(e.code, e.status)
    resp = JSONResponse({"authorize_url": url}, headers=_LOGIN_HEADERS)
    resp.headers["set-cookie"] = (
        f"{_li.COOKIE_NAME}={cookie}; HttpOnly; Secure; "
        "SameSite=Lax; Path=/auth/login")
    return resp


@router.get("/auth/login/{provider}/callback")
def login_callback(provider: str, request: Request, code: str = "",
                   state: str = ""):
    from app import login_identity as _li
    cookie = request.cookies.get(_li.COOKIE_NAME, "")
    try:
        out = _li.callback(provider, code, state, cookie)
        resp = JSONResponse(out, headers=_LOGIN_HEADERS)
    except _li.LoginError as e:
        resp = _login_error(e.code, e.status)
    # Transaction cookie dies with the callback, success or error.
    resp.headers["set-cookie"] = (
        f"{_li.COOKIE_NAME}=; HttpOnly; Secure; SameSite=Lax; "
        "Path=/auth/login; Max-Age=0")
    return resp


@router.post("/auth/login/exchange")
def login_exchange(body=Body(...)):
    from app import login_identity as _li
    body = _login_body(body)
    if body is None:
        return _login_error("login_field_invalid", 400)
    try:
        out = _li.exchange(
            body.get("exchange_code"), body.get("desktop_pubkey"),
            body.get("challenge"), body.get("signature"))
    except _li.LoginError as e:
        return _login_error(e.code, e.status)
    return JSONResponse(out, headers=_LOGIN_HEADERS)


@router.get("/auth/login/pending")
def login_pending(request: Request):
    from app import login_identity as _li
    sess = _login_owner(request)
    if sess is None:
        return _login_error("login_owner_session_required", 403)
    return JSONResponse(
        {"pending": _li.list_pending(sess["tenant_id"])},
        headers=_LOGIN_HEADERS)


@router.post("/auth/login/approve")
def login_approve(request: Request, body=Body(...)):
    from app import login_identity as _li
    sess = _login_owner(request)
    if sess is None:
        return _login_error("login_owner_session_required", 403)
    body = _login_body(body)
    if body is None:
        return _login_error("login_field_invalid", 400)
    try:
        out = _li.approve(body.get("account_ref_hash"),
                          sess["tenant_id"],
                          body.get("role", "tenant_admin"))
    except _li.LoginError as e:
        return _login_error(e.code, e.status)
    return JSONResponse(out, headers=_LOGIN_HEADERS)
