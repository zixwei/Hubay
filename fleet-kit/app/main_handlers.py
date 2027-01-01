AUDITED_DENIALS = {401, 403, 404, 409, 429}


# Path and reason are partly caller-controlled (path parameters); keep the
# individual entries bounded in size.
MAX_LOGGED_TEXT = 256


def _clip(text: str) -> str:
    return text if len(text) <= MAX_LOGGED_TEXT else text[:MAX_LOGGED_TEXT]


def _route_template(request: Request) -> str:
    """Route pattern such as /tasks/{task_id}: a bounded set of values, unlike
    the raw path, so it is safe to count by."""
    route = request.scope.get("route")
    if route is not None and getattr(route, "path", None):
        return route.path
    for candidate in request.app.router.routes:
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return getattr(candidate, "path", "<unmatched>")
    return "<unmatched>"


def _source(request: Request) -> str:
    # The direct peer. Behind a reverse proxy this is the proxy for every
    # client; X-Forwarded-For is not trusted (spoofable). The bound holds
    # either way, only the per-source detail gets coarser.
    return request.client.host if request.client else "unknown"


def _record_denial(request: Request, exc: HTTPException) -> None:
    try:
        _write_denial(request, exc)
    except Exception:
        # The request is refused either way; an audit write failure must
        # not turn a 401/403 into a 500. It is logged, not swallowed.
        logger.exception("failed to audit denied request %s %s", request.method, request.url.path)


def _write_denial(request: Request, exc: HTTPException) -> None:
    auth = getattr(request.state, "auth", None)
    claimed = getattr(request.state, "claimed", None)
    if auth is not None:
        actor, who = auth["tenant_id"], audit.principal(auth)
    elif claimed is not None:
        # A refused agent key: file it under the tenant the key names, so
        # that tenant sees a suspended/unregistered agent still trying.
        actor = claimed["tenant_id"]
        who = {"kind": "refused_agent_key", "agent_id": claimed["agent_id"]}
    else:
        actor, who = UNAUTHENTICATED_ACTOR, {"kind": None, "agent_id": None}
    source = _source(request)
    route = _route_template(request)
    write, summaries = denial_limiter.decide(
        actor=actor,
        principal=who,
        source=source,
        status=exc.status_code,
        route=route,
        # File routes bucket separately so denial summaries never
        # mix hidden-material refusals into agent-visible counts
        # (storage.list_audit hides file-scope summaries from agents).
        scope="files" if route == "/files"
        or route.startswith("/files/") else "other",
    )
    _write_summaries(summaries)
    if not write:
        return
    path = request.url.path
    detail = {
        "status": exc.status_code,
        "method": request.method,
        "path": _clip(path),
        "reason": _clip(exc.detail) if isinstance(exc.detail, str) else "denied",
        "principal": who,
        "source": source,
    }
    if len(path) > MAX_LOGGED_TEXT:
        detail["path_truncated"] = True
    audit.record(actor, "request.denied", _clip(path), detail)


@app.exception_handler(StarletteHTTPException)
async def audited_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if isinstance(exc, HTTPException) and exc.status_code in AUDITED_DENIALS:
        await run_in_threadpool(_record_denial, request, exc)
    # F6r-residual: a detail echoing caller text must never 500 the
    # render on a lone surrogate.
    exc.detail = mcp_policy.clean_surrogates_deep(exc.detail)
    if request.url.path.startswith("/oauth/"):
        # Every OAuth error branch (incl. auth-layer refusals)
        # carries no-store + no-referrer.
        exc.headers = {**(exc.headers or {}),
                       "Cache-Control": "no-store",
                       "Referrer-Policy": "no-referrer"}
    return await http_exception_handler(request, exc)


