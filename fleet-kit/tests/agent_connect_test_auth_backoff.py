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
