def test_mcp_get_events_and_approvals_are_agent_scoped(hub):
    # F1: a worker-only task body must not leak to a chatgpt-bound token.
    created = hub.post(
        "/tasks", headers=ADMIN,
        json={
            "agent_id": "worker-a",
            "title": "Worker private task",
            "body": "worker-only-secret-body",
        },
    )
    assert created.status_code == 200, created.text
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO approvals (approval_id, tenant_id, operation, target,"
            " requested_by, reason, status, created_at, reviewer_agent_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("appr-worker", "tenant-a", "op", "target", "worker-a", "r",
             "pending", "2026-12-16T00:00:00+00:00", None),
        )
        conn.commit()

    _, tokens = _tokens(hub, scope="octopus:read")
    events = _call(
        hub, "get_events", {"after_seq": 0, "limit": 200},
        tokens["access_token"],
    )
    assert events.status_code == 200, events.text
    assert "worker-only-secret-body" not in events.text
    approvals = _call(
        hub, "list_approvals", {"status": "pending"}, tokens["access_token"]
    )
    assert approvals.status_code == 200, approvals.text
    assert "appr-worker" not in approvals.text

    # Tenant credential keeps whole-tenant visibility.
    tenant_events = hub.post(
        "/mcp", headers=ADMIN,
        json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {
                "name": "get_events",
                "arguments": {"after_seq": 0, "limit": 200},
            },
        },
    )
    assert tenant_events.status_code == 200, tenant_events.text
    assert "worker-only-secret-body" in tenant_events.text


def test_oauth_grant_types_and_default_registration_scope(hub):
    # F3/P4: omitted registration scope defaults to read only.
    r = hub.post(
        "/oauth/register",
        json={
            "client_name": "ChatGPT",
            "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["scope"] == "octopus:read"
    client_id = r.json()["client_id"]

    # Consent discloses the unverified self-registered client.
    page = hub.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "scope": "octopus:read",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "resource": RESOURCE,
        },
    )
    assert page.status_code == 200, page.text
    assert "unverified" in page.text

    # F3/P3: no refresh grant registered -> no refresh token issued,
    # and the refresh grant is refused.
    code = _code(hub, client_id, scope="octopus:read")
    token = _token(hub, client_id, code)
    assert token.status_code == 200, token.text
    assert "refresh_token" not in token.json()
    refresh = hub.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": "oct_rt_forged",
            "resource": RESOURCE,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "unauthorized_client"


