# Part of agent_connect.py (auth circuit breaker + paged messages);
# exec'd into the facade namespace after agent_connect_core.py --
# not importable standalone. Pure addition (#jty691 2027-01-01):
# existing parts keep their ceilings, this sibling carries the new
# behaviour and wraps core's request().
#
# Why: live /ops/traffic showed /tasks 429 x11503 and
# /group-chats 429 x10782, and those 429s are the identity
# auth-failure backoff (65B body, Retry-After 1-300s), not the
# traffic token bucket. Core retried GET 429s sleeping at most
# 60s, so a Retry-After of 300 was retried early three times and
# every one-shot patrol process then started hammering again
# with no memory of the backoff. Fix: core no longer retries a
# 429 whose Retry-After exceeds the sleep cap, and this wrapper
# opens a per hub+credential circuit for the full Retry-After
# (401: fixed 60s), persisted beside the ETag cache so one-shot
# processes honour it too. While open, request() answers 429
# locally with retry_after_seconds and sends nothing. A changed
# credential is a different scope and is never blocked; requests
# with no credential (redeem) are exempt. Any 2xx/403 proves the
# credential and closes the circuit. Fail-open: a missing or
# corrupt breaker file degrades to in-memory only.
_AUTH_BACKOFF: dict[str, float] = {}
_AUTH_BACKOFF_MTIME: float | None = None
_AUTH_401_BACKOFF_SECONDS = 60.0
_AUTH_BACKOFF_MAX_SECONDS = 3600.0
_AUTH_BACKOFF_MAX_SCOPES = 64


def _auth_backoff_wait(exc) -> float:
    """Retry-After seconds from an HTTPError, 0 if absent/bad.
    Numeric form only: the Hub sends integer seconds."""
    headers = getattr(exc, "headers", None) or getattr(
        exc, "hdrs", None)
    raw = None
    if headers is not None:
        try:
            raw = headers.get("Retry-After")
        except AttributeError:
            raw = None
    try:
        wait = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return wait if wait > 0 else 0.0


def _auth_scope(hub_url: str, api_key: str) -> str:
    return "|".join(_etag_cache_key(hub_url, "auth", api_key))


def _auth_backoff_file() -> str | None:
    base = _cache_file_path()
    return base + ".auth-backoff.json" if base else None


def _auth_backoff_load() -> None:
    """Merge the persisted breaker state when the file changed
    (another one-shot process may have opened the circuit)."""
    global _AUTH_BACKOFF_MTIME
    path = _auth_backoff_file()
    if not path:
        return
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return
    if mtime == _AUTH_BACKOFF_MTIME:
        return
    _AUTH_BACKOFF_MTIME = mtime
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if isinstance(data, dict):
        now = time.time()
        for scope, until in data.items():
            if (isinstance(scope, str)
                    and isinstance(until, (int, float))
                    and not isinstance(until, bool)
                    and until > now):
                _AUTH_BACKOFF[scope] = max(
                    float(until), _AUTH_BACKOFF.get(scope, 0.0))


def _auth_backoff_persist(clear: str | None = None) -> None:
    global _AUTH_BACKOFF_MTIME
    path = _auth_backoff_file()
    if not path:
        return
    try:
        merged = {}
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old, dict):
                merged = {k: float(v) for k, v in old.items()
                          if isinstance(k, str)
                          and isinstance(v, (int, float))
                          and not isinstance(v, bool)}
        except (OSError, ValueError):
            pass
        for scope, until in _AUTH_BACKOFF.items():
            merged[scope] = max(until, merged.get(scope, 0.0))
        if clear is not None:
            # A proven credential clears its scope authoritatively;
            # merging the disk copy back would resurrect it.
            merged.pop(clear, None)
        now = time.time()
        merged = {k: v for k, v in merged.items() if v > now}
        merged = dict(list(merged.items())[-_AUTH_BACKOFF_MAX_SCOPES:])
        blob = json.dumps(merged)
        tmp = f"{path}.tmp{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                     0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(blob)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        _AUTH_BACKOFF_MTIME = os.path.getmtime(path)
    except (OSError, TypeError, ValueError):
        pass


