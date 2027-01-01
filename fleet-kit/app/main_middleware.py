

def _route_template_label(request):
    """Route template (e.g. /deliveries/{delivery_id}/ack) for hold
    attribution, resolved by matching the app route table ourselves:
    middleware runs before routing, so scope["route"] is always None
    here and falling back to the raw path leaked raw ids into
    /health and grew hold stats per id (B1, 2026-12-19). Unmatched
    paths get one fixed label, never the raw path."""
    # FastAPI >= 0.163 keeps included routers lazy (_IncludedRouter
    # wrappers in app.routes): recurse into original_router.routes
    # applying the include prefix, same walk as
    # app.route_inventory.collect_routes, or moved routes label
    # "(unmatched)".
    def _search(routes, prefix, scope):
        partial = None
        for route in routes:
            if type(route).__name__ == "_IncludedRouter":
                ctx = route.include_context
                child_prefix = prefix + (ctx.prefix or "")
                child_scope = scope
                if ctx.prefix and scope.get("path", "").startswith(ctx.prefix):
                    child_scope = dict(scope)
                    child_scope["path"] = (
                        scope["path"][len(ctx.prefix):] or "/")
                full, child_partial = _search(
                    route.original_router.routes, child_prefix, child_scope)
                if full:
                    return full, partial
                if partial is None:
                    partial = child_partial
                continue
            try:
                match, _child = route.matches(scope)
            except Exception:
                continue
            if match == Match.FULL:
                return prefix + (getattr(route, "path", None)
                                 or "(unmatched)"), partial
            if match == Match.PARTIAL and partial is None:
                # Path matched, method did not (405): template still
                # identifies the route family without leaking ids.
                partial = prefix + (getattr(route, "path", None) or "")
        return None, partial

    full, partial = _search(request.app.routes, "", request.scope)
    return full or partial or "(unmatched)"


@app.middleware("http")
async def _tag_db_route(request, call_next):
    # Borrow hold-time attribution (pool.hold_stats): which route
    # keeps pool connections longest. Path template, never raw ids.
    label = _route_template_label(request)
    token = _db_pool.set_route(f"{request.method} {label}")
    try:
        return await call_next(request)
    finally:
        _db_pool.reset_route(token)

# 远程 Hub 经 Funnel/隧道中继, 大响应中途被掐截断的概率随字节数
# 上升 (2026-12-15 实测: 9KB inbox 截断率最高, 2B 响应从不截断)。
# 响应 gzip 后小一个量级, 截断概率大降。客户端不带 Accept-Encoding
# 时不压 (urllib 脚本不受影响); SSE 流永不压缩, 免得被缓冲。
from starlette.middleware.gzip import GZipMiddleware as _GZipMiddleware


