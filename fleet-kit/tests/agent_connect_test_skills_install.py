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


