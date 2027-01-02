# Part of agent_connect.py (state/etag/request/emit); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _key(prefix: str) -> str:
    """A fresh idempotency key per invocation: one run = one send. Re-run
    the command only when you mean to send again."""
    return f"{prefix}:{uuid.uuid4().hex}"


def parse_connect_string(text):
    text = text.strip()
    prefix = "octopus-connect:v1:"
    if text.startswith(prefix):
        raw = base64.urlsafe_b64decode(text[len(prefix):] + "===")
        data = json.loads(raw.decode("utf-8"))
        return data["hub"].rstrip("/"), data["code"]
    return None, text


def load_state(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_state(path, state):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.chmod(path, 0o600)


# #jty691 INM0 fix: ETag cache for polling GETs, persisted across
# processes. Script pollers that never send If-None-Match
# re-download full bodies every cycle and drown the Hub 304
# accounting; the first cut kept the cache in a process-local
# dict, but inbox runs as a one-shot process, so every run
# started empty and INM stayed 0 (2026-12-29 root cause). The
# cache now lives beside the state file (<state>.etag-cache.json,
# 0600, atomic replace), keyed by hub + path + credential hash,
# so a cached body can only be replayed inside the identity
# scope that fetched it; the raw key is never stored. Bounded;
# oldest entry evicted first. Every disk touch is fail-open: a
# missing/corrupt/unwritable cache file degrades to the old
# process-local behaviour, never a crash. The same file holds
# inbox message cursors (see _task_with_messages).
_ETAG_CACHE: dict[tuple, tuple[str, object]] = {}
_ETAG_CACHE_MAX = 256
_ETAG_ENTRY_MAX_BYTES = 512 * 1024
_ETAG_CACHE_FILE: str | None = None
_ETAG_CACHE_LOADED = False
_INBOX_CURSORS: dict[str, dict] = {}


def _etag_cache_key(hub_url: str, path: str, api_key: str):
    scope = hashlib.sha256(
        (api_key or "").encode()).hexdigest()[:16]
    return (hub_url, path, scope)


def _cache_file_path() -> str | None:
    override = os.environ.get("OCTOPUS_ETAG_CACHE_FILE", "")
    if override:
        return override
    return _ETAG_CACHE_FILE


def _load_persisted_cache() -> None:
    """Merge the on-disk cache into memory once per process.
    In-memory entries win (they are at least as fresh)."""
    global _ETAG_CACHE_LOADED
    if _ETAG_CACHE_LOADED:
        return
    _ETAG_CACHE_LOADED = True
    path = _cache_file_path()
    if not path:
        return
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    entries = data.get("etag")
    if isinstance(entries, list):
        for e in entries[-_ETAG_CACHE_MAX:]:
            if (isinstance(e, list) and len(e) == 5
                    and all(isinstance(x, str) for x in e[:4])):
                _ETAG_CACHE.setdefault(
                    (e[0], e[1], e[2]), (e[3], e[4]))
    cursors = data.get("inbox_cursors")
    if isinstance(cursors, dict):
        for scope_key, per_task in cursors.items():
            if isinstance(per_task, dict):
                # Cap on load too: a disk file written before the
                # authoritative-prune fix may hold >256 tasks.
                items = list(per_task.items())[-_ETAG_CACHE_MAX:]
                _INBOX_CURSORS.setdefault(scope_key, dict(items))


def _persist_cache() -> None:
    """Atomic 0600 write of ETag entries + inbox cursors.
    Re-reads and merges other processes' entries first so
    concurrent one-shot runs clobber as little as possible;
    last writer still wins per key. Fail-open throughout."""
    path = _cache_file_path()
    if not path:
        return
    try:
        merged: dict[tuple, tuple[str, object]] = {}
        cursors: dict[str, dict] = {}
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old, dict):
                for e in old.get("etag") or []:
                    if (isinstance(e, list) and len(e) == 5
                            and all(isinstance(x, str)
                                    for x in e[:4])):
                        merged[(e[0], e[1], e[2])] = (e[3], e[4])
                if isinstance(old.get("inbox_cursors"), dict):
                    cursors = old["inbox_cursors"]
        except (OSError, ValueError):
            pass
        # Recency: in-memory entries are the ones this process
        # just used; re-insert them newest-last so the 256 cap
        # evicts stale disk entries, not active polling paths
        # (messages pages churned the cache and evicted the
        # very entries that would have sent If-None-Match).
        for cache_key, entry in _ETAG_CACHE.items():
            merged.pop(cache_key, None)
            merged[cache_key] = entry
        # B-CURSOR-CAP-RESURRECT: a scope present in memory is
        # authoritative -- replace the disk copy wholesale so
        # 256-cap evictions actually land instead of being merged
        # back from the old disk state. Scopes only on disk (other
        # identities) are kept, capped to the newest 256.
        for scope_key in list(cursors):
            per_task = cursors[scope_key]
            if not isinstance(per_task, dict):
                cursors[scope_key] = {}
            elif len(per_task) > _ETAG_CACHE_MAX:
                cursors[scope_key] = dict(
                    list(per_task.items())[-_ETAG_CACHE_MAX:])
        for scope_key, per_task in _INBOX_CURSORS.items():
            if not per_task:
                # Empty in-memory scope (load raced/missed the
                # file) must not wipe another process's disk
                # scope; keep the capped disk copy above.
                continue
            cursors[scope_key] = dict(
                list(per_task.items())[-_ETAG_CACHE_MAX:])
        entries = []
        for (hub_url, req_path, scope), (etag, payload) in (
                list(merged.items())[-_ETAG_CACHE_MAX:]):
            try:
                size = len(json.dumps(payload).encode("utf-8"))
            except (TypeError, ValueError):
                continue
            if size <= _ETAG_ENTRY_MAX_BYTES:
                entries.append(
                    [hub_url, req_path, scope, etag, payload])
        blob = json.dumps(
            {"etag": entries, "inbox_cursors": cursors})
        tmp = f"{path}.tmp{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                     0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(blob)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        pass