class _HubGZipMiddleware(_GZipMiddleware):
    async def __call__(self, scope, receive, send):
        if scope.get("path", "").endswith("/events/stream"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


# Traffic (ETag/304, polling rate limit, counters) sits INSIDE
# gzip: it must see the identity body; gzip stays outermost so
# 304 empty bodies never gain Content-Encoding (#jty691 D1/D4).
app.add_middleware(traffic_service.TrafficMiddleware)
app.add_middleware(metrics_service.MetricsMiddleware,
                   route_template=traffic_service.route_template)
app.add_middleware(_HubGZipMiddleware, minimum_size=256)
# Request context outermost: request_id/traceparent contextvars
# cover every inner middleware/handler log line (design 3.2/3.3).
app.add_middleware(metrics_service.RequestContextMiddleware)


# These routes mint or authorize credentials. Emergency stop denies them
# based on their side effect, regardless of whether the caller is anonymous,
# tenant, operator, or agent. OAuth revocation remains available for response.
_EMERGENCY_STOP_CREDENTIAL_MINTS = frozenset({
    ("POST", "/connect-codes"),
    ("POST", "/connect/redeem"),
    ("POST", "/oauth/register"),
    ("POST", "/oauth/authorize"),
    ("POST", "/oauth/token"),
    # P2 (#q4hrx1): session creation/exchange are credential mints (M-2 set).
    ("POST", "/auth/session"),
    ("POST", "/auth/session/exchange"),
    ("POST", "/auth/session/rotate"),
    # Login identity (C1-C8): challenge/start/callback/exchange/
    # approve are credential mints; pending list stays readable.
    ("POST", "/auth/login/challenge"),
    ("POST", "/auth/login/exchange"),
    ("POST", "/auth/login/approve"),
})


class _EmergencyStopMiddleware:
    """Emergency stop on REST and MCP surfaces.

    It denies every non-read MCP tool and every agent-credential REST
    write. Credential minting/authorization endpoints are denied by
    side effect regardless of caller type; reads, credential revocation,
    and other tenant/operator recovery actions remain available. /mcp is
    excluded here because its policy gate handles every caller.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        method = (scope.get("method") or "").upper()
        path = (scope.get("path") or "/").rstrip("/") or "/"
        if (scope.get("type") == "http" and method == "GET"
                and ((path.startswith("/oauth/")
                      and path.endswith("/callback"))
                     or (path.startswith("/auth/login/")
                         and path.endswith("/callback")))
                and mcp_policy.emergency_stop_active()):
            # Callback mints a binding; deny before the handler so
            # the one-time state is not consumed. Disconnect
            # (DELETE binding) stays available for response.
            response = JSONResponse(
                {"detail": "emergency_stop",
                 "error": "policy_denied", "tier": mcp_policy.DENY,
                 "reason": "emergency_stop"},
                status_code=403,
                headers={"Cache-Control": "no-store",
                         "Referrer-Policy": "no-referrer"})
            await response(scope, receive, send)
            return
        if (scope.get("type") == "http"
                and method not in ("GET", "HEAD", "OPTIONS")
                and path != "/mcp"
                and mcp_policy.emergency_stop_active()):
            if (method, path) in _EMERGENCY_STOP_CREDENTIAL_MINTS or (
                    method == "POST" and path.startswith("/oauth/")
                    and path.rsplit("/", 1)[-1] in (
                        "start", "paste-token", "refresh")) or (
                    method == "POST" and path.startswith("/auth/login/")
                    and path.endswith("/start")):
                response = JSONResponse(
                    {"detail": "emergency_stop",
                     "error": "policy_denied", "tier": mcp_policy.DENY,
                     "reason": "emergency_stop"},
                    status_code=403)
                await response(scope, receive, send)
                return
            headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                       for k, v in scope.get("headers") or []}
            key = headers.get("x-api-key")
            if not key:
                hdr = headers.get("authorization") or ""
                if hdr.lower().startswith("bearer "):
                    candidate = hdr[7:].strip()
                    if candidate and not candidate.startswith("oct_at_"):
                        key = candidate
            auth = None
            if key:
                try:
                    auth = identity.require_api_key(
                        Request(scope), x_api_key=key)
                except Exception:
                    auth = None  # route auth will refuse it properly
            if auth and auth.get("auth_kind") == "agent":
                try:
                    audit.record(auth["tenant_id"], "mcp.policy.deny",
                                 scope.get("path") or "", {
                                     "tool": scope.get("path"),
                                     "tier": mcp_policy.DENY,
                                     "reason": "emergency_stop",
                                     "principal": {
                                         "kind": "agent",
                                         "agent_id": auth.get("agent_id")},
                                 })
                except Exception:
                    pass
                response = JSONResponse(
                    {"detail": "emergency_stop",
                     "error": "policy_denied", "tier": mcp_policy.DENY,
                     "reason": "emergency_stop"},
                    status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(_EmergencyStopMiddleware)


class _SessionCsrfMiddleware:
    """P2 (#q4hrx1): cookie writes need the CSRF triple; mixed
    cookie+key credentials are refused, never guessed. Key-only
    (agent/tenant API) writes are not browser writes and skip CSRF.
    Login/exchange bootstrap: Origin/Host + custom header required."""

    _BOOTSTRAP = frozenset({("POST", "/auth/session"),
                            ("POST", "/auth/session/exchange")})

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        from app import browser_sessions as _bs

        method = (scope.get("method") or "").upper()
        path = (scope.get("path") or "/").rstrip("/") or "/"
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers") or []}
        # Single normalization pipeline (#381 B-CSRF-DESYNC): parse the
        # raw cookie header(s) once, store in scope; routes/identity
        # read only scope. Ambiguous shapes are refused everywhere.
        cookie, ambiguous = _bs.parse_session_cookie(scope.get("headers"))
        scope["octopus_session_cookie"] = (cookie, ambiguous)
        cookie = cookie or ""
        has_key = bool(headers.get("x-api-key")) or (
            (headers.get("authorization") or "").lower().startswith("bearer "))

        async def deny(detail):
            resp = JSONResponse({"detail": detail}, status_code=403)
            await resp(scope, receive, send)

        # P1 (#szsi4m): CSP reports are public observation only (see
        # tenant_isolation allowlist); a session cookie riding along
        # must not 403 the browser's report. Exact route only.
        if (method, path) == ("POST", "/csp-report"):
            await self.app(scope, receive, send)
            return
        if ambiguous:
            await deny("ambiguous_credentials")
            return
        if cookie and any(path == p or path.startswith(p + "/")
                          for p in _bs.COOKIE_FORBIDDEN_PREFIXES):
            resp = JSONResponse(
                {"detail": "session cookie not accepted here"},
                status_code=401)
            await resp(scope, receive, send)
            return

        if cookie and has_key and (method, path) not in self._BOOTSTRAP:
            await deny("mixed_credentials")
            return
        if method in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        if (method, path) in self._BOOTSTRAP:
            if not headers.get(_bs.CSRF_HEADER) or not _bs.check_origin_host(headers):
                await deny("csrf_check_failed")
                return
            await self.app(scope, receive, send)
            return
        if cookie and not has_key:
            sess = _bs.validate_session(cookie, touch=False)
            if sess is None:
                await self.app(scope, receive, send)  # route auth 401s
                return
            if not _bs.check_csrf(headers, sess):
                await deny("csrf_check_failed")
                return
        await self.app(scope, receive, send)


class _TenantIsolationMiddleware:
    """#a132nv: tenant identity comes only from the authenticated
    principal. A tenant_id query parameter is rejected on every route
    (design default-reject, exception list empty; the budgets tenant
    is a path segment checked against auth with a unified 404).
    Also enforces the per-endpoint kill switch
    (OCTOPUS_DISABLED_ROUTES) so one leaking endpoint can be closed
    without stopping the Hub."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            from urllib.parse import parse_qs

            query = parse_qs(
                scope.get("query_string", b"").decode("latin-1"),
                keep_blank_values=True)
            if any(key.casefold() == "tenant_id" for key in query):
                response = JSONResponse(
                    {"detail": "tenant_id_not_allowed"}, status_code=400)
                await response(scope, receive, send)
                return
            if tenant_isolation.route_disabled(
                    scope.get("method") or "", scope.get("path") or ""):
                response = JSONResponse(
                    {"detail": "endpoint_disabled"}, status_code=503)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

class _OAuthHeadersMiddleware:
    """P3 (#b3lnso) B-HEADERS: oauth no-store/no-referrer converge
    at one outermost layer. Every /oauth response -- handler,
    middleware refusal (emergency stop, tenant isolation, CSRF,
    kill switch), 404, or unhandled 500 -- carries both heads, so
    no error branch can leak them by constructing its own response
    below this layer. Non-oauth paths are untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path") or ""
        if scope.get("type") != "http" or not (
                path == "/oauth" or path.startswith("/oauth/")
                or path == "/auth/login"
                or path.startswith("/auth/login/")):
            await self.app(scope, receive, send)
            return
        started = False

        async def send_with_heads(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
                headers = [
                    (k, v) for k, v in message.get("headers") or []
                    if k.lower() not in (b"cache-control",
                                         b"referrer-policy")]
                headers.append((b"cache-control", b"no-store"))
                headers.append((b"referrer-policy", b"no-referrer"))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_heads)
        except Exception:
            if started:
                raise
            response = JSONResponse(
                {"detail": "internal_error"}, status_code=500,
                headers={"Cache-Control": "no-store",
                         "Referrer-Policy": "no-referrer"})
            await response(scope, receive, send)


# Middleware order (Starlette: last added = outermost), outer -> inner:
# _OAuthHeadersMiddleware (oauth heads on every /oauth response,
# incl. refusals/500 below) -> _TenantIsolationMiddleware
# (tenant_id query 400 + kill switch 503, before any session
# touch) -> _SessionCsrfMiddleware (cookie single parse + CSRF
# triple) -> _EmergencyStopMiddleware -> gzip -> router.
# #381 B-MERGE: both middlewares retained, order pinned by tests
# (kill switch closes session writes 503, ?tenant_id= with session
# cookie 400).
