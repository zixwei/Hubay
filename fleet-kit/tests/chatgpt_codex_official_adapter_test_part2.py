def test_oauth_refresh_rotation_reuse_revocation_expiry_and_hashes(hub):
    client_id, tokens = _tokens(hub)
    access = tokens["access_token"]
    refresh = tokens["refresh_token"]

    with storage.connect() as conn:
        rows = conn.execute(
            "SELECT token_hash, token_type FROM oauth_tokens"
        ).fetchall()
        code_rows = conn.execute(
            "SELECT code_hash FROM oauth_authorization_codes"
        ).fetchall()
    stored = {row["token_hash"] for row in rows}
    assert access not in stored
    assert refresh not in stored
    assert hashlib.sha256(access.encode()).hexdigest() in stored
    assert hashlib.sha256(refresh.encode()).hexdigest() in stored
    assert all(len(row["code_hash"]) == 64 for row in code_rows)

    rotated = hub.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh,
            "resource": RESOURCE,
        },
    )
    assert rotated.status_code == 200, rotated.text
    new_tokens = rotated.json()
    assert new_tokens["access_token"] != access
    assert new_tokens["refresh_token"] != refresh

    reuse = hub.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh,
            "resource": RESOURCE,
        },
    )
    assert reuse.status_code == 400
    assert reuse.json()["error"] == "invalid_grant"
    # Reuse revokes the family, including the legitimately rotated token.
    assert _mcp(hub, "ping", token=new_tokens["access_token"]).status_code == 401

    client_id, tokens = _tokens(hub)
    revoked = hub.post(
        "/oauth/revoke",
        data={"token": tokens["access_token"], "client_id": client_id},
    )
    assert revoked.status_code == 200
    assert _mcp(hub, "ping", token=tokens["access_token"]).status_code == 401

    _, tokens = _tokens(hub)
    token_hash = hashlib.sha256(tokens["access_token"].encode()).hexdigest()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE oauth_tokens SET expires_at = '2000-01-01T00:00:00+00:00' "
            "WHERE token_hash = ?",
            (token_hash,),
        )
        conn.commit()
    assert _mcp(hub, "ping", token=tokens["access_token"]).status_code == 401


def test_oauth_agent_key_binding_and_tenant_isolation(hub):
    _, tokens = _tokens(
        hub, agent_id="", credential="chatgpt-key"
    )
    profile = _call(hub, "get_profile", {}, tokens["access_token"])
    assert profile.json()["result"]["structuredContent"]["agent_id"] == "chatgpt"

    mismatch = _authorize(
        hub, _register(hub), agent_id="codex", credential="chatgpt-key"
    )
    assert mismatch.status_code == 200
    assert "does not match" in mismatch.text

    task = hub.post(
        "/tasks", headers={"X-API-Key": "tkey-b"},
        json={"agent_id": "worker-a", "title": "cross tenant probe"},
    )
    # The worker belongs to tenant-a, so tenant-b cannot dispatch to it.
    assert task.status_code in {400, 403, 404}


class FakeCodexBackend:
    def __init__(self):
        self.calls = []

    def run_turn(self, *, prompt, thread_id, config, on_event):
        self.calls.append(
            {"prompt": prompt, "thread_id": thread_id, "config": config}
        )
        on_event({
            "method": "approval/requested",
            "params": {"approval": "requested", "api_key": "must-redact"},
        })
        on_event({
            "method": "item/completed",
            "params": {"item": {"type": "agentMessage", "text": "done"}},
        })
        return {
            "thread_id": thread_id or "thread-codex-1",
            "final_response": "Codex finished with evidence.",
            "status": "completed",
        }


