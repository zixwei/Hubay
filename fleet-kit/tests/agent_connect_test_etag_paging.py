def test_request_etag_cache_sends_inm_and_replays_304(monkeypatch):
    """#jty691 INM0 fix: polling GETs cache ETag+body per
    hub+path+credential scope, resend If-None-Match, and a 304
    (urllib HTTPError) replays the cached body as 200. A
    different credential never replays another scope's body."""
    import urllib.error
    mod = _load()
    seen = []

    class FakeResp:
        status = 200
        headers = {"ETag": 'W/"abc"'}

        def read(self):
            return b'{"v": 1}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            headers = dict(req.header_items())
            seen.append(headers)
            if headers.get("If-none-match") == 'W/"abc"':
                raise urllib.error.HTTPError(
                    req.full_url, 304, "Not Modified", {}, None)
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener", lambda *a, **k: FakeOpener())
    status, payload = mod.request(
        "GET", "/tasks", hub="https://hub.example", key="key-a")
    assert (status, payload) == (200, {"v": 1})
    assert "If-none-match" not in seen[0]
    assert seen[0].get("Accept-encoding") == "gzip"
    status, payload = mod.request(
        "GET", "/tasks", hub="https://hub.example", key="key-a")
    assert (status, payload) == (200, {"v": 1})
    assert seen[1].get("If-none-match") == 'W/"abc"'
    # Different credential: no INM from key-a's scope, full fetch.
    status, payload = mod.request(
        "GET", "/tasks", hub="https://hub.example", key="key-b")
    assert (status, payload) == (200, {"v": 1})
    assert "If-none-match" not in seen[2]
    assert all("key-a" not in str(k) for k in mod._ETAG_CACHE)


def test_request_incomplete_read_retries_beyond_old_budget(monkeypatch):
    # 2026-12-29 现网: /tasks 约 75% 尝试 IncompleteRead, 旧 3 尝试
    # 全败常见。4 次截断后第 5 次成功必须能读通。
    import http.client
    mod = _load()
    outcomes = [http.client.IncompleteRead(b"x" * 3307, 3823)] * 4
    outcomes.append(_FakeResp(b'{"ok": true}'))
    calls = _opener_seq(mod, monkeypatch, outcomes)
    status, data = mod.request("GET", "/tasks")
    assert (status, data) == (200, {"ok": True})
    assert calls["n"] == 5


def test_fetch_tasks_paged_small_pages_ascending(monkeypatch):
    mod = _load()
    # 25 rows newest-first pages of 10, each page ascending.
    rows = [{"task_id": f"t{i:02d}"} for i in range(25)]
    pages = {None: rows[15:], "t15": rows[5:15], "t05": rows[:5]}
    seen_paths = []

    def fake_request(method, path, body=None, hub=None, key=None):
        seen_paths.append(path)
        cursor = None
        if "before_task_id=" in path:
            cursor = path.split("before_task_id=")[1]
        return 200, list(pages[cursor])

    monkeypatch.setattr(mod, "request", fake_request)
    status, tasks = mod._fetch_tasks_paged()
    assert status == 200
    assert [t["task_id"] for t in tasks] == [r["task_id"] for r in rows]
    assert seen_paths == [
        "/tasks?limit=10",
        "/tasks?limit=10&before_task_id=t15",
        "/tasks?limit=10&before_task_id=t05",
    ]


def test_fetch_tasks_paged_propagates_failure(monkeypatch):
    mod = _load()
    monkeypatch.setattr(
        mod, "request",
        lambda *a, **kw: (0, {"detail": "cannot reach Hub"}))
    status, payload = mod._fetch_tasks_paged()
    assert status == 0 and "detail" in payload


def _etag_opener(mod, monkeypatch, seen):
    import urllib.error

    class FakeResp:
        status = 200
        headers = {"ETag": 'W/"abc"'}

        def read(self):
            return b'{"v": 1}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            headers = dict(req.header_items())
            seen.append(headers)
            if headers.get("If-none-match") == 'W/"abc"':
                raise urllib.error.HTTPError(
                    req.full_url, 304, "Not Modified", {}, None)
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())


def test_etag_cache_persists_across_processes(monkeypatch, tmp_path):
    """#jty691: one-shot inbox processes must reuse the ETag a
    previous process stored beside the state file, so the first
    GET of a fresh process already sends If-None-Match."""
    cache_file = tmp_path / "state.json.etag-cache.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache_file))
    seen = []
    mod = _load()
    _etag_opener(mod, monkeypatch, seen)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="key-a") == (200, {"v": 1})
    assert "If-none-match" not in seen[0]
    assert cache_file.exists()
    assert oct(cache_file.stat().st_mode)[-3:] == "600"
    assert "key-a" not in cache_file.read_text()
    # Fresh module instance = fresh process: INM on first GET.
    mod2 = _load()
    _etag_opener(mod2, monkeypatch, seen)
    assert mod2.request(
        "GET", "/tasks", hub="https://hub.example",
        key="key-a") == (200, {"v": 1})
    assert seen[1].get("If-none-match") == 'W/"abc"'


def test_etag_cache_corrupt_file_fails_open(monkeypatch, tmp_path):
    cache_file = tmp_path / "cache.json"
    cache_file.write_text("{not json")
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache_file))
    seen = []
    mod = _load()
    _etag_opener(mod, monkeypatch, seen)
    assert mod.request(
        "GET", "/tasks", hub="https://hub.example",
        key="key-a") == (200, {"v": 1})
    # Corrupt file was replaced by a valid cache on persist.
    assert json.loads(cache_file.read_text())["etag"]


def test_request_429_get_retries_after_retry_after(monkeypatch):
    """#jty691: GET 429 waits Retry-After (capped, jittered) and
    retries; write requests never retry on 429."""
    import urllib.error
    mod = _load()
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)
    calls = {"n": 0}

    class FakeResp:
        status = 200
        headers = {}

        def read(self):
            return b'{"ok": true}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 429, "Too Many",
                    {"Retry-After": "2"}, None)
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())
    assert mod.request("GET", "/tasks", hub="https://hub.example") == (200, {"ok": True})
    assert calls["n"] == 2
    assert len(sleeps) == 1 and 2.0 <= sleeps[0] <= 2.4
    # No Retry-After header: exponential 1s base.
    calls["n"] = 0
    sleeps.clear()

    class NoHeaderOpener(FakeOpener):
        def open(self, req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 429, "Too Many", {}, None)
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: NoHeaderOpener())
    assert mod.request("GET", "/tasks", hub="https://hub.example") == (200, {"ok": True})
    assert len(sleeps) == 1 and 1.0 <= sleeps[0] <= 1.2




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
