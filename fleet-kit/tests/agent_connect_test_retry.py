# Part of test_agent_connect.py (#jty691 retry/circuit variants);
# exec'd into the facade namespace -- not importable standalone.
# New sibling part so existing test parts keep their ceilings.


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


def test_messages_poll_sends_inm_and_replays_304_across_processes(
        monkeypatch, tmp_path):
    """#jty691 messages INM was 0 live: the paged messages path
    (since+limit) must cache its ETag persisted, so a fresh
    process sends If-None-Match on the identical page and a
    304 replays the cached page body."""
    cache_file = tmp_path / "state.json.etag-cache.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache_file))
    seen = []
    import urllib.error

    class FakeResp:
        status = 200
        headers = {"ETag": 'W/"msg1"'}

        def read(self):
            return (b'{"messages": [{"seq": 1, "payload": '
                    b'{"text": "hi"}}], "next_cursor": 1, '
                    b'"has_more": false}')

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            headers = dict(req.header_items())
            seen.append((req.full_url, headers))
            if headers.get("If-none-match") == 'W/"msg1"':
                raise urllib.error.HTTPError(
                    req.full_url, 304, "Not Modified", {}, None)
            return FakeResp()

    path = "/tasks/t1/messages?since=1&limit=20"
    mod = _load()
    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())
    status, payload = mod.request(
        "GET", path, hub="https://hub.example", key="key-a")
    assert status == 200 and payload["next_cursor"] == 1
    assert "If-none-match" not in seen[0][1]
    mod2 = _load()
    monkeypatch.setattr(
        mod2.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())
    status, payload = mod2.request(
        "GET", path, hub="https://hub.example", key="key-a")
    assert status == 200 and payload["messages"][0]["seq"] == 1
    assert seen[1][1].get("If-none-match") == 'W/"msg1"'
    assert seen[1][0].endswith(path)


def test_etag_recency_active_entry_survives_eviction(
        monkeypatch, tmp_path):
    """Updating / 304-hitting an entry refreshes its recency:
    with a full cache the active polling path is not evicted
    by newer one-off entries."""
    cache_file = tmp_path / "c.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache_file))
    mod = _load()
    mod._ETAG_CACHE_MAX = 3
    seen = []
    _etag_opener(mod, monkeypatch, seen)
    for p in ("/tasks", "/group-chats", "/agents"):
        assert mod.request(
            "GET", p, hub="https://hub.example",
            key="key-a")[0] == 200
    # 304 hit on /tasks refreshes it to newest.
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="key-a")[0] == 200
    assert seen[-1].get("If-none-match") == 'W/"abc"'
    # Two new entries evict the two stale ones, not /tasks.
    for p in ("/bootstrap", "/approvals"):
        assert mod.request(
            "GET", p, hub="https://hub.example",
            key="key-a")[0] == 200
    paths = {k[1] for k in mod._ETAG_CACHE}
    assert "/tasks" in paths
    assert "/group-chats" not in paths