def _json_safe(value):
    """Validation-error payloads echo caller input; non-finite floats
    (1e999 / Infinity / NaN in a JSON body) are not JSON-serializable
    and used to turn the 422 into a 500 while rendering. Replace them
    (and other non-JSON values) with their text form, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request,
                                       exc: RequestValidationError):
    # F6r-residual: constrained str fields reject lone surrogates
    # (string_unicode) and the default handler echoes the raw input,
    # so rendering the 422 itself 500d. Degrade the echoed input
    # (surrogates -> U+FFFD, non-finite floats -> text).
    headers = ({"Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer"}
               if request.url.path.startswith("/oauth/") else None)
    return JSONResponse(
        status_code=422,
        content={"detail": mcp_policy.clean_surrogates_deep(
            _json_safe(jsonable_encoder(exc.errors())))},
        headers=headers,
    )


@app.exception_handler(db.PoolExhausted)
async def pool_exhausted_handler(request: Request, exc: db.PoolExhausted):
    # Backpressure (#tm1ktj): PoolExhausted is raised only at borrow
    # time, before this request wrote through that connection (nested
    # borrows roll the outer transaction back), so a bounded 503 with
    # jittered Retry-After is safe for idempotent/retrying clients and
    # replaces the old fd-exhaustion 500 storm.
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "pool_exhausted",
                            "message": "服务繁忙, 请稍后重试"}},
        headers={"Retry-After": str(random.choice((2, 3)))},
    )


@app.exception_handler(sqlite3.OperationalError)
async def sqlite_operational_handler(request: Request,
                                     exc: sqlite3.OperationalError):
    # database is locked/busy: the handler cannot tell whether the
    # failure happened before commit (retryable) or during commit
    # (uncertain state), so it must not blanket-map to retryable 503.
    # Surface a distinct code at 500; pool_exhausted is the retryable
    # backpressure signal.
    msg = str(exc).lower()
    if "locked" in msg or "busy" in msg:
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "db_locked",
                                "message": "数据库忙, 请稍后重试"}},
        )
    return JSONResponse(
        status_code=500,
        content={"detail": {"code": "db_error", "message": "数据库错误"}},
    )


from app.routers import a2a as _a2a_router
from app.routers import health as _health_router
from app.routers import tasks as _tasks_router
from app.routers.a2a import a2a_discover_agents, a2a_dispatch, a2a_push_notification, a2a_task_result  # noqa: F401  (handler import surface, move-only)
from app.routers.health import bootstrap, health  # noqa: F401  (handler import surface, move-only)
from app.routers.tasks import BatchTaskIn, CreateArtifactRequest, MessageIn, ReceiptIn, RelayTaskIn, ReturnTaskIn, SessionEndedIn, StatusIn, TaskAssignIn, TaskBatchIn, TaskIn, TaskPatchIn, UploadChunkRequest, _advance_workflow, _archive_one, _assert_direct_console_send, _audit_derived, _audit_page_payload, _audit_task_create, _decode_timeline_cursor, _delete_one, _encode_timeline_cursor, _is_task_participant, _participant_agent_ids, _rest_confirm, _session_auth, _strip_audit_chain_fields, _task_for_edit, _timeline_entry_key, _timeline_payload, _validate_task_project, _with_participants, _with_participants_batch, archive_task, assign_task, batch_archive_tasks, batch_delete_tasks, complete_task_artifact, copy_task, create_batch, create_task, create_task_artifact, delete_task, edit_task, fleet_task_audit_page, fleet_task_ledger, fleet_task_timeline, get_task, list_messages, list_task_artifacts, list_tasks, read_task_artifact, receipt_message, relay_task, request_sandbox_approval, retry_task, return_task, send_message, session_ended, session_started, set_task_status, task_audit_page, task_correlation, task_counts, task_ledger, task_timeline, unarchive_task, upload_task_artifact_chunk  # noqa: F401  (model/helper import surface, move-only)

app.include_router(_health_router.router)
app.include_router(_tasks_router.router)
app.include_router(_a2a_router.router)


from app import oauth_mcp as _oauth_mcp_mod
from app import pwa as _pwa_mod
from app import remote_mcp as _remote_mcp_mod
from app import runners as _runners_mod

app.include_router(_pwa_mod.router)
app.include_router(_runners_mod.router)
app.include_router(_oauth_mcp_mod.router)
app.include_router(_remote_mcp_mod.router)

from app import blackboard as _blackboard_mod

app.include_router(_blackboard_mod.router)
from app import projects as _projects_mod
app.include_router(_projects_mod.router)
from app import home_workbench as _home_workbench_mod
app.include_router(_home_workbench_mod.router)

# P1 #szsi4m: install security headers outermost, after all routes
# and middleware are registered (see app/security_headers.py).
_security_headers.install_security_headers(app)
