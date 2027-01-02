def _auth_opener(mod, monkeypatch, outcomes, calls):
    """Fake opener replaying outcomes: (status, headers, body)."""
    import io
    import urllib.error

    class FakeResp:
        def __init__(self, body):
            self.status = 200
            self.headers = {}
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            calls["n"] += 1
            calls.setdefault("paths", []).append(req.full_url)
            status, headers, body = outcomes[
                min(calls["n"] - 1, len(outcomes) - 1)]
            if status == 200:
                return FakeResp(body)
            raise urllib.error.HTTPError(
                req.full_url, status, "err", headers,
                io.BytesIO(body))

    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())


_AUTH_429 = (429, {"Retry-After": "300"},
             b'{"detail": "too many failed authentication '
             b'attempts; retry later"}')


def test_auth_429_long_retry_after_opens_circuit(
        monkeypatch, tmp_path):
    """#jty691: identity auth backoff 429 (Retry-After 300) is
    not retried early, opens a persisted circuit, and later
    requests (even from a fresh process) send nothing until it
    expires. A different credential is never blocked."""
    cache = tmp_path / "state.json.etag-cache.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache))
    mod = _load()
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)
    calls = {"n": 0}
    _auth_opener(mod, monkeypatch, [_AUTH_429], calls)
    status, payload = mod.request(
        "GET", "/tasks", hub="https://hub.example", key="bad-key")
    assert status == 429
    assert payload["retry_after_seconds"] == 300.0
    assert calls["n"] == 1 and sleeps == []  # no early retry
    # Circuit open: no network, clear local 429.
    status, payload = mod.request(
        "GET", "/group-chats", hub="https://hub.example",
        key="bad-key")
    assert status == 429 and payload["auth_backoff"] is True
    assert 0 < payload["retry_after_seconds"] <= 301
    assert calls["n"] == 1
    # Fresh process (new module) honours the persisted circuit.
    mod2 = _load()
    calls2 = {"n": 0}
    _auth_opener(mod2, monkeypatch, [_AUTH_429], calls2)
    status, payload = mod2.request(
        "GET", "/tasks", hub="https://hub.example", key="bad-key")
    assert status == 429 and payload["auth_backoff"] is True
    assert calls2["n"] == 0
    # Different credential: not blocked, really sends.
    _auth_opener(mod2, monkeypatch,
                 [(200, {}, b'{"ok": true}')], calls2)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="good-key") == (200, {"ok": True})
    assert calls2["n"] == 1
    # Raw credential never persisted.
    breaker = tmp_path / "state.json.etag-cache.json.auth-backoff.json"
    assert breaker.exists()
    assert "bad-key" not in breaker.read_text()
    assert oct(breaker.stat().st_mode)[-3:] == "600"


def test_401_opens_circuit_and_success_clears_it(
        monkeypatch, tmp_path):
    cache = tmp_path / "c.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache))
    mod = _load()
    calls = {"n": 0}
    _auth_opener(mod, monkeypatch, [
        (401, {}, b'{"detail": "invalid agent credential"}')],
        calls)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="k1")[0] == 401
    status, payload = mod.request(
        "POST", "/agents/a/heartbeat", {},
        hub="https://hub.example", key="k1")
    assert status == 429 and payload["auth_backoff"] is True
    assert calls["n"] == 1  # heartbeat did not hammer either
    # Expire the circuit; next success closes it for good.
    scope = mod._auth_scope("https://hub.example", "k1")
    mod._AUTH_BACKOFF[scope] = mod.time.time() - 1
    _auth_opener(mod, monkeypatch,
                 [(200, {}, b'{"ok": true}')], calls)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="k1") == (200, {"ok": True})
    assert scope not in mod._AUTH_BACKOFF
    # The clear landed on disk too: a fresh process is not
    # blocked by the resurrected disk copy.
    mod2 = _load()
    calls2 = {"n": 0}
    _auth_opener(mod2, monkeypatch,
                 [(200, {}, b'{"ok": true}')], calls2)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="k1") == (200, {"ok": True})
    assert calls2["n"] == 1