# GET 截断容错 (2026-12-29 现网探针): /tasks gzip CL=7130 正确,
# 连接却在 3307/397 字节处被中途掐断, 约 75% 尝试 IncompleteRead;
# 小响应 (limit=10 约 2KB) 约 90% 成功, 偶发 RemoteDisconnected。
# 旧策略重试 2 次 (共 3 尝试) 全败概率仍高, inbox 两次全挂。
# GET 幂等: 重试 5 次, 退避带抖动防多 agent 同步重试; 写请求不重试。
_GET_RETRY_DELAYS = (0.5, 1.0, 2.0, 3.5, 5.0)


def _retry_sleep(delay: float) -> None:
    time.sleep(delay * random.uniform(0.6, 1.4))


# #jty691 429 fix: Hub 应用层 token bucket 只扣非 304 的 200,
# 429 带 Retry-After。GET 幂等: 退避 = max(Retry-After, 本地
# 指数退避 1/2/4s), 不设上限 (wuse 自查: 60s cap 会在
# Retry-After=300 时提前重试), 抖动只向上加防全队同秒重试,
# 绝不睡得比 Retry-After 短。Retry-After 超过内联阈值时不
# 在进程内干等: 立即返回, 由 auth_backoff 兄弟件的熔断器
# 持有全程等待 (同样不设上限)。写请求不重试, 429 原样回
# 调用方并开熔断。
_RATE_LIMIT_MAX_RETRIES = 3
_RATE_LIMIT_INLINE_WAIT = 60.0


def _rate_limit_wait(exc, attempt: int) -> float:
    # _auth_backoff_wait lives in the auth_backoff sibling part
    # (loaded after core, resolved at call time).
    wait = max(_auth_backoff_wait(exc), float(2 ** attempt))
    return wait * random.uniform(1.0, 1.2)