def test_codex_sdk_stream_consumed_once_and_resume_fallback(tmp_path, monkeypatch):
    # F2: SDK-faithful fake: run() after stream() raises, like
    # openai-codex 0.178.0 TurnHandle. Result must come from the stream.
    import types

    calls = {"resume": 0, "start": 0, "run": 0}

    class TransportClosedError(RuntimeError):
        pass

    class Handle:
        def stream(self):
            yield {
                "method": "item/completed",
                "params": {
                    "item": {
                        "type": "agentMessage",
                        "phase": "final_answer",
                        "text": "Streamed final answer.",
                    }
                },
            }
            yield {
                "method": "turn/completed",
                "params": {"turn": {"status": "completed", "error": None}},
            }

        def run(self):
            calls["run"] += 1
            raise TransportClosedError("Turn subscription closed")

    class Thread:
        id = "thread-new"

        def turn(self, message, **kwargs):
            assert message.tool_name == "octopus"
            return Handle()

    class Codex:
        def __init__(self, config=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def thread_resume(self, thread_id, **kwargs):
            calls["resume"] += 1
            raise RuntimeError("thread gone")

        def thread_start(self, **kwargs):
            calls["start"] += 1
            return Thread()

    fake = types.ModuleType("openai_codex")
    fake.Codex = Codex
    fake.CodexConfig = lambda cwd=None: object()
    fake.ExternalMessage = lambda tool_name, namespace, content: types.SimpleNamespace(
        tool_name=tool_name, namespace=namespace, content=content
    )
    fake.Sandbox = types.SimpleNamespace(read_only="read_only")
    fake.ApprovalMode = types.SimpleNamespace(deny_all="deny_all")
    monkeypatch.setitem(sys.modules, "openai_codex", fake)

    seen = []
    result = codex_runner.OfficialCodexBackend().run_turn(
        prompt="Do it",
        thread_id="thread-stale",
        config=codex_runner.CodexRunnerConfig(workspace_path=str(tmp_path)),
        on_event=seen.append,
    )
    assert result["final_response"] == "Streamed final answer."
    assert result["thread_id"] == "thread-new"
    assert calls == {"resume": 1, "start": 1, "run": 0}
    assert len(seen) == 2


def test_codex_fail_closed_and_terminal_run_not_reexecuted(hub, tmp_path, monkeypatch):
    # F4: configured Codex agent + enqueue failure must not fall through
    # to the API-model adapter path.
    from app import api_adapter

    monkeypatch.setattr(
        codex_runner, "is_configured_agent", lambda tenant, agent: True
    )

    def boom(*args, **kwargs):
        raise RuntimeError("enqueue exploded")

    monkeypatch.setattr(codex_runner, "maybe_enqueue", boom)
    monkeypatch.setattr(api_adapter, "_auto_wake_enabled", lambda: True)

    def forbidden(*args, **kwargs):
        raise AssertionError("API adapter path must not be reached")

    monkeypatch.setattr(api_adapter.storage, "get_agent_adapter", forbidden)
    assert api_adapter.maybe_auto_invoke(
        "tenant-a", "codex", reason="task_assigned", prompt="Do it",
        task_id="task-x", sender_agent_id="console",
    ) is True

    # F5: retrying a terminal run returns it without calling the backend.
    monkeypatch.setenv("AI_FLEET_CODEX_RUNNER_ENABLED", "1")
    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "codex")
    monkeypatch.setenv("AI_FLEET_CODEX_WORKSPACE", str(tmp_path))
    task = _codex_task(hub)
    payload = _insert_run(task["task_id"], "run-terminal")
    adapter_store.update_codex_run(
        "tenant-a", "run-terminal",
        {"status": "failed", "error": "earlier failure",
         "updated_at": "2026-12-16T00:00:00+00:00"},
    )
    backend = FakeCodexBackend()
    again = codex_runner.execute_run(payload, backend=backend)
    assert again["status"] == "failed"
    assert backend.calls == []


def test_agent_key_get_events_scoped_and_scope_challenge(hub):
    # F1 also binds plain agent keys, not only OAuth tokens.
    created = hub.post(
        "/tasks", headers=ADMIN,
        json={"agent_id": "worker-a", "title": "Worker only",
              "body": "agent-key-probe-body"},
    )
    assert created.status_code == 200, created.text
    r = hub.post(
        "/mcp", headers={"X-API-Key": "chatgpt-key"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "get_events",
                         "arguments": {"after_seq": 0, "limit": 200}}},
    )
    assert r.status_code == 200, r.text
    assert "agent-key-probe-body" not in r.text

    # N3: insufficient scope challenge carries exactly one error param.
    _, tokens = _tokens(hub, scope="octopus:read")
    denied = _call(hub, "send_task", {}, tokens["access_token"])
    assert denied.status_code == 403, denied.text
    challenge = denied.headers["www-authenticate"]
    assert challenge.count("error=") == 1, challenge
    assert 'error="insufficient_scope"' in challenge