def test_traffic_429_short_retry_after_still_retries(monkeypatch):
    """The traffic token bucket 429 (small Retry-After) keeps
    the old sleep-and-retry behaviour and opens no circuit."""
    mod = _load()
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)
    calls = {"n": 0}
    _auth_opener(mod, monkeypatch, [
        (429, {"Retry-After": "2"},
         b'{"detail": "polling rate limit; use ETag/304"}'),
        (200, {}, b'{"ok": true}')], calls)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="k2") == (200, {"ok": True})
    assert calls["n"] == 2 and len(sleeps) == 1
    assert mod._AUTH_BACKOFF == {}


def test_cmd_messages_pages_with_since_cursor(monkeypatch, capsys):
    """messages command pulls since+limit pages and merges by
    seq instead of one full-history body."""
    mod = _load()
    seen = []

    def fake_request(method, path, body=None, hub=None, key=None):
        seen.append(path)
        if path == "/tasks/t1/messages?since=0&limit=20":
            return 200, {"messages": [
                {"seq": 1, "sender_agent_id": "a",
                 "payload": {"text": "one"}},
                {"seq": 2, "sender_agent_id": "a",
                 "payload": {"text": "two"}}],
                "next_cursor": 2, "has_more": True}
        if path == "/tasks/t1/messages?since=2&limit=20":
            return 200, {"messages": [
                {"seq": 2, "sender_agent_id": "a",
                 "payload": {"text": "two"}},
                {"seq": 3, "sender_agent_id": "b",
                 "payload": {"text": "three"}}],
                "next_cursor": 3, "has_more": False}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    assert mod.cmd_messages(SimpleNamespace(task_id="t1")) == 0
    out = json.loads(capsys.readouterr().out)
    assert [m["text"] for m in out["messages"]] == [
        "one", "two", "three"]
    assert seen == ["/tasks/t1/messages?since=0&limit=20",
                    "/tasks/t1/messages?since=2&limit=20"]


def test_rate_limit_wait_uncapped_max_of_retry_after_and_local():
    """#jty691 wuse self-check: wait = max(Retry-After, local
    exponential), no 60s cap, jitter never below the floor."""
    import urllib.error
    mod = _load()
    exc300 = urllib.error.HTTPError(
        "https://hub.example/tasks", 429, "Too Many",
        {"Retry-After": "300"}, None)
    assert 300.0 <= mod._rate_limit_wait(exc300, 0) <= 360.0
    exc1 = urllib.error.HTTPError(
        "https://hub.example/tasks", 429, "Too Many",
        {"Retry-After": "1"}, None)
    # Local backoff wins when it is larger: attempt 3 -> 8s.
    assert 8.0 <= mod._rate_limit_wait(exc1, 3) <= 9.6
    exc_none = urllib.error.HTTPError(
        "https://hub.example/tasks", 429, "Too Many", {}, None)
    assert 1.0 <= mod._rate_limit_wait(exc_none, 0) <= 1.2
    assert 4.0 <= mod._rate_limit_wait(exc_none, 2) <= 4.8


def test_traffic_429_long_retry_after_opens_circuit_uncapped(
        monkeypatch, tmp_path):
    """A non-auth (traffic bucket) 429 with Retry-After past
    the inline threshold opens the persisted circuit for the
    full wait -- no cap, no early retry from any caller."""
    cache = tmp_path / "c.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache))
    mod = _load()
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)
    calls = {"n": 0}
    _auth_opener(mod, monkeypatch, [
        (429, {"Retry-After": "7200"},
         b'{"detail": "polling rate limit; use ETag/304"}')],
        calls)
    status, payload = mod.request(
        "GET", "/tasks", hub="https://hub.example", key="k9")
    assert status == 429 and calls["n"] == 1 and sleeps == []
    status, payload = mod.request(
        "GET", "/group-chats", hub="https://hub.example",
        key="k9")
    assert status == 429 and payload["auth_backoff"] is True
    assert payload["retry_after_seconds"] > 3600  # uncapped
    assert calls["n"] == 1


