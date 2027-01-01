def test_inbox_incremental_messages_merge(monkeypatch, tmp_path):
    """#jty691: second inbox run fetches ?since=<cursor> only and
    merges fresh messages into cached history, output shape and
    order unchanged, no _seq leaking."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []
    full = [
        {"seq": 1, "sender_agent_id": "muse",
         "recipient_agent_id": "xuse", "event_type": "dm",
         "payload": {"text": "one"}},
        {"seq": 2, "sender_agent_id": "xuse",
         "recipient_agent_id": "muse", "event_type": "dm",
         "payload": {"text": "two"}},
    ]

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        if path == "/tasks/t1/messages?since=0&limit=20":
            return 200, {"messages": full, "total": 2,
                         "has_more": False, "next_cursor": 2}
        if path == "/tasks/t1/messages?since=2&limit=20":
            return 200, {
                "messages": [
                    {"seq": 3, "sender_agent_id": "muse",
                     "recipient_agent_id": "xuse",
                     "event_type": "dm",
                     "payload": {"text": "three"}}],
                "total": 3, "has_more": False, "next_cursor": 3}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    task = {"task_id": "t1", "status": "submitted"}
    status, entry = mod._task_with_messages(task, incremental=True)
    assert status == 200
    assert [m["text"] for m in entry["messages"]] == ["one", "two"]
    # Fresh process: cursor + history come from disk.
    mod2 = _load()
    mod2.HUB_URL = "https://hub.example"
    mod2.AGENT_KEY = "key-a"
    monkeypatch.setattr(mod2, "request", fake_request)
    status, entry = mod2._task_with_messages(task, incremental=True)
    assert status == 200
    assert [m["text"] for m in entry["messages"]] == [
        "one", "two", "three"]
    assert all("_seq" not in m for m in entry["messages"])
    assert calls == ["/tasks/t1/messages?since=0&limit=20",
                     "/tasks/t1/messages?since=2&limit=20"]


def test_inbox_incremental_old_hub_bare_list_downgrades(
        monkeypatch, tmp_path):
    """Old Hub ignoring ?since= answers a bare list: replace
    history, never duplicate."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    msgs = [{"seq": 1, "sender_agent_id": "muse",
             "recipient_agent_id": "xuse", "event_type": "dm",
             "payload": {"text": "one"}}]
    monkeypatch.setattr(
        mod, "request", lambda *a, **k: (200, msgs))
    task = {"task_id": "t1", "status": "submitted"}
    assert mod._task_with_messages(
        task, incremental=True)[0] == 200
    status, entry = mod._task_with_messages(task, incremental=True)
    assert status == 200
    assert [m["text"] for m in entry["messages"]] == ["one"]


def _msg(seq, text):
    return {"seq": seq, "sender_agent_id": "muse",
            "recipient_agent_id": "xuse", "event_type": "dm",
            "payload": {"text": text}}