def _auth_backoff_record(scope: str, seconds: float) -> None:
    seconds = min(max(seconds, 1.0), _AUTH_BACKOFF_MAX_SECONDS)
    _AUTH_BACKOFF[scope] = max(
        time.time() + seconds, _AUTH_BACKOFF.get(scope, 0.0))
    while len(_AUTH_BACKOFF) > _AUTH_BACKOFF_MAX_SCOPES:
        _AUTH_BACKOFF.pop(next(iter(_AUTH_BACKOFF)))
    _auth_backoff_persist()


def _auth_backoff_clear(scope: str) -> None:
    if _AUTH_BACKOFF.pop(scope, None) is not None:
        _auth_backoff_persist(clear=scope)


def _is_auth_rate_limit(status: int, payload) -> bool:
    return (status == 429 and isinstance(payload, dict)
            and "failed authentication" in str(
                payload.get("detail") or ""))


_request_no_breaker = request


def request(method: str, path: str, body: dict | None = None,
            hub: str | None = None, key: str | None = None,
            timeout: float = 30):
    api_key = AGENT_KEY if key is None else key
    if not api_key:
        return _request_no_breaker(
            method, path, body, hub=hub, key=key, timeout=timeout)
    scope = _auth_scope(hub or HUB_URL, api_key)
    _auth_backoff_load()
    remaining = _AUTH_BACKOFF.get(scope, 0.0) - time.time()
    if remaining > 0:
        return 429, {
            "detail": "auth backoff circuit open; "
                      "not retrying until Retry-After expires",
            "retry_after_seconds": int(remaining) + 1,
            "auth_backoff": True,
        }
    status, payload = _request_no_breaker(
        method, path, body, hub=hub, key=key, timeout=timeout)
    if status == 401:
        _auth_backoff_record(scope, _AUTH_401_BACKOFF_SECONDS)
    elif _is_auth_rate_limit(status, payload):
        wait = payload.get("retry_after_seconds")
        if not isinstance(wait, (int, float)) \
                or isinstance(wait, bool) or wait <= 0:
            wait = _AUTH_401_BACKOFF_SECONDS
        _auth_backoff_record(scope, float(wait))
    elif status < 400 or status == 403:
        _auth_backoff_clear(scope)
    return status, payload


def _cmd_messages_paged(args) -> int:
    """messages command via since+limit pages (#jty691): the old
    bare GET pulled the whole history in one body. Pages merge
    by seq; an old Hub answering a bare list is a full replace.
    gzip/ETag ride on request() as before."""
    task = urllib.parse.quote(args.task_id, safe="")
    cursor, out, seen = 0, [], set()
    for _page in range(_INBOX_MESSAGES_MAX_PAGES):
        status, data, _endpoint = _fetch_messages_page(
            task, cursor, _INBOX_MESSAGES_PAGE)
        if status != 200:
            return emit(status, data)
        if isinstance(data, list):
            out = _normalized_messages(data)
            break
        if not (isinstance(data, dict)
                and isinstance(data.get("messages"), list)):
            return emit(502, {
                "detail": "unexpected messages payload shape"})
        for m in _normalized_messages(data["messages"],
                                      keep_seq=True):
            if m["_seq"] == 0 or m["_seq"] not in seen:
                out.append(m)
                seen.add(m["_seq"])
        try:
            next_cursor = int(data.get("next_cursor") or cursor)
        except (TypeError, ValueError):
            next_cursor = cursor
        if not data.get("has_more"):
            break
        if next_cursor <= cursor or not data["messages"]:
            return emit(502, {
                "detail": "has_more with non-advancing cursor"})
        cursor = next_cursor
    else:
        return emit(502, {"detail": "messages page cap reached"})
    out.sort(key=lambda m: m.get("_seq") or 0)
    public = [{k: v for k, v in m.items() if k != "_seq"}
              for m in out]
    return emit(200, {"task_id": args.task_id,
                      "messages": public})