def request(method: str, path: str, body: dict | None = None,
            hub: str | None = None, key: str | None = None,
            timeout: float = 30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    # serveo 匿名隧道对浏览器显示警告页, API 请求带此头绕过 (官方口径,
    # #95 跟进 R4); 对 cloudflare/pinggy/直连无害, 统一带。
    headers = {
        "Content-Type": "application/json",
        "serveo-skip-browser-warning": "true",
        # Hub 支持 gzip 时响应小一个量级, 中继掐连接截断概率大降。
        "Accept-Encoding": "gzip",
    }
    api_key = AGENT_KEY if key is None else key
    if api_key:
        headers["X-API-Key"] = api_key
    cache_key = None
    if method == "GET":
        _load_persisted_cache()
        cache_key = _etag_cache_key(hub or HUB_URL, path, api_key)
        cached = _ETAG_CACHE.get(cache_key)
        if cached is not None:
            headers["If-None-Match"] = cached[0]
    # The Hub is reached directly (usually loopback or a tunnel); proxy
    # env vars must not reroute it -- same choice as mcp_server.py's
    # trust_env=False.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # Funnel/隧道中继偶发掐连接: 响应中途截断 (IncompleteRead) 或
    # 无响应断开 (RemoteDisconnected), 且这类 http.client 异常不
    # 是 URLError 子类, 此前直接穿透崩溃 (2026-12-15 inbox 全挂)。
    # GET 幂等, 自动重试退避 (见 _GET_RETRY_DELAYS); 写请求结果
    # 未知不重试。每次尝试新建 Request, 不复用已掐断的请求对象。
    delays = _GET_RETRY_DELAYS if method == "GET" else ()
    attempt = 0
    rate_attempt = 0
    while True:
        req = urllib.request.Request(
            f"{hub or HUB_URL}{path}",
            data=data,
            method=method,
            headers=headers,
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                body = resp.read()
                if (getattr(resp, "headers", None) or {}).get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                raw = body.decode("utf-8")
                payload = json.loads(raw) if raw else {}
                if cache_key is not None and resp.status == 200:
                    etag = (getattr(resp, "headers", None)
                            or {}).get("ETag")
                    if etag:
                        while (len(_ETAG_CACHE) >= _ETAG_CACHE_MAX
                               and cache_key not in _ETAG_CACHE):
                            _ETAG_CACHE.pop(next(iter(_ETAG_CACHE)))
                        _ETAG_CACHE.pop(cache_key, None)
                        _ETAG_CACHE[cache_key] = (etag, payload)
                        _persist_cache()
                    else:
                        # 200 without ETag: old entry guards the
                        # old body, never replay it later.
                        if _ETAG_CACHE.pop(cache_key, None) is not None:
                            _persist_cache()
                return resp.status, payload
        except urllib.error.HTTPError as exc:
            # urllib raises for 304: replay the cached body the
            # ETag we sent guards, as a plain 200 to callers.
            if exc.code == 304 and cache_key is not None:
                cached = _ETAG_CACHE.pop(cache_key, None)
                if cached is not None:
                    # Refresh recency: an actively polling path
                    # must not be the next eviction victim.
                    _ETAG_CACHE[cache_key] = cached
                    return 200, cached[1]
            # A Retry-After past the inline threshold (identity
            # auth backoff runs to 300s) is never retried early
            # and never capped: the 429 returns now and the
            # circuit breaker in the sibling part holds the
            # full wait.
            if (exc.code == 429 and method == "GET"
                    and rate_attempt < _RATE_LIMIT_MAX_RETRIES
                    and _auth_backoff_wait(exc)
                    <= _RATE_LIMIT_INLINE_WAIT):
                time.sleep(_rate_limit_wait(exc, rate_attempt))
                rate_attempt += 1
                continue
            # 错误体读取也可能被中继掐断 (IncompleteRead 等):
            # 状态码已拿到, 读不到体就回占位 detail, 不崩 (F2c)。
            try:
                body = exc.read()
                body = gzip.decompress(body) if ((getattr(exc, "headers", None) or {}).get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b") else body
                raw = body.decode("utf-8", errors="replace")
            except (OSError, http.client.HTTPException, ValueError, EOFError, zlib.error):
                return exc.code, {"detail": f"HTTP {exc.code} (error body unreadable)"}
            try:
                payload = json.loads(raw) if raw else {}
            except ValueError:
                return exc.code, {"detail": raw}
            if exc.code == 429 and isinstance(payload, dict):
                # Surface Retry-After to callers (the auth
                # circuit breaker holds the full wait).
                wait = _auth_backoff_wait(exc)
                if wait:
                    payload.setdefault("retry_after_seconds", wait)
            return exc.code, payload
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError, OSError, EOFError,
                ValueError, zlib.error) as exc:
            # 传输损坏以干净 EOF 到达时: 损坏 gzip 抛 EOFError/
            # OSError, 截断 JSON 抛 JSONDecodeError, 截断 utf-8
            # 抛 UnicodeDecodeError (后两者都是 ValueError)。
            # 与掐连接同等按瞬时错误处理: GET 重试, 非 GET
            # 直接回 (0, detail), 不穿透崩溃 (PR #219 复核 F2)。
            if attempt >= len(delays):
                reason = getattr(exc, "reason", exc)
                return 0, {"detail": f"cannot reach Hub at {hub or HUB_URL}: {reason}"}
            _retry_sleep(delays[attempt])
            attempt += 1


def emit(status: int, payload) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if 200 <= status < 300 else 1

