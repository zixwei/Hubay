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