def _codex_task(hub, title="Implement the change"):
    r = hub.post(
        "/tasks", headers=ADMIN,
        json={
            "agent_id": "codex",
            "title": title,
            "body": "Make the smallest correct change and test it.",
            "acceptance_criteria": "Tests pass",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def _insert_run(task_id, run_id):
    now = "2026-12-16T00:00:00+00:00"
    adapter_store.insert_codex_run(
        {
            "run_id": run_id,
            "tenant_id": "tenant-a",
            "agent_id": "codex",
            "task_id": task_id,
            "thread_id": None,
            "reason": "task_assigned",
            "status": "queued",
            "approval_state": "none",
            "created_at": now,
            "updated_at": now,
        }
    )
    return {
        "run_id": run_id,
        "tenant_id": "tenant-a",
        "agent_id": "codex",
        "task_id": task_id,
        "reason": "task_assigned",
        "prompt": "Make the smallest correct change and test it.",
        "sender_agent_id": None,
        "context": "",
    }


def test_codex_runner_start_resume_stream_approval_and_writeback(
    hub, tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("AI_FLEET_CODEX_RUNNER_ENABLED", "1")
    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "codex")
    monkeypatch.setenv("AI_FLEET_CODEX_WORKSPACE", str(workspace))
    monkeypatch.setenv("AI_FLEET_CODEX_SANDBOX", "read_only")
    monkeypatch.setenv("AI_FLEET_CODEX_APPROVAL_MODE", "deny_all")

    task = _codex_task(hub)
    backend = FakeCodexBackend()
    first = codex_runner.execute_run(
        _insert_run(task["task_id"], "run-1"), backend=backend
    )
    assert first["status"] == "completed"
    assert first["thread_id"] == "thread-codex-1"
    assert first["approval_state"] == "requested"
    assert backend.calls[0]["thread_id"] is None
    assert backend.calls[0]["config"].sandbox == "read_only"

    mapping = adapter_store.get_codex_thread(
        "tenant-a", "codex", task["task_id"]
    )
    assert mapping["thread_id"] == "thread-codex-1"
    events = adapter_store.list_codex_events("tenant-a", "run-1")
    assert [event["event_type"] for event in events] == [
        "approval/requested", "item/completed"
    ]
    assert events[0]["payload"]["api_key"] == "[redacted]"
    assert storage.get_task(task["task_id"])["status"] == "completed"

    messages = hub.get(
        f"/tasks/{task['task_id']}/messages", headers=ADMIN
    )
    assert messages.status_code == 200, messages.text
    assert "Codex finished with evidence." in messages.text

    second_task = _codex_task(hub, "Continue in a new Octopus task")
    # Same task mapping is the resume contract; use the first task's mapping
    # by executing another run against it after reopening status in storage.
    with storage.connect() as conn:
        conn.execute(
            "UPDATE tasks SET status = 'submitted' WHERE task_id = ?",
            (task["task_id"],),
        )
        conn.commit()
    second = codex_runner.execute_run(
        _insert_run(task["task_id"], "run-2"), backend=backend
    )
    assert second["status"] == "completed"
    assert backend.calls[1]["thread_id"] == "thread-codex-1"
    assert second_task["agent_id"] == "codex"


def test_codex_runner_missing_sdk_and_unsafe_config_fail_closed(
    hub, tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("AI_FLEET_CODEX_RUNNER_ENABLED", "1")
    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "codex")
    monkeypatch.setenv("AI_FLEET_CODEX_WORKSPACE", str(workspace))
    monkeypatch.setenv("AI_FLEET_CODEX_SANDBOX", "full_access")
    with pytest.raises(codex_runner.CodexRunnerError, match="full_access"):
        codex_runner.load_config()

    monkeypatch.setenv("AI_FLEET_CODEX_SANDBOX", "read_only")
    monkeypatch.setitem(sys.modules, "openai_codex", None)
    with pytest.raises(codex_runner.CodexSdkUnavailable, match="not installed"):
        codex_runner.OfficialCodexBackend().run_turn(
            prompt="probe",
            thread_id=None,
            config=codex_runner.load_config(),
            on_event=lambda event: None,
        )

    class MissingSdkBackend:
        def run_turn(self, **kwargs):
            raise codex_runner.CodexSdkUnavailable(
                "official Python Codex SDK is not installed"
            )

    task = _codex_task(hub, "Missing SDK must fail visibly")
    failed = codex_runner.execute_run(
        _insert_run(task["task_id"], "run-missing"), backend=MissingSdkBackend()
    )
    assert failed["status"] == "failed"
    assert "not installed" in failed["error"]
    assert storage.get_task(task["task_id"])["status"] == "failed"
    messages = hub.get(f"/tasks/{task['task_id']}/messages", headers=ADMIN)
    assert "no Codex result was produced" in messages.text


def test_codex_runner_event_enqueue_is_explicit_and_deduplicated(
    hub, tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("AI_FLEET_CODEX_RUNNER_ENABLED", "1")
    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "codex")
    monkeypatch.setenv("AI_FLEET_CODEX_WORKSPACE", str(workspace))

    task = _codex_task(hub, "Event-triggered Codex run")
    captured = {}

    from app import job_runner
    from app.storage import job_queue

    monkeypatch.setattr(job_runner, "enabled", lambda: True)
    monkeypatch.setattr(job_runner, "start", lambda: True)

    def fake_enqueue(kind, payload, dedup_key=None):
        captured.update(kind=kind, payload=payload, dedup_key=dedup_key)
        return "job-1"

    monkeypatch.setattr(job_queue, "enqueue", fake_enqueue)
    assert codex_runner.maybe_enqueue(
        "tenant-a", "codex", reason="task_assigned", prompt="Do it",
        task_id=task["task_id"], sender_agent_id="console",
    ) is True
    assert captured["kind"] == "codex_runner"
    assert captured["payload"]["agent_id"] == "codex"
    assert captured["dedup_key"].startswith("codex-run:")
    runs = adapter_store.list_codex_runs(
        "tenant-a", agent_id="codex", task_id=task["task_id"]
    )
    assert runs[0]["status"] == "queued"

    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "someone-else")
    assert codex_runner.maybe_enqueue(
        "tenant-a", "codex", reason="task_assigned", prompt="Do it again",
        task_id=task["task_id"], sender_agent_id="console",
    ) is False


def test_openai_plugin_package_and_codex_template_have_no_secrets():
    plugin = json.loads((REPO / "plugins/octopus/plugin.json").read_text())
    mcp = json.loads((REPO / "plugins/octopus/mcp.json").read_text())
    compat = json.loads(
        (REPO / "plugins/octopus/.codex-plugin/plugin.json").read_text()
    )
    compat_mcp = json.loads((REPO / "plugins/octopus/.mcp.json").read_text())
    marketplace = json.loads(
        (REPO / ".agents/plugins/marketplace.json").read_text()
    )

    assert plugin["name"] == "octopus"
    assert plugin["extensions"]["com.openai"]["onboardingSkill"] == (
        "./skills/octopus-setup/SKILL.md"
    )
    server = mcp["mcpServers"]["octopus"]
    assert server["type"] == "streamable-http"
    auth = server["extensions"]["com.openai"]["auth"]
    assert auth["type"] == "oauth"
    assert auth["client"] == {"mode": "dcr"}
    assert auth["baseScopes"] == ["octopus:read"]
    assert auth["defaultScopes"] == ["octopus:read"]
    assert compat["skills"] == "./skills/"
    assert compat["mcpServers"] == "./.mcp.json"
    assert compat_mcp["mcpServers"]["octopus"]["url"] == server["url"]
    assert marketplace["plugins"][0]["source"]["path"] == "./plugins/octopus"

    for skill in ("octopus-fleet", "octopus-setup"):
        text = (REPO / f"plugins/octopus/skills/{skill}/SKILL.md").read_text()
        assert text.startswith("---\n")
        assert f"name: {skill}" in text
        assert "poll" in text.lower()

    package_text = "\n".join(
        path.read_text(errors="ignore")
        for path in (REPO / "plugins/octopus").rglob("*")
        if path.is_file()
    )
    for marker in ("tkey-a", "chatgpt-key", "codex-key", "oct_at_", "oct_rt_"):
        assert marker not in package_text

    template = (REPO / "fleet-kit/templates/codex-config.toml").read_text()
    assert "[mcp_servers.octopus]" in template
    assert 'auth = "oauth"' in template
    assert 'bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"' in template
    assert "codex-key" not in template

    docs = (REPO / "docs/chatgpt-codex-connect.md").read_text()
    assert "不是普通轮询" in docs
    assert "人工兜底" in docs
    assert "UNKNOWN" in docs