def test_oauth_grant_order_and_authorize_scope_ceiling(hub):
    # F3: DCR grant order is not significant; refresh still enforced by set.
    r = hub.post(
        "/oauth/register",
        json={"client_name": "Codex", "redirect_uris": [REDIRECT],
              "grant_types": ["refresh_token", "authorization_code"],
              "response_types": ["code"],
              "token_endpoint_auth_method": "none"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["grant_types"] == ["authorization_code", "refresh_token"]
    assert r.json()["scope"] == "octopus:read"
    client_id = r.json()["client_id"]
    # Default-registered read scope cannot authorize write.
    page = hub.get(
        "/oauth/authorize",
        params={"response_type": "code", "client_id": client_id,
                "redirect_uri": REDIRECT, "scope": "octopus:write",
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256", "resource": RESOURCE},
        follow_redirects=False,
    )
    assert page.status_code == 302, page.text
    assert "error=invalid_scope" in page.headers["location"]


def test_chatgpt_member_activation_via_owner_connect_code(hub):
    # N4: owner-prefilled connect code + owner redeem activates the
    # ChatGPT-product member; OAuth then binds to it. No SQL shortcut.
    code_r = hub.post(
        "/connect-codes", headers=ADMIN,
        json={"agent_id": "chatgpt-live", "name": "ChatGPT",
              "vendor": "ChatGPT"},
    )
    assert code_r.status_code == 200, code_r.text
    redeem = hub.post(
        "/connect/redeem",
        json={"code": code_r.json()["code"], "display_name": "ChatGPT",
              "product": "ChatGPT"},
    )
    assert redeem.status_code == 200, redeem.text
    assert redeem.json()["status"] == "Active"
    assert redeem.json()["product"] == "ChatGPT"
    _, tokens = _tokens(hub, scope="octopus:read", agent_id="chatgpt-live")
    profile = _call(hub, "get_profile", {}, tokens["access_token"])
    assert profile.status_code == 200, profile.text
    assert "chatgpt-live" in profile.text


def test_codex_running_and_error_retry_never_reexecute(hub, tmp_path, monkeypatch):
    # F5: running claim and non-CodexRunnerError failure both stop retries.
    monkeypatch.setenv("AI_FLEET_CODEX_RUNNER_ENABLED", "1")
    monkeypatch.setenv("AI_FLEET_CODEX_AGENT_IDS", "codex")
    monkeypatch.setenv("AI_FLEET_CODEX_WORKSPACE", str(tmp_path))
    task = _codex_task(hub)

    payload = _insert_run(task["task_id"], "run-running")
    adapter_store.update_codex_run(
        "tenant-a", "run-running",
        {"status": "running", "updated_at": "2026-12-16T00:00:00+00:00"},
    )
    backend = FakeCodexBackend()
    assert codex_runner.execute_run(payload, backend=backend)["status"] == "running"
    assert backend.calls == []

    class ExplodingBackend:
        def __init__(self):
            self.calls = 0

        def run_turn(self, **kwargs):
            self.calls += 1
            raise ValueError("backend exploded")

    payload2 = _insert_run(task["task_id"], "run-explodes")
    exploding = ExplodingBackend()
    first = codex_runner.execute_run(payload2, backend=exploding)
    assert first["status"] == "failed"
    second = codex_runner.execute_run(payload2, backend=exploding)
    assert second["status"] == "failed"
    assert exploding.calls == 1


def test_codex_stream_status_object_and_content_text(tmp_path, monkeypatch):
    # F2: tagged-object turn status and content-list text are collected
    # from the single stream; a failed turn raises.
    import types

    def make_fake(events):
        class Handle:
            def stream(self):
                yield from events

            def run(self):
                raise RuntimeError("Turn subscription closed")

        class Thread:
            id = "thread-x"

            def turn(self, message, **kwargs):
                return Handle()

        class Codex:
            def __init__(self, config=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def thread_start(self, **kwargs):
                return Thread()

        fake = types.ModuleType("openai_codex")
        fake.Codex = Codex
        fake.CodexConfig = lambda cwd=None: object()
        fake.ExternalMessage = lambda **kw: types.SimpleNamespace(**kw)
        fake.Sandbox = types.SimpleNamespace(read_only="read_only")
        fake.ApprovalMode = types.SimpleNamespace(deny_all="deny_all")
        return fake

    cfg = codex_runner.CodexRunnerConfig(workspace_path=str(tmp_path))
    monkeypatch.setitem(sys.modules, "openai_codex", make_fake([
        {"method": "item/completed", "params": {"item": {
            "type": "agentMessage", "phase": "final_answer",
            "content": [{"type": "output_text", "text": "Content answer."}],
        }}},
        {"method": "turn/completed",
         "params": {"turn": {"status": {"type": "completed"}, "error": None}}},
    ]))
    result = codex_runner.OfficialCodexBackend().run_turn(
        prompt="x", thread_id=None, config=cfg, on_event=lambda e: None)
    assert result["final_response"] == "Content answer."
    assert result["status"] == "completed"

    monkeypatch.setitem(sys.modules, "openai_codex", make_fake([
        {"method": "turn/completed",
         "params": {"turn": {"status": {"type": "failed"}, "error": None}}},
    ]))
    with pytest.raises(codex_runner.CodexRunnerError):
        codex_runner.OfficialCodexBackend().run_turn(
            prompt="x", thread_id=None, config=cfg, on_event=lambda e: None)
