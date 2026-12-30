"""agent_connect.py inbox must keep the #91 read-message capability:
listing open tasks alone hides a DM's text, which lives in the task.body
message. Inbox fetches each open task's messages and surfaces the text.
It must also surface tasks I sent (created_by_agent_id == me) with their
messages, or the DM sender can never read the reply (#90 review)."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "agent_connect.py"


def _load():
    spec = importlib.util.spec_from_file_location("agent_connect", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_inbox_reads_task_messages(monkeypatch, capsys):
    mod = _load()
    mod.AGENT_ID = "xuse"
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        if path.startswith("/tasks?"):
            return 200, [
                {"task_id": "t1", "agent_id": "xuse", "status": "submitted",
                 "title": "ping"},
                {"task_id": "t2", "agent_id": "muse", "status": "submitted",
                 "title": "not mine"},
                {"task_id": "t3", "agent_id": "xuse", "status": "completed",
                 "title": "done"},
            ]
        if path == "/group-chats":
            return 200, []
        if path == "/tasks/t1/messages?since=0&limit=20":
            return 200, [
                {"sender_agent_id": "muse", "recipient_agent_id": "xuse",
                 "event_type": "task.body",
                 "payload": {"text": "ping 12345"}},
                {"sender_agent_id": "muse", "recipient_agent_id": "xuse",
                 "event_type": "task.message",
                 "payload": json.dumps({"text": "second line"})},
            ]
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    assert mod.cmd_inbox(None) == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["task_id"] for t in out["open_tasks"]] == ["t1"]
    texts = [m["text"] for m in out["open_tasks"][0]["messages"]]
    assert texts == ["ping 12345", "second line"]
    assert ("GET", "/tasks/t1/messages?since=0&limit=20") in calls
    assert out["degraded"] == []


def test_inbox_message_fetch_failure_degrades(monkeypatch, capsys):
    mod = _load()
    mod.AGENT_ID = "xuse"

    def fake_request(method, path, body=None, hub=None, key=None):
        if path.startswith("/tasks?"):
            return 200, [{"task_id": "t1", "agent_id": "xuse",
                          "status": "working", "title": "ping"}]
        if path == "/group-chats":
            return 200, []
        return 500, {"detail": "boom"}

    monkeypatch.setattr(mod, "request", fake_request)
    # Per-task degradation: one task's messages 500 must not
    # fail the whole inbox; failure recorded under degraded[].
    assert mod.cmd_inbox(None) == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["task_id"] for t in out["open_tasks"]] == ["t1"]
    assert out["open_tasks"][0]["messages"] == []
    assert out["degraded"][0]["task_id"] == "t1"
    assert out["degraded"][0]["status"] == 500
    assert "boom" in out["degraded"][0]["detail"]


class _FakeHub:
    """Minimal Hub stand-in: POST /tasks stamps created_by_agent_id from
    the caller's identity (mod.AGENT_ID, as the real Hub derives it from
    the agent credential) and stores body as a task.body message."""

    def __init__(self, mod):
        self.mod = mod
        self.tasks = []
        self.messages = {}

    def request(self, method, path, body=None, hub=None, key=None):
        if method == "POST" and path == "/tasks":
            task = {"task_id": f"t{len(self.tasks) + 1}",
                    "agent_id": body["agent_id"], "title": body["title"],
                    "status": "submitted",
                    "created_by_agent_id": self.mod.AGENT_ID}
            self.tasks.append(task)
            self.messages[task["task_id"]] = [{
                "sender_agent_id": self.mod.AGENT_ID,
                "recipient_agent_id": body["agent_id"],
                "event_type": "task.body",
                "payload": {"text": body["body"]},
            }]
            return 200, task
        if method == "GET" and path.startswith("/tasks?"):
            return 200, [dict(t) for t in self.tasks]
        if method == "GET" and path == "/group-chats":
            return 200, []
        if path.startswith("/tasks/") and "/messages" in path:
            task_id = path.split("/")[2]
            if method == "GET":
                return 200, list(self.messages.get(task_id, []))
            if method == "POST":
                self.messages[task_id].append({
                    "sender_agent_id": body["sender_agent_id"],
                    "recipient_agent_id": None,
                    "event_type": body["event_type"],
                    "payload": body["payload"],
                })
                return 200, {"ok": True}
        raise AssertionError((method, path))


def test_dm_roundtrip_sender_reads_reply(monkeypatch, capsys):
    mod = _load()
    monkeypatch.setattr(mod, "request", _FakeHub(mod).request)
    long_dm = "please review the full plan: " + "x" * 120
    long_reply = "reviewed, here is the whole answer: " + "y" * 120
    assert len(long_dm) > 80 and len(long_reply) > 80

    # A DMs B; the title is truncated to 80 chars, the body is not.
    mod.AGENT_ID = "agent-a"
    assert mod.cmd_dm(SimpleNamespace(agent="agent-b", text=long_dm)) == 0
    task_id = json.loads(capsys.readouterr().out)["task_id"]

    # B's inbox shows the full DM text, not the truncated title.
    mod.AGENT_ID = "agent-b"
    assert mod.cmd_inbox(None) == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["task_id"] for t in out["open_tasks"]] == [task_id]
    assert out["sent_tasks"] == []
    assert [m["text"] for m in out["open_tasks"][0]["messages"]] == [long_dm]

    # B replies; A reads the full reply back via inbox sent_tasks and
    # via the messages command.
    assert mod.cmd_reply(SimpleNamespace(task_id=task_id,
                                         text=long_reply)) == 0
    capsys.readouterr()
    mod.AGENT_ID = "agent-a"
    assert mod.cmd_inbox(None) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["open_tasks"] == []
    assert [t["task_id"] for t in out["sent_tasks"]] == [task_id]
    texts = [m["text"] for m in out["sent_tasks"][0]["messages"]]
    assert texts == [long_dm, long_reply]

    assert mod.cmd_messages(SimpleNamespace(task_id=task_id)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["task_id"] == task_id
    assert [m["text"] for m in out["messages"]] == [long_dm, long_reply]


def test_messages_error_path_surfaces(monkeypatch, capsys):
    # Non-participant 403 (Hub participant check) and unknown-task 404
    # must surface as a nonzero exit with the Hub detail, not empty text.
    mod = _load()
    for status, detail in (
        (403, "agent is not a participant of this task"),
        (404, "task not found"),
    ):
        monkeypatch.setattr(
            mod, "request",
            lambda *a, s=status, d=detail, **k: (s, {"detail": d}))
        assert mod.cmd_messages(SimpleNamespace(task_id="t9")) == 1
        assert detail in capsys.readouterr().out


def test_inbox_self_dm_not_duplicated(monkeypatch, capsys):
    mod = _load()
    monkeypatch.setattr(mod, "request", _FakeHub(mod).request)
    mod.AGENT_ID = "agent-a"
    assert mod.cmd_dm(SimpleNamespace(agent="agent-a", text="note to self")) == 0
    task_id = json.loads(capsys.readouterr().out)["task_id"]
    assert mod.cmd_inbox(None) == 0
    out = json.loads(capsys.readouterr().out)
    assert [t["task_id"] for t in out["open_tasks"]] == [task_id]
    assert out["sent_tasks"] == []


def test_request_carries_serveo_skip_warning_header(monkeypatch):
    """#95 follow-up R4: serveo anonymous tunnels show a browser warning
    page; API requests must carry serveo-skip-browser-warning or redeem /
    heartbeat via a serveo address can be answered by the warning page."""
    mod = _load()
    captured = {}

    class FakeResp:
        status = 200

        def read(self):
            return b"{}"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            captured["headers"] = dict(req.header_items())
            return FakeResp()

    monkeypatch.setattr(
        mod.urllib.request, "build_opener", lambda *a, **k: FakeOpener())
    status, _ = mod.request("POST", "/agents/redeem", {"code": "x"},
                            hub="https://x.serveousercontent.com")
    assert status == 200
    # urllib capitalizes header names.
    assert captured["headers"].get("Serveo-skip-browser-warning") == "true"


# --- Skillpedia slices 2+3 (#wh7dgs): skills-search/get/install ---

import hashlib


def _skill_payload(content="# Demo skill\n\nDo the thing.\n"):
    raw = content.encode("utf-8")
    return {
        "skill": {"slug": "demo-skill", "name": "Demo", "risk": "low",
                  "stars": 7, "dangerous": False},
        "content": content,
        "integrity": {"method": "sha256", "sha256": hashlib.sha256(raw).hexdigest(),
                      "bytes": len(raw)},
        "stale": False,
        "notice": "reference only",
    }


def test_skills_search_builds_query_and_prints_lines(monkeypatch, capsys):
    mod = _load()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        return 200, {
            "query": "pdf 表格", "category": "文档", "total": 2,
            "results": [
                {"slug": "pdf-tables", "name": "PDF Tables",
                 "category": "文档", "description": "extract tables",
                 "stars": 12, "risk": "low"},
                {"slug": "pdf-merge", "name": "PDF Merge",
                 "category": "文档", "description": None},
            ],
            "index": {"stale": True},
        }

    monkeypatch.setattr(mod, "request", fake_request)
    args = SimpleNamespace(query="pdf 表格", category="文档", limit=5,
                           json=False)
    assert mod.cmd_skills_search(args) == 0
    method, path = calls[0]
    assert method == "GET" and path.startswith("/skills/search?")
    assert "q=pdf+%E8%A1%A8%E6%A0%BC" in path
    assert "category=%E6%96%87%E6%A1%A3" in path and "limit=5" in path
    out = capsys.readouterr().out
    assert "2 skill(s) found, showing 2" in out and "stale" in out
    assert "pdf-tables\tPDF Tables [文档] stars=12 risk=low - extract tables" in out
    assert "stars=?" in out  # 无星标数据不编造 0
    assert "reputation, not safety" in out
    assert "pdf-merge\tPDF Merge [文档]" in out


def test_skills_search_json_and_error_and_bad_limit(monkeypatch, capsys):
    mod = _load()
    monkeypatch.setattr(
        mod, "request",
        lambda *a, **k: (200, {"total": 0, "results": [], "index": {}}))
    args = SimpleNamespace(query="", category=None, limit=20, json=True)
    assert mod.cmd_skills_search(args) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 0

    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (502, {"detail": "index down"}))
    assert mod.cmd_skills_search(
        SimpleNamespace(query="x", category=None, limit=20, json=False)) == 1
    assert "index down" in capsys.readouterr().out

    def no_call(*a, **k):
        raise AssertionError("must not call Hub on bad limit")

    monkeypatch.setattr(mod, "request", no_call)
    for bad in (0, 101):
        assert mod.cmd_skills_search(
            SimpleNamespace(query="x", category=None, limit=bad,
                            json=False)) == 2


def test_skills_get_prints_raw_markdown(monkeypatch, capsys):
    mod = _load()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        return 200, _skill_payload("# Demo\n\nbody without trailing newline")

    monkeypatch.setattr(mod, "request", fake_request)
    assert mod.cmd_skills_get(
        SimpleNamespace(slug="demo-skill", json=False)) == 0
    assert calls == [("GET", "/skills/demo-skill")]
    assert capsys.readouterr().out == "# Demo\n\nbody without trailing newline\n"

    assert mod.cmd_skills_get(
        SimpleNamespace(slug="demo-skill", json=True)) == 0
    assert json.loads(capsys.readouterr().out)["notice"] == "reference only"


def test_skills_get_rejects_bad_slug_and_surfaces_404(monkeypatch, capsys):
    mod = _load()

    def no_call(*a, **k):
        raise AssertionError("must not call Hub on invalid slug")

    monkeypatch.setattr(mod, "request", no_call)
    for slug in ("../etc", "a/b", "..", ".hidden", "a b", ""):
        assert mod.cmd_skills_get(
            SimpleNamespace(slug=slug, json=False)) == 2

    monkeypatch.setattr(
        mod, "request",
        lambda *a, **k: (404, {"detail": "skill not in index: nope"}))
    assert mod.cmd_skills_get(SimpleNamespace(slug="nope", json=False)) == 1
    assert "skill not in index" in capsys.readouterr().out


def test_skills_install_writes_skill_md(monkeypatch, capsys, tmp_path):
    mod = _load()
    payload = _skill_payload()
    monkeypatch.setattr(mod, "request", lambda *a, **k: (200, payload))
    target_dir = tmp_path / "demo-skill"
    args = SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                           force=False)
    assert mod.cmd_skills_install(args) == 0
    written = (target_dir / "SKILL.md").read_text(encoding="utf-8")
    assert written == payload["content"]
    out = capsys.readouterr().out
    assert str(target_dir / "SKILL.md") in out
    assert payload["integrity"]["sha256"] in out


def test_skills_install_default_dir_uses_slug(monkeypatch, tmp_path):
    mod = _load()
    monkeypatch.setattr(mod, "DEFAULT_SKILLS_DIR", str(tmp_path))
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=None, force=False)) == 0
    assert (tmp_path / "demo-skill" / "SKILL.md").exists()


def test_skills_install_refuses_overwrite_without_force(
        monkeypatch, capsys, tmp_path):
    mod = _load()
    target_dir = tmp_path / "demo-skill"
    target_dir.mkdir()
    (target_dir / "SKILL.md").write_text("mine, keep", encoding="utf-8")

    def no_call(*a, **k):
        raise AssertionError("must not fetch when refusing overwrite")

    monkeypatch.setattr(mod, "request", no_call)
    args = SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                           force=False)
    assert mod.cmd_skills_install(args) == 1
    assert "--force" in capsys.readouterr().err
    assert (target_dir / "SKILL.md").read_text(encoding="utf-8") == "mine, keep"

    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload("# New\n")))
    args.force = True
    assert mod.cmd_skills_install(args) == 0
    assert (target_dir / "SKILL.md").read_text(encoding="utf-8") == "# New\n"


def test_skills_install_traversal_slug_never_writes(
        monkeypatch, tmp_path):
    mod = _load()

    def no_call(*a, **k):
        raise AssertionError("must not call Hub on invalid slug")

    monkeypatch.setattr(mod, "request", no_call)
    for slug in ("../../evil", "..", "a/b", "/abs", ".hidden"):
        assert mod.cmd_skills_install(
            SimpleNamespace(slug=slug, dir=str(tmp_path / "x"),
                            force=True)) == 2
    assert list(tmp_path.rglob("SKILL.md")) == []


def test_skills_install_hub_error_and_bad_content_write_nothing(
        monkeypatch, tmp_path):
    mod = _load()
    target_dir = tmp_path / "demo-skill"
    args = SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                           force=False)

    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (502, {"detail": "index down"}))
    assert mod.cmd_skills_install(args) == 1
    assert not (target_dir / "SKILL.md").exists()

    for payload in ({"content": ""}, {"content": "   "}, {}):
        monkeypatch.setattr(mod, "request",
                            lambda *a, p=payload, **k: (200, p))
        assert mod.cmd_skills_install(args) == 1
        assert not (target_dir / "SKILL.md").exists()


def test_skills_install_integrity_mismatch_writes_nothing(
        monkeypatch, tmp_path):
    mod = _load()
    payload = _skill_payload()
    payload["integrity"] = {"method": "sha256", "sha256": "0" * 64,
                            "bytes": 1}
    monkeypatch.setattr(mod, "request", lambda *a, **k: (200, payload))
    target_dir = tmp_path / "demo-skill"
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                        force=False)) == 1
    assert not (target_dir / "SKILL.md").exists()


def test_skills_install_refuses_symlink_target(monkeypatch, tmp_path):
    mod = _load()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    target_dir = tmp_path / "demo-skill"
    target_dir.mkdir()
    (target_dir / "SKILL.md").symlink_to(victim)
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                        force=True)) == 1
    assert victim.read_text(encoding="utf-8") == "keep"


def test_skills_install_refuses_symlinked_target_dir(monkeypatch, tmp_path):
    mod = _load()
    outside = tmp_path / "outside"
    outside.mkdir()
    parent = tmp_path / "skills"
    parent.mkdir()
    (parent / "demo-skill").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(parent),
                        force=True)) == 1
    assert list(outside.iterdir()) == []


def test_skills_install_refuses_symlink_swapped_in_during_fetch(
        monkeypatch, tmp_path):
    """Race: SKILL.md / <slug> become symlinks while the Hub request
    is in flight; the post-fetch re-check (and O_NOFOLLOW) must still
    refuse and leave the victim untouched."""
    mod = _load()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    target_dir = tmp_path / "demo-skill"
    target_dir.mkdir()
    (target_dir / "SKILL.md").write_text("old", encoding="utf-8")

    def swap_file(*a, **k):
        (target_dir / "SKILL.md").unlink()
        (target_dir / "SKILL.md").symlink_to(victim)
        return 200, _skill_payload()

    monkeypatch.setattr(mod, "request", swap_file)
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                        force=True)) == 1
    assert victim.read_text(encoding="utf-8") == "keep"

    outside = tmp_path / "outside"
    outside.mkdir()
    parent = tmp_path / "skills"
    parent.mkdir()

    def swap_dir(*a, **k):
        (parent / "demo-skill").symlink_to(
            outside, target_is_directory=True)
        return 200, _skill_payload()

    monkeypatch.setattr(mod, "request", swap_dir)
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(parent),
                        force=True)) == 1
    assert list(outside.iterdir()) == []


def test_skills_install_dir_swapped_after_last_check_never_writes_out(
        monkeypatch, tmp_path):
    """Narrow TOCTOU: <slug> is swapped for a symlink after the last
    pre-write check, before the file open. O_NOFOLLOW alone only
    guards the file component; the dir_fd pin must keep the write
    out of the external directory (refuse or write the real dir)."""
    if not (os.open in os.supports_dir_fd
            and hasattr(os, "O_NOFOLLOW")):
        pytest.skip("platform fallback path; nothing to pin with")
    mod = _load()
    outside = tmp_path / "outside"
    outside.mkdir()
    parent = tmp_path / "skills"
    parent.mkdir()
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    original = mod._install_target_problem
    calls = {"n": 0}

    def swap_after_last_check(parent_arg, target_dir, target):
        problem = original(parent_arg, target_dir, target)
        calls["n"] += 1
        if calls["n"] == 3 and problem is None:
            os.rmdir(target_dir)
            os.symlink(outside, target_dir, target_is_directory=True)
        return problem

    monkeypatch.setattr(mod, "_install_target_problem",
                        swap_after_last_check)
    rc = mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(parent),
                        force=True))
    assert rc == 1
    assert list(outside.iterdir()) == []


def test_skills_install_parent_swapped_never_writes_out(
        monkeypatch, tmp_path):
    """Parent-component TOCTOU: --dir itself is swapped for a
    symlink to an external directory, once during the Hub fetch
    and once after the last pre-write check. The parent fd pinned
    before the fetch must keep slug creation/open/write out of
    the external directory in both cases."""
    if not (os.open in os.supports_dir_fd
            and os.mkdir in os.supports_dir_fd
            and hasattr(os, "O_NOFOLLOW")):
        pytest.skip("platform fallback path; nothing to pin with")
    mod = _load()

    def swap_parent(parent, outside):
        os.rename(parent, str(parent) + "-real")
        os.symlink(outside, parent, target_is_directory=True)

    # Swap during the fetch.
    outside = tmp_path / "outside-fetch"
    outside.mkdir()
    parent = tmp_path / "skills-fetch"
    parent.mkdir()

    def swap_during_fetch(*a, **k):
        swap_parent(parent, outside)
        return 200, _skill_payload()

    monkeypatch.setattr(mod, "request", swap_during_fetch)
    rc = mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(parent),
                        force=True))
    assert rc == 1
    assert list(outside.iterdir()) == []

    # Swap after the last pre-write check.
    outside2 = tmp_path / "outside-check"
    outside2.mkdir()
    parent2 = tmp_path / "skills-check"
    parent2.mkdir()
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    original = mod._install_target_problem
    calls = {"n": 0}

    def swap_after_last_check(parent_arg, target_dir, target):
        problem = original(parent_arg, target_dir, target)
        calls["n"] += 1
        if calls["n"] == 3 and problem is None:
            swap_parent(parent2, outside2)
        return problem

    monkeypatch.setattr(mod, "_install_target_problem",
                        swap_after_last_check)
    rc = mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(parent2),
                        force=True))
    assert rc == 1
    assert list(outside2.iterdir()) == []


def test_skills_install_missing_integrity_writes_nothing(
        monkeypatch, tmp_path):
    mod = _load()
    for mutate in (
            lambda p: p.pop("integrity"),
            lambda p: p.update(integrity={}),
            lambda p: p.update(integrity={"sha256": None}),
            lambda p: p.update(integrity="sha256")):
        payload = _skill_payload()
        mutate(payload)
        monkeypatch.setattr(mod, "request",
                            lambda *a, p=payload, **k: (200, p))
        assert mod.cmd_skills_install(
            SimpleNamespace(slug="demo-skill", dir=str(tmp_path),
                            force=True)) == 1
        assert not (tmp_path / "demo-skill" / "SKILL.md").exists()


def test_skills_install_dir_pointing_at_file_exits_cleanly(
        monkeypatch, tmp_path):
    mod = _load()
    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("x", encoding="utf-8")
    monkeypatch.setattr(mod, "request",
                        lambda *a, **k: (200, _skill_payload()))
    assert mod.cmd_skills_install(
        SimpleNamespace(slug="demo-skill", dir=str(not_a_dir),
                        force=False)) == 1


def test_skills_commands_use_state_identity_and_never_print_key(
        monkeypatch, capsys, tmp_path):
    """End to end through main(): identity comes from the --state file
    (redeem mechanism), the key rides in the X-API-Key header only and
    never appears in output."""
    mod = _load()
    state = tmp_path / "state.json"
    mod.save_state(str(state), {
        "hub": "http://hub.example", "agent_id": "newbie",
        "agent_key": "secret-key-123", "name": "newbie", "product": "Muse",
    })
    seen = {}

    class FakeResp:
        status = 200

        def read(self):
            return json.dumps(_skill_payload()).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            seen["url"] = req.full_url
            seen["headers"] = dict(req.header_items())
            return FakeResp()

    monkeypatch.delenv("FLEET_HUB_URL", raising=False)
    monkeypatch.delenv("FLEET_AGENT_ID", raising=False)
    monkeypatch.delenv("FLEET_AGENT_KEY", raising=False)
    monkeypatch.delenv("FLEET_AGENT_API_KEY", raising=False)
    monkeypatch.setattr(mod.urllib.request, "build_opener",
                        lambda *a, **k: FakeOpener())
    target_dir = tmp_path / "demo-skill"
    rc = mod.main(["skills-install", "demo-skill", "--dir", str(tmp_path),
                   "--state", str(state)])
    assert rc == 0
    assert seen["url"] == "http://hub.example/skills/demo-skill"
    assert seen["headers"].get("X-api-key") == "secret-key-123"
    captured = capsys.readouterr()
    assert "secret-key-123" not in captured.out + captured.err
    assert (target_dir / "SKILL.md").exists()


# --- shared file library: files list/upload/download/delete -------------


def test_files_list_prints_usage_limits_and_rows(monkeypatch, capsys):
    mod = _load()
    payload = {
        "files": [{"file_id": "f-1", "name": "报告.txt", "size": 2048,
                   "uploaded_by_kind": "agent",
                   "uploaded_by_agent_id": "muse",
                   "created_at": "2026-12-13T00:00:00Z"}],
        "usage": {"file_count": 1, "total_bytes": 2048},
        "limits": {"max_file_bytes": 25 * 1024 * 1024,
                   "max_tenant_bytes": 500 * 1024 * 1024,
                   "max_tenant_files": 1000,
                   "allowed_extensions": ["txt"]},
    }
    monkeypatch.setattr(
        mod, "request",
        lambda method, path, body=None, hub=None, key=None: (200, payload))
    args = SimpleNamespace(json=False)
    assert mod.cmd_files_list(args) == 0
    out = capsys.readouterr().out
    assert "1 file(s)" in out and "25.0 MB" in out
    assert "f-1" in out and "报告.txt" in out and "by muse" in out
    args = SimpleNamespace(json=True)
    assert mod.cmd_files_list(args) == 0
    assert json.loads(capsys.readouterr().out)["usage"]["file_count"] == 1


def test_files_upload_sends_raw_bytes_and_name(monkeypatch, capsys, tmp_path):
    mod = _load()
    local = tmp_path / "notes.md"
    local.write_bytes(b"# hello\n")
    seen = {}

    def fake_bytes(method, path, data=None, content_type="x"):
        seen.update(method=method, path=path, data=data,
                    content_type=content_type)
        body = json.dumps({"file_id": "f-9", "name": "notes.md", "size": 8,
                           "sha256": "ab" * 32}).encode()
        return 201, {}, body

    monkeypatch.setattr(mod, "request_bytes", fake_bytes)
    args = SimpleNamespace(path=str(local), name=None)
    assert mod.cmd_files_upload(args) == 0
    assert seen["method"] == "POST"
    assert seen["path"] == "/files?name=notes.md"
    assert seen["data"] == b"# hello\n"
    assert "f-9" in capsys.readouterr().out
    # Missing local file never reaches the Hub.
    assert mod.cmd_files_upload(
        SimpleNamespace(path=str(tmp_path / "nope.txt"), name=None)) == 2


def test_files_upload_hub_refusal_surfaces_chinese(monkeypatch, capsys, tmp_path):
    mod = _load()
    local = tmp_path / "setup.exe"
    local.write_bytes(b"MZ")
    monkeypatch.setattr(
        mod, "request_bytes",
        lambda *a, **kw: (400, {}, json.dumps(
            {"detail": "不支持的文件类型 .exe"}).encode()))
    args = SimpleNamespace(path=str(local), name=None)
    assert mod.cmd_files_upload(args) == 1
    assert "不支持的文件类型" in capsys.readouterr().out


def test_files_download_verifies_sha_and_refuses_overwrite(
        monkeypatch, capsys, tmp_path):
    mod = _load()
    raw = b"file bytes"
    digest = __import__("hashlib").sha256(raw).hexdigest()
    meta = {"file_id": "f-1", "name": "../../evil.txt", "size": len(raw),
            "sha256": digest}
    monkeypatch.setattr(
        mod, "request",
        lambda method, path, body=None, hub=None, key=None: (200, meta))
    monkeypatch.setattr(
        mod, "request_bytes", lambda *a, **kw: (200, {}, raw))
    monkeypatch.chdir(tmp_path)
    args = SimpleNamespace(file_id="f-1", out=None, force=False)
    assert mod.cmd_files_download(args) == 0
    # Crafted server name is reduced to its base name inside the cwd.
    assert (tmp_path / "evil.txt").read_bytes() == raw
    assert not (tmp_path.parent / "evil.txt").exists() or \
        (tmp_path / "evil.txt").exists()
    # Second run refuses to overwrite without --force.
    assert mod.cmd_files_download(args) == 1
    args.force = True
    assert mod.cmd_files_download(args) == 0


def test_files_download_sha_mismatch_writes_nothing(
        monkeypatch, capsys, tmp_path):
    mod = _load()
    meta = {"file_id": "f-1", "name": "a.txt", "size": 3,
            "sha256": "0" * 64}
    monkeypatch.setattr(
        mod, "request",
        lambda method, path, body=None, hub=None, key=None: (200, meta))
    monkeypatch.setattr(
        mod, "request_bytes", lambda *a, **kw: (200, {}, b"abc"))
    out = tmp_path / "a.txt"
    args = SimpleNamespace(file_id="f-1", out=str(out), force=False)
    assert mod.cmd_files_download(args) == 1
    assert not out.exists()


def test_files_delete_and_404(monkeypatch, capsys):
    mod = _load()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        if path == "/files/f-1":
            return 200, {"deleted": True, "file_id": "f-1"}
        return 404, {"detail": "文件不存在或不属于当前租户"}

    monkeypatch.setattr(mod, "request", fake_request)
    assert mod.cmd_files_delete(SimpleNamespace(file_id="f-1")) == 0
    assert calls == [("DELETE", "/files/f-1")]
    capsys.readouterr()
    assert mod.cmd_files_delete(SimpleNamespace(file_id="f-2")) == 1
    assert "不属于当前租户" in capsys.readouterr().out


# --- PR #219 复核 F2: 传输损坏干净 EOF 不崩, GET 重试 ---

class _FakeResp:
    def __init__(self, body, headers=None, status=200):
        self._body = body
        self.headers = headers or {}
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _opener_seq(mod, monkeypatch, outcomes):
    """outcomes: list of _FakeResp or Exception, consumed per open()."""
    calls = {"n": 0}

    class _Opener:
        def open(self, req, timeout=None):
            calls["n"] += 1
            out = outcomes[min(calls["n"] - 1, len(outcomes) - 1)]
            if isinstance(out, Exception):
                raise out
            return out

    monkeypatch.setattr(mod.urllib.request, "build_opener",
                        lambda *a, **kw: _Opener())
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "k"
    return calls


def test_request_corrupt_gzip_retries_then_succeeds(monkeypatch):
    import gzip as _gzip
    mod = _load()
    good = _gzip.compress(b'{"ok": true}')
    bad = good[:len(good) // 2]  # 截断 gzip: decompress 抛 EOFError
    calls = _opener_seq(mod, monkeypatch, [
        _FakeResp(bad, {"Content-Encoding": "gzip"}),
        _FakeResp(good, {"Content-Encoding": "gzip"}),
    ])
    status, data = mod.request("GET", "/tasks")
    assert (status, data) == (200, {"ok": True})
    assert calls["n"] == 2


def test_request_truncated_json_retries_then_gives_up(monkeypatch):
    mod = _load()
    calls = _opener_seq(mod, monkeypatch, [_FakeResp(b'{"ok": tr')])
    status, data = mod.request("GET", "/tasks")
    assert status == 0 and "detail" in data
    assert calls["n"] == 6  # 有界重试 (1+5), 不崩不无限


def test_request_truncated_json_post_no_retry_no_crash(monkeypatch):
    mod = _load()
    calls = _opener_seq(mod, monkeypatch, [_FakeResp(b'{"ok": tr')])
    status, data = mod.request("POST", "/tasks", {"x": 1})
    assert status == 0 and "detail" in data
    assert calls["n"] == 1


def test_request_http_error_body_truncated_no_crash(monkeypatch):
    import http.client
    import io
    mod = _load()
    exc = mod.urllib.error.HTTPError(
        "https://hub.example/tasks", 502, "Bad Gateway", {},
        io.BytesIO(b'{"detail": "x"}'))

    def boom(*a, **kw):
        raise http.client.IncompleteRead(b'{"detail"', 10)

    exc.read = boom
    calls = _opener_seq(mod, monkeypatch, [exc])
    status, data = mod.request("GET", "/tasks")
    assert status == 502 and "detail" in data
    assert calls["n"] == 1


def test_request_deflate_corrupt_gzip_zlib_error_retries(monkeypatch):
    import gzip as _gzip
    import zlib as _zlib
    mod = _load()
    good = _gzip.compress(b'{"ok": true, "pad": "' + b'x'*500 + b'"}')
    # 在 deflate 区找一个翻转后抛 zlib.error 的字节 (非截断/非 CRC)
    bad = None
    for i in range(10, len(good) - 8):
        cand = bytearray(good)
        cand[i] ^= 0xFF
        try:
            _gzip.decompress(bytes(cand))
        except _zlib.error:
            bad = bytes(cand)
            break
        except Exception:
            continue
    assert bad is not None
    calls = _opener_seq(mod, monkeypatch, [
        _FakeResp(bad, {"Content-Encoding": "gzip"}),
        _FakeResp(good, {"Content-Encoding": "gzip"}),
    ])
    status, data = mod.request("GET", "/tasks")
    assert status == 200 and data["ok"] is True
    assert calls["n"] == 2


def test_request_bytes_download_read_ssl_eof_retries(monkeypatch):
    import ssl
    mod = _load()

    class _BoomResp(_FakeResp):
        def read(self):
            raise ssl.SSLEOFError("EOF occurred in violation of protocol")

    calls = _opener_seq(mod, monkeypatch, [
        _BoomResp(b""), _FakeResp(b"file-bytes")])
    status, headers, body = mod.request_bytes("GET", "/files/f-1/download")
    assert (status, body) == (200, b"file-bytes")
    assert calls["n"] == 2


def _redeem_args(state, watch=False):
    return SimpleNamespace(
        connect_string="octopus-connect:v1:unused", hub="http://hub.test",
        name="xuse", product="Muse", state=str(state), watch=watch)


def _fake_hub(calls, heartbeat_status=200, tasks_status=200):
    def fake_request(method, path, body=None, hub=None, key=None, timeout=30):
        calls.append((method, path, key))
        if path == "/connect/redeem":
            return 200, {"agent_id": "xuse", "tenant_id": "t1",
                         "name": "xuse", "product": "Muse",
                         "agent_key": "oct_secret", "status": "Active"}
        if path == "/agents/xuse/heartbeat":
            return heartbeat_status, ({} if heartbeat_status == 200
                                      else {"detail": "boom"})
        if path.startswith("/tasks?"):
            return tasks_status, ([{"task_id": "t1", "agent_id": "xuse",
                                    "status": "submitted"}]
                                  if tasks_status == 200
                                  else {"detail": "down"})
        if path == "/group-chats":
            return 200, [{"chat_id": "g1"}]
        raise AssertionError(path)
    return fake_request


def test_redeem_auto_heartbeat_and_inbox_self_check(monkeypatch, capsys,
                                                    tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request", _fake_hub(calls))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state)) == 0
    out = capsys.readouterr().out
    assert "connected as xuse" in out
    assert "heartbeat 通了" in out
    assert "收件箱能读" in out and "1 个待处理任务" in out
    assert "oct_secret" not in out
    paths = [(m, p) for m, p, _k in calls]
    assert paths == [("POST", "/connect/redeem"),
                     ("POST", "/agents/xuse/heartbeat"),
                     ("GET", "/tasks?limit=10"), ("GET", "/group-chats")]
    # 自检用新领的钥匙, 不是环境/旧身份。
    assert calls[1][2] == "oct_secret"
    saved = json.loads(state.read_text())
    assert saved["agent_id"] == "xuse" and saved["product"] == "Muse"


def test_redeem_self_check_failure_never_rolls_back(monkeypatch, capsys,
                                                    tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request",
                        _fake_hub(calls, heartbeat_status=503,
                                  tasks_status=500))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    state = tmp_path / "state.json"
    # 自检全挂仍退出 0: redeem 已成功, 重试只会消耗一次性码。
    assert mod.cmd_redeem(_redeem_args(state)) == 0
    out = capsys.readouterr().out
    assert "heartbeat 没通" in out and "不要重新 redeem" in out
    assert "收件箱没读通" in out
    assert json.loads(state.read_text())["agent_key"] == "oct_secret"


def test_redeem_watch_enters_resident_watch_with_new_identity(
        monkeypatch, capsys, tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request", _fake_hub(calls))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    seen = {}

    def fake_watch(args):
        seen["args"] = args
        seen["identity"] = (mod.HUB_URL, mod.AGENT_ID, mod.AGENT_KEY)
        return 0

    monkeypatch.setattr(mod, "cmd_watch", fake_watch)
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state, watch=True)) == 0
    assert seen["args"].loop is True and seen["args"].ack is True
    assert seen["identity"] == ("http://hub.test", "xuse", "oct_secret")


def _redeem_with_payload(monkeypatch, payload, status=200):
    mod = _load()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None, timeout=30):
        calls.append((method, path))
        if path == "/connect/redeem":
            return status, payload
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    return mod, calls


def test_redeem_bad_shape_200_fail_closed_no_state(monkeypatch, capsys,
                                                   tmp_path):
    good = {"agent_id": "xuse", "tenant_id": "t1", "name": "xuse",
            "product": "Muse", "agent_key": "oct_secret"}
    bad_payloads = [
        {k: v for k, v in good.items() if k != "agent_key"},
        ["not", "an", "object"],
        {"agent": dict(good)},
        dict(good, agent_id=123),
        dict(good, tenant_id=None),
        dict(good, agent_key=""),
        dict(good, agent_key="   "),
        dict(good, name={"x": 1}),
        dict(good, product=["Muse"]),
        "junk",
        None,
    ]
    for i, payload in enumerate(bad_payloads):
        mod, calls = _redeem_with_payload(monkeypatch, payload)
        state = tmp_path / f"state{i}.json"
        assert mod.cmd_redeem(_redeem_args(state)) == 1, payload
        assert not state.exists(), payload
        out = capsys.readouterr()
        assert "connected as" not in out.out, payload
        assert calls == [("POST", "/connect/redeem")], payload


def test_redeem_non200_non_dict_no_crash(monkeypatch, tmp_path):
    mod, _calls = _redeem_with_payload(monkeypatch, ["boom"], status=500)
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state)) == 1
    assert not state.exists()


def test_redeem_self_check_degraded_200_not_reported_readable(
        monkeypatch, capsys, tmp_path):
    cases = [
        ({"tasks": []}, [{"chat_id": "g1"}]),
        ({"detail": "degraded"}, [{"chat_id": "g1"}]),
        (["junk"], [{"chat_id": "g1"}]),
        ([], {"chats": []}),
        ([], ["junk"]),
    ]
    for i, (tasks, chats) in enumerate(cases):
        mod = _load()

        def fake_request(method, path, body=None, hub=None, key=None,
                         timeout=30, _tasks=tasks, _chats=chats):
            if path == "/connect/redeem":
                return 200, {"agent_id": "xuse", "tenant_id": "t1",
                             "name": "xuse", "product": "Muse",
                             "agent_key": "oct_secret"}
            if path == "/agents/xuse/heartbeat":
                return 200, {}
            if path.startswith("/tasks?"):
                return 200, _tasks
            if path == "/group-chats":
                return 200, _chats
            raise AssertionError(path)

        monkeypatch.setattr(mod, "request", fake_request)
        monkeypatch.setattr(mod, "parse_connect_string",
                            lambda text: ("http://hub.test", "code1"))
        state = tmp_path / f"state{i}.json"
        # redeem 本身成功不回滚, 但降级 200 不得报「收件箱能读」。
        assert mod.cmd_redeem(_redeem_args(state)) == 0, (tasks, chats)
        out = capsys.readouterr().out
        assert "收件箱没读通" in out, (tasks, chats)
        assert "收件箱能读" not in out, (tasks, chats)
        assert json.loads(state.read_text())["agent_key"] == "oct_secret"


def test_skills_sync_lands_hub_installs_and_skips_unchanged(
        monkeypatch, capsys, tmp_path):
    """Owner one-click install in Octopus -> skills-sync lands it locally
    via the skills-install path; same sha256 second run is a no-op."""
    mod = _load()
    payload = _skill_payload()
    sha = payload["integrity"]["sha256"]
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        if path == "/skills/installed":
            return 200, {"installs": [
                {"agent_id": "me", "slug": "demo-skill", "risk": "low",
                 "stars": 7, "sha256": sha}], "count": 1}
        if path == "/skills/demo-skill":
            return 200, payload
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    args = SimpleNamespace(dir=str(tmp_path), json=False)
    assert mod.cmd_skills_sync(args) == 0
    assert (tmp_path / "demo-skill" / "SKILL.md").read_text(
        encoding="utf-8") == payload["content"]
    out = capsys.readouterr().out
    assert "1 installed/updated" in out
    assert "reputation, not safety" in out
    # Second sync: sha matches local copy, no re-fetch of full text.
    calls.clear()
    assert mod.cmd_skills_sync(args) == 0
    assert calls == [("GET", "/skills/installed")]
    assert "1 unchanged" in capsys.readouterr().out


def _sync_with(monkeypatch, installs, payload):
    mod = _load()

    def fake_request(method, path, body=None, hub=None, key=None):
        if path == "/skills/installed":
            return 200, {"installs": installs, "count": len(installs)}
        if path.startswith("/skills/"):
            return 200, payload
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    return mod


def test_skills_sync_blocks_content_changed_since_approval(
        monkeypatch, capsys, tmp_path):
    """TOCTOU: owner approved snapshot sha A, index now serves B and
    the local file is missing -> sync must not silently install B."""
    approved = _skill_payload("# Approved\n")
    current = _skill_payload("# Swapped in later\n")
    entry = {"agent_id": "me", "slug": "demo-skill", "risk": "low",
             "risk_acknowledged": False,
             "sha256": approved["integrity"]["sha256"]}
    # Missing local file: nothing lands.
    mod = _sync_with(monkeypatch, [entry], current)
    args = SimpleNamespace(dir=str(tmp_path), json=False)
    assert mod.cmd_skills_sync(args) == 1
    assert not (tmp_path / "demo-skill" / "SKILL.md").exists()
    assert "blocked demo-skill" in capsys.readouterr().err
    # Stale local file (approved copy): preserved, not overwritten.
    target = tmp_path / "demo-skill" / "SKILL.md"
    target.parent.mkdir(parents=True)
    target.write_text(approved["content"], encoding="utf-8")
    mod = _sync_with(monkeypatch, [dict(entry, sha256="f" * 64)], current)
    assert mod.cmd_skills_sync(args) == 1
    assert target.read_text(encoding="utf-8") == approved["content"]
    assert "blocked demo-skill" in capsys.readouterr().err


def test_skills_sync_blocks_risk_escalation_without_ack(
        monkeypatch, capsys, tmp_path):
    """Same content, risk low -> high (or malformed) after approval
    and no acknowledge_risk on the snapshot -> blocked, no write."""
    for bad_risk in ("high", ["high"], {"level": "high"}, None, ""):
        payload = _skill_payload()
        payload["skill"]["risk"] = bad_risk
        payload["skill"]["dangerous"] = bad_risk == "high"
        mod = _sync_with(monkeypatch, [
            {"agent_id": "me", "slug": "demo-skill", "risk": "low",
             "risk_acknowledged": False,
             "sha256": payload["integrity"]["sha256"]}], payload)
        args = SimpleNamespace(dir=str(tmp_path), json=False)
        assert mod.cmd_skills_sync(args) == 1, bad_risk
        assert not (tmp_path / "demo-skill" / "SKILL.md").exists(), bad_risk
        assert "blocked demo-skill" in capsys.readouterr().err


def test_skills_sync_allows_dangerous_with_ack_and_same_sha(
        monkeypatch, capsys, tmp_path):
    payload = _skill_payload()
    payload["skill"].update(risk="high", dangerous=True)
    mod = _sync_with(monkeypatch, [
        {"agent_id": "me", "slug": "demo-skill", "risk": "high",
         "risk_acknowledged": True,
         "sha256": payload["integrity"]["sha256"]}], payload)
    args = SimpleNamespace(dir=str(tmp_path), json=False)
    assert mod.cmd_skills_sync(args) == 0
    assert (tmp_path / "demo-skill" / "SKILL.md").read_text(
        encoding="utf-8") == payload["content"]


def test_skills_sync_blocks_snapshot_without_sha_or_unacked_dangerous(
        monkeypatch, capsys, tmp_path):
    payload = _skill_payload()
    for entry in (
            {"agent_id": "me", "slug": "demo-skill", "risk": "low",
             "sha256": ""},
            {"agent_id": "me", "slug": "demo-skill", "risk": "high",
             "risk_acknowledged": False,
             "sha256": payload["integrity"]["sha256"]}):
        mod = _sync_with(monkeypatch, [entry], payload)
        args = SimpleNamespace(dir=str(tmp_path), json=False)
        assert mod.cmd_skills_sync(args) == 1, entry
        assert not (tmp_path / "demo-skill" / "SKILL.md").exists(), entry
        capsys.readouterr()


def test_skills_install_snapshot_pin_refuses_raced_content(
        monkeypatch, capsys, tmp_path):
    """Change between the sync check and the install fetch: the pin
    is re-verified against the fetched bytes right before writing."""
    mod = _load()
    payload = _skill_payload("# Newer than approved\n")
    monkeypatch.setattr(mod, "request", lambda *a, **k: (200, payload))
    args = SimpleNamespace(
        slug="demo-skill", dir=str(tmp_path), force=True,
        snapshot_sha256="0" * 64, risk_acknowledged=False)
    assert mod.cmd_skills_install(args) == 1
    assert not (tmp_path / "demo-skill" / "SKILL.md").exists()
    assert "snapshot sha256 mismatch" in capsys.readouterr().err


def test_skills_sync_malformed_installs_shapes(monkeypatch, capsys, tmp_path):
    """installs 形状畸形不崩: 非 list 整体 fail-closed, list 内
    string/null/int 条目逐条跳过计数, 不落任何文件。"""
    payload = _skill_payload()
    for installs in ("nope", {"slug": "demo-skill"}, 42, None, True):
        mod = _load()
        monkeypatch.setattr(
            mod, "request",
            lambda *a, _i=installs, **k: (200, {"installs": _i}))
        args = SimpleNamespace(dir=str(tmp_path), json=False)
        assert mod.cmd_skills_sync(args) == 1, installs
        assert "malformed installs" in capsys.readouterr().err
    mod = _sync_with(monkeypatch, ["x", None, 7], payload)
    args = SimpleNamespace(dir=str(tmp_path), json=False)
    assert mod.cmd_skills_sync(args) == 1
    assert not (tmp_path / "demo-skill" / "SKILL.md").exists()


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