def test_401_backoff_escalates_and_persists(monkeypatch, tmp_path):
    """Consecutive 401s: 60s, then 120s, count survives a
    fresh process; success resets escalation to 60s."""
    cache = tmp_path / "c.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache))
    mod = _load()
    calls = {"n": 0}
    _auth_opener(mod, monkeypatch, [
        (401, {}, b'{"detail": "invalid agent credential"}')],
        calls)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="bad")[0] == 401
    scope = mod._auth_scope("https://hub.example", "bad")
    first = mod._AUTH_BACKOFF[scope] - mod.time.time()
    assert 55 < first <= 60
    # Expire naturally (disk until in the past, count kept),
    # fail again in a fresh process: 120s, not 60s.
    breaker = tmp_path / "c.json.auth-backoff.json"
    data = json.loads(breaker.read_text())
    data[scope] = mod.time.time() - 1
    breaker.write_text(json.dumps(data))
    mod2 = _load()
    calls2 = {"n": 0}
    _auth_opener(mod2, monkeypatch, [
        (401, {}, b'{"detail": "invalid agent credential"}')],
        calls2)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="bad")[0] == 401
    second = mod2._AUTH_BACKOFF[scope] - mod2.time.time()
    assert 115 < second <= 120
    # Expire, succeed: count cleared, next 401 is 60s again.
    mod2._AUTH_BACKOFF[scope] = mod2.time.time() - 1
    _auth_opener(mod2, monkeypatch,
                 [(200, {}, b'{"ok": true}')], calls2)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="bad") == (200, {"ok": True})
    assert scope not in mod2._AUTH_FAILURES
    _auth_opener(mod2, monkeypatch, [
        (401, {}, b'{"detail": "invalid agent credential"}')],
        calls2)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="bad")[0] == 401
    third = mod2._AUTH_BACKOFF[scope] - mod2.time.time()
    assert 55 < third <= 60


def test_watch_retry_wait_max_and_garbage_variants():
    mod = _load()
    assert mod._watch_retry_wait(
        {"retry_after_seconds": 300}, 1.0) == (300.0, True)
    assert mod._watch_retry_wait(
        {"retry_after_seconds": 2}, 8.0) == (8.0, True)
    for bad in (None, {}, {"retry_after_seconds": True},
                {"retry_after_seconds": "300"},
                {"retry_after_seconds": float("nan")},
                {"retry_after_seconds": float("inf")},
                {"retry_after_seconds": 0},
                {"retry_after_seconds": -5},
                {"detail": "x"}, "nope", [1]):
        assert mod._watch_retry_wait(bad, 4.0) == (4.0, False)


def test_watch_loop_honours_retry_after_second_layer(monkeypatch):
    """Watch loop: a 429 carrying retry_after_seconds=300
    sleeps >=300 (floor jitter), not the local 1s backoff."""
    mod = _load()
    responses = iter([
        (429, {"detail": "auth backoff circuit open",
               "retry_after_seconds": 300,
               "auth_backoff": True}),
        (401, {"detail": "revoked"}),
    ])
    monkeypatch.setattr(
        mod, "request", lambda *a, **kw: next(responses))
    sleeps = []
    monkeypatch.setattr(
        mod, "_watch_sleep",
        lambda s, floor=False: sleeps.append((s, floor)))
    monkeypatch.setattr(mod, "AGENT_ID", "xuse")
    args = SimpleNamespace(
        wait=25, since=0, limit=50, ack=False, loop=True,
        mark_working=False)
    assert mod.cmd_watch(args) == 1
    assert sleeps == [(300.0, True)]


def test_retry_after_garbage_variants_never_poison_breaker():
    import urllib.error
    mod = _load()
    for raw in ("inf", "-inf", "nan", "-5", "0", "abc", "", None):
        exc = urllib.error.HTTPError(
            "https://hub.example/tasks", 429, "Too Many",
            {"Retry-After": raw} if raw is not None else {}, None)
        assert mod._auth_backoff_wait(exc) == 0.0, raw
    exc = urllib.error.HTTPError(
        "https://hub.example/tasks", 429, "Too Many",
        {"Retry-After": "300"}, None)
    assert mod._auth_backoff_wait(exc) == 300.0
    # Escalation exponent cannot overflow float.
    mod._AUTH_FAILURES["s"] = 5000
    assert mod._auth_failure_record("s") > 0