def test_inbox_messages_paging_seeds_cursor_on_truncation(
        monkeypatch, tmp_path):
    """First fetch pages limit+since; page 2 truncates (status 0
    at every halved limit) -> partial history + messages_error,
    cursor persisted at page 1 so the next run resumes since=2
    instead of refetching the whole 32KB body."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []
    state = {"fail_page2": True}

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        if path == "/tasks/t1/messages?since=0&limit=20":
            return 200, {"messages": [_msg(1, "one"), _msg(2, "two")],
                         "total": 3, "has_more": True,
                         "next_cursor": 2}
        if path.startswith("/tasks/t1/messages?since=2&limit="):
            if state["fail_page2"]:
                return 0, {"detail": "cannot reach Hub: "
                                     "IncompleteRead(28811, 32241)"}
            return 200, {"messages": [_msg(3, "three")],
                         "total": 3, "has_more": False,
                         "next_cursor": 3}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    task = {"task_id": "t1", "status": "submitted"}
    status, entry = mod._task_with_messages(task, incremental=True)
    assert status == 200
    assert [m["text"] for m in entry["messages"]] == ["one", "two"]
    assert entry["messages_error"]["status"] == 0
    assert "IncompleteRead" in entry["messages_error"]["detail"]
    # Halving retries: same page, limit 20 -> 10 -> 5, then stop.
    assert calls == ["/tasks/t1/messages?since=0&limit=20",
                     "/tasks/t1/messages?since=2&limit=20",
                     "/tasks/t1/messages?since=2&limit=10",
                     "/tasks/t1/messages?since=2&limit=5"]
    # Fresh process resumes from the seeded cursor, no refetch
    # of page 1, no duplicate or lost messages.
    state["fail_page2"] = False
    mod2 = _load()
    mod2.HUB_URL = "https://hub.example"
    mod2.AGENT_KEY = "key-a"
    monkeypatch.setattr(mod2, "request", fake_request)
    status, entry = mod2._task_with_messages(task, incremental=True)
    assert status == 200 and "messages_error" not in entry
    assert [m["text"] for m in entry["messages"]] == [
        "one", "two", "three"]
    assert calls[-1] == "/tasks/t1/messages?since=2&limit=20"


def test_inbox_messages_truncation_halving_recovers(
        monkeypatch, tmp_path):
    """Truncated page succeeds after limit halves (smaller body
    lands): no degradation recorded."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        if "limit=20" in path or "limit=10" in path:
            return 0, {"detail": "IncompleteRead(20509, 32241)"}
        return 200, {"messages": [_msg(1, "one")], "total": 1,
                     "has_more": False, "next_cursor": 1}

    monkeypatch.setattr(mod, "request", fake_request)
    status, entry = mod._task_with_messages(
        {"task_id": "t1", "status": "submitted"}, incremental=True)
    assert status == 200 and "messages_error" not in entry
    assert [m["text"] for m in entry["messages"]] == ["one"]
    assert calls == ["/tasks/t1/messages?since=0&limit=20",
                     "/tasks/t1/messages?since=0&limit=10",
                     "/tasks/t1/messages?since=0&limit=5"]


def test_inbox_one_task_degrades_others_continue(
        monkeypatch, capsys):
    """t1 messages always 500, t2 fine: inbox exit 0, t2 text
    present, t1 in degraded[] with endpoint+status, stderr
    records the failed endpoint."""
    mod = _load()
    mod.AGENT_ID = "xuse"

    def fake_request(method, path, body=None, hub=None, key=None):
        if path.startswith("/tasks?"):
            return 200, [
                {"task_id": "t1", "agent_id": "xuse",
                 "status": "working", "title": "bad"},
                {"task_id": "t2", "agent_id": "xuse",
                 "status": "working", "title": "good"}]
        if path == "/group-chats":
            return 200, []
        if path.startswith("/tasks/t1/messages"):
            return 500, {"detail": "boom"}
        if path.startswith("/tasks/t2/messages"):
            return 200, {"messages": [_msg(1, "hello")],
                         "total": 1, "has_more": False,
                         "next_cursor": 1}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    assert mod.cmd_inbox(None) == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    by_id = {t["task_id"]: t for t in out["open_tasks"]}
    assert by_id["t2"]["messages"][0]["text"] == "hello"
    assert by_id["t1"]["messages"] == []
    assert len(out["degraded"]) == 1
    assert out["degraded"][0]["task_id"] == "t1"
    assert out["degraded"][0]["endpoint"].startswith(
        "/tasks/t1/messages?since=0&limit=")
    assert "degraded task t1" in captured.err


