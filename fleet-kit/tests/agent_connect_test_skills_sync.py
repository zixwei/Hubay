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


