# Part of agent_connect.py (uncapped Retry-After + escalating
# auth circuit + watch second-layer wait); exec'd into the
# facade namespace LAST -- not importable standalone. Pure
# addition (#jty691, wuse self-check 2027-01-02): existing
# parts keep their line ceilings, this sibling redefines the
# wait/record helpers they resolve at call time and wraps
# request() once more.
#
# Why: the 429 wait was capped at 60s in core and the circuit
# at 3600s, so a Retry-After of 300 was retried early; the
# watch loop's second-layer backoff (1..30s, jitter down to
# 0.5x) never read Retry-After at all; a bad key got a fixed
# 60s 401 drumbeat forever. Fix: every wait is
# max(Retry-After, local backoff), uncapped, jitter upward
# only; any 429 with a usable Retry-After opens the persisted
# circuit for the full wait; consecutive 401s escalate
# 60s/120s/240s... with the count persisted beside the ETag
# cache; success clears circuit and count.


def _auth_backoff_wait(exc) -> float:
    """Retry-After seconds, 0 if absent/garbage. Non-finite
    values are garbage: an inf until-timestamp would poison
    the persisted breaker file."""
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
    if wait != wait or wait == float("inf") or wait <= 0:
        return 0.0
    return wait


def _rate_limit_wait(exc, attempt: int) -> float:
    # max(Retry-After, local exponential), NO cap; jitter only
    # upward so the sleep never lands below Retry-After.
    wait = max(_auth_backoff_wait(exc), float(2 ** attempt))
    return wait * random.uniform(1.0, 1.2)


def _auth_backoff_record(scope: str, seconds: float) -> None:
    # Uncapped redefinition of the auth_backoff sibling's
    # recorder (it capped at 3600s): capping below
    # Retry-After is the early-retry bug itself.
    seconds = max(seconds, 1.0)
    _AUTH_BACKOFF[scope] = max(
        time.time() + seconds, _AUTH_BACKOFF.get(scope, 0.0))
    while len(_AUTH_BACKOFF) > _AUTH_BACKOFF_MAX_SCOPES:
        _AUTH_BACKOFF.pop(next(iter(_AUTH_BACKOFF)))
    _auth_backoff_persist()


_AUTH_FAILURES: dict[str, int] = {}
_AUTH_COUNTS_MTIME: float | None = None


def _auth_counts_file() -> str | None:
    base = _cache_file_path()
    return base + ".auth-counts.json" if base else None


def _auth_counts_load() -> None:
    global _AUTH_COUNTS_MTIME
    path = _auth_counts_file()
    if not path:
        return
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return
    if mtime == _AUTH_COUNTS_MTIME:
        return
    _AUTH_COUNTS_MTIME = mtime
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if isinstance(data, dict):
        for scope, n in data.items():
            if (isinstance(scope, str) and isinstance(n, int)
                    and not isinstance(n, bool) and n > 0):
                _AUTH_FAILURES[scope] = max(
                    n, _AUTH_FAILURES.get(scope, 0))


def _auth_counts_persist(clear: str | None = None) -> None:
    global _AUTH_COUNTS_MTIME
    path = _auth_counts_file()
    if not path:
        return
    try:
        merged = {}
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old, dict):
                merged = {k: v for k, v in old.items()
                          if isinstance(k, str)
                          and isinstance(v, int)
                          and not isinstance(v, bool) and v > 0}
        except (OSError, ValueError):
            pass
        for scope, n in _AUTH_FAILURES.items():
            merged[scope] = max(n, merged.get(scope, 0))
        if clear is not None:
            merged.pop(clear, None)
        merged = dict(
            list(merged.items())[-_AUTH_BACKOFF_MAX_SCOPES:])
        tmp = f"{path}.tmp{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                     0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(merged))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        _AUTH_COUNTS_MTIME = os.path.getmtime(path)
    except (OSError, TypeError, ValueError):
        pass


def _auth_failure_record(scope: str) -> float:
    """One more consecutive auth failure; returns the
    escalating backoff 60s, 120s, 240s, ... (exponent guard
    only against float overflow after ~30 failures)."""
    _auth_counts_load()
    _AUTH_FAILURES[scope] = _AUTH_FAILURES.get(scope, 0) + 1
    while len(_AUTH_FAILURES) > _AUTH_BACKOFF_MAX_SCOPES:
        _AUTH_FAILURES.pop(next(iter(_AUTH_FAILURES)))
    _auth_counts_persist()
    return _AUTH_401_BACKOFF_SECONDS * (
        2.0 ** min(_AUTH_FAILURES[scope] - 1, 30))


_request_no_escalation = request


def request(method: str, path: str, body: dict | None = None,
            hub: str | None = None, key: str | None = None,
            timeout: float = 30):
    api_key = AGENT_KEY if key is None else key
    status, payload = _request_no_escalation(
        method, path, body, hub=hub, key=key, timeout=timeout)
    if not api_key:
        return status, payload
    scope = _auth_scope(hub or HUB_URL, api_key)
    if status == 401:
        # Inner wrapper already opened the base 60s circuit;
        # escalation extends it (record takes the max until).
        _auth_backoff_record(scope, _auth_failure_record(scope))
    elif status == 429 and isinstance(payload, dict) \
            and not payload.get("auth_backoff"):
        wait = payload.get("retry_after_seconds")
        if not isinstance(wait, (int, float)) \
                or isinstance(wait, bool) or wait <= 0 \
                or wait != wait or wait == float("inf"):
            wait = (_auth_failure_record(scope)
                    if _is_auth_rate_limit(status, payload)
                    else _AUTH_401_BACKOFF_SECONDS)
        elif _is_auth_rate_limit(status, payload):
            _auth_failure_record(scope)
            wait = max(float(wait), _AUTH_401_BACKOFF_SECONDS)
        # Any 429 (traffic bucket included) holds the full
        # uncapped Retry-After in the persisted circuit.
        _auth_backoff_record(scope, float(wait))
    elif status < 400 or status == 403:
        if _AUTH_FAILURES.pop(scope, None) is not None:
            _auth_counts_persist(clear=scope)
    return status, payload


def _watch_sleep(seconds: float, floor: bool = False) -> None:
    # floor=True (Retry-After in force): jitter upward only --
    # sleeping 0.5x of Retry-After is an early retry. Without
    # a floor, full jitter keeps fleet reconnects desynced.
    if floor:
        time.sleep(seconds * random.uniform(1.0, 1.2))
    else:
        time.sleep(seconds * random.uniform(0.5, 1.0))


def _watch_retry_wait(data, backoff: float):
    """(wait, floor): max(local backoff, retry_after_seconds),
    uncapped; floor when Retry-After binds. Garbage values
    (bool/str/NaN/inf/<=0/non-dict) fall back to local."""
    wait = None
    if isinstance(data, dict):
        raw = data.get("retry_after_seconds")
        if (isinstance(raw, (int, float))
                and not isinstance(raw, bool)
                and raw == raw and raw != float("inf")
                and raw > 0):
            wait = float(raw)
    if wait is None:
        return backoff, False
    return max(backoff, wait), True