def test_inbox_304_replay_keeps_cursor(monkeypatch, tmp_path):
    """No new messages: same since URL revalidates with
    If-None-Match, 304 replays the cached page, cursor and
    history unchanged (304 seeds/keeps cursor, never regress)."""
    import urllib.error
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    # Seed cursor=2 history as a previous run persisted it.
    mod._load_persisted_cache()
    scope = mod._INBOX_CURSORS.setdefault(
        mod._inbox_scope_key(), {})
    scope["t1"] = {"cursor": 2, "messages": [
        {"sender_agent_id": "muse", "recipient_agent_id": "xuse",
         "event_type": "dm", "text": "two", "_seq": 2}]}
    mod._persist_cache()
    seen = []
    body = json.dumps(
        {"messages": [], "total": 1, "has_more": False,
         "next_cursor": 2}).encode()

    class FakeResp:
        status = 200
        headers = {"ETag": 'W/"page2"'}

        def read(self):
            return body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            headers = dict(req.header_items())
            seen.append((req.full_url, headers))
            if headers.get("If-none-match") == 'W/"page2"':
                raise urllib.error.HTTPError(
                    req.full_url, 304, "Not Modified", {}, None)
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())
    task = {"task_id": "t1", "status": "submitted"}
    status, entry = mod._task_with_messages(task, incremental=True)
    assert status == 200
    assert [m["text"] for m in entry["messages"]] == ["two"]
    # Fresh process: cursor from disk, same URL, INM sent, 304.
    mod2 = _load()
    mod2.HUB_URL = "https://hub.example"
    mod2.AGENT_KEY = "key-a"
    monkeypatch.setattr(
        mod2.urllib.request, "build_opener",
        lambda *a, **k: FakeOpener())
    status, entry = mod2._task_with_messages(task, incremental=True)
    assert status == 200 and "messages_error" not in entry
    assert [m["text"] for m in entry["messages"]] == ["two"]
    assert seen[-1][0].endswith("/tasks/t1/messages?since=2&limit=20")
    assert seen[-1][1].get("If-none-match") == 'W/"page2"'
    saved = json.loads(
        (tmp_path / "cache.json").read_text())["inbox_cursors"]
    cursors = [v["t1"]["cursor"] for v in saved.values()
               if "t1" in v]
    assert cursors == [2]


def test_inbox_degraded_skips_ack(monkeypatch, capsys):
    """B-ACK-ON-DEGRADED: t1 messages 500 -> degraded non-empty,
    cmd_inbox(ack=True) must NOT ack the unread delivery.
    Clean run (no degradation) still acks (legal baseline)."""
    mod = _load()
    mod.AGENT_ID = "xuse"
    state = {"fail": True}
    ack_calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        if path.startswith("/tasks?"):
            return 200, [{"task_id": "t1", "agent_id": "xuse",
                          "status": "working", "title": "ping"}]
        if path == "/group-chats":
            return 200, []
        if path.startswith("/tasks/t1/messages"):
            if state["fail"]:
                return 500, {"detail": "boom"}
            return 200, {"messages": [_msg(1, "hi")], "total": 1,
                         "has_more": False, "next_cursor": 1}
        if path == "/deliveries/mine?status=pending":
            ack_calls.append(path)
            return 200, [{"delivery_id": "d1"}]
        if path == "/deliveries/d1/ack":
            ack_calls.append(path)
            return 200, {}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    args = SimpleNamespace(ack=True)
    assert mod.cmd_inbox(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["degraded"]) == 1
    assert out["acked_deliveries"] == []
    assert out["ack_skipped_degraded"] is True
    assert ack_calls == []  # unread delivery never acked
    # Baseline: clean inbox acks as before.
    state["fail"] = False
    assert mod.cmd_inbox(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["degraded"] == []
    assert out["acked_deliveries"] == ["d1"]
    assert out["ack_skipped_degraded"] is False
    assert ack_calls == ["/deliveries/mine?status=pending",
                         "/deliveries/d1/ack"]


def test_inbox_cursor_cap_evicts_on_disk_and_reload(
        monkeypatch, tmp_path):
    """B-CURSOR-CAP-RESURRECT: 300 tasks persisted -> disk holds
    256, evicted oldest stay evicted after a fresh-process
    reload + persist (old disk merge must not resurrect)."""
    cache = tmp_path / "cache.json"
    monkeypatch.setenv("OCTOPUS_ETAG_CACHE_FILE", str(cache))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    mod._load_persisted_cache()
    scope = mod._INBOX_CURSORS.setdefault(
        mod._inbox_scope_key(), {})
    for i in range(300):
        mod._persist_inbox_task(scope, f"t{i}", i, [])
    assert len(scope) == 256
    saved = json.loads(cache.read_text())["inbox_cursors"]
    disk_scope = next(iter(saved.values()))
    assert len(disk_scope) == 256
    assert "t0" not in disk_scope and "t43" not in disk_scope
    assert "t44" in disk_scope and "t299" in disk_scope
    # Fresh process reload: still 256, and a further persist
    # (e.g. an ETag write) must not resurrect the evicted 44.
    mod2 = _load()
    mod2.HUB_URL = "https://hub.example"
    mod2.AGENT_KEY = "key-a"
    mod2._load_persisted_cache()
    scope2 = mod2._INBOX_CURSORS[mod2._inbox_scope_key()]
    assert len(scope2) == 256 and "t0" not in scope2
    mod2._persist_cache()
    disk_scope = next(iter(
        json.loads(cache.read_text())["inbox_cursors"].values()))
    assert len(disk_scope) == 256 and "t0" not in disk_scope
    # Legacy over-cap disk file: load caps, persist prunes.
    legacy = {"etag": [], "inbox_cursors": {
        mod._inbox_scope_key(): {
            f"old{i}": {"cursor": i, "messages": []}
            for i in range(300)}}}
    cache.write_text(json.dumps(legacy))
    mod3 = _load()
    mod3.HUB_URL = "https://hub.example"
    mod3.AGENT_KEY = "key-a"
    mod3._load_persisted_cache()
    scope3 = mod3._INBOX_CURSORS[mod3._inbox_scope_key()]
    assert len(scope3) == 256 and "old0" not in scope3
    mod3._persist_cache()
    disk_scope = next(iter(
        json.loads(cache.read_text())["inbox_cursors"].values()))
    assert len(disk_scope) == 256 and "old0" not in disk_scope


@pytest.mark.parametrize("stuck_cursor", [0, -5, None, "junk"])
def test_inbox_has_more_nonadvancing_cursor_degrades_once(
        monkeypatch, tmp_path, stuck_cursor):
    """B-NOPROGRESS-PAGE-LOOP: has_more true but next_cursor
    does not advance past the page's since -> degrade after
    ONE call, never 100 identical page fetches."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        return 200, {"messages": [_msg(1, "one")], "total": 9,
                     "has_more": True,
                     "next_cursor": stuck_cursor}

    monkeypatch.setattr(mod, "request", fake_request)
    status, entry = mod._task_with_messages(
        {"task_id": "t1", "status": "submitted"},
        incremental=True)
    assert status == 200
    assert len(calls) == 1
    assert "non-advancing" in entry["messages_error"]["detail"]
    assert [m["text"] for m in entry["messages"]] == ["one"]


def test_inbox_has_more_stuck_on_second_page_degrades(
        monkeypatch, tmp_path):
    """Sibling variant: page 1 advances (0->2), page 2 repeats
    next_cursor=2 with has_more -> degrade after 2 calls total,
    page-1 history kept, cursor stays 2 for next-run resume."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        return 200, {"messages": [_msg(1, "one"), _msg(2, "two")],
                     "total": 9, "has_more": True,
                     "next_cursor": 2}

    monkeypatch.setattr(mod, "request", fake_request)
    status, entry = mod._task_with_messages(
        {"task_id": "t1", "status": "submitted"},
        incremental=True)
    assert status == 200
    assert calls == ["/tasks/t1/messages?since=0&limit=20",
                     "/tasks/t1/messages?since=2&limit=20"]
    assert "non-advancing" in entry["messages_error"]["detail"]
    assert [m["text"] for m in entry["messages"]] == ["one", "two"]


def test_inbox_has_more_fake_progress_degrades(
        monkeypatch, tmp_path):
    """Sibling variant (LightVela second read): next_cursor
    keeps advancing but every page repeats seq=1 -> degrade
    once the page carries nothing past the cursor, not 100
    calls. Empty in-memory scope must not wipe disk scope."""
    monkeypatch.setenv(
        "OCTOPUS_ETAG_CACHE_FILE", str(tmp_path / "cache.json"))
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "key-a"
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append(path)
        return 200, {"messages": [_msg(1, "one")], "total": 9,
                     "has_more": True,
                     "next_cursor": 10 * len(calls)}

    monkeypatch.setattr(mod, "request", fake_request)
    status, entry = mod._task_with_messages(
        {"task_id": "t1", "status": "submitted"},
        incremental=True)
    assert status == 200
    assert len(calls) == 2
    assert "non-advancing messages" in \
        entry["messages_error"]["detail"]
    # Empty-scope guard: fresh module, scope created empty
    # without loading disk, persist keeps the disk scope.
    mod2 = _load()
    mod2.HUB_URL = "https://hub.example"
    mod2.AGENT_KEY = "key-a"
    mod2._INBOX_CURSORS[mod2._inbox_scope_key()] = {}
    mod2._persist_cache()
    saved = json.loads(
        (tmp_path / "cache.json").read_text())["inbox_cursors"]
    assert any("t1" in v for v in saved.values())
