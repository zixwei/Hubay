
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import codex_runner, config, storage
from app.identity.keyhash import hash_key_map
from app.storage import openai_adapter as adapter_store

REPO = Path(__file__).resolve().parents[2]
HUB = "https://hub.example"
RESOURCE = f"{HUB}/mcp"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
TENANT_KEYS = {"tkey-a": "tenant-a", "tkey-b": "tenant-b"}
AGENT_KEYS = {
    "chatgpt-key": {"agent_id": "chatgpt", "tenant_id": "tenant-a"},
    "codex-key": {"agent_id": "codex", "tenant_id": "tenant-a"},
    "worker-key": {"agent_id": "worker-a", "tenant_id": "tenant-a"},
}
ADMIN = {"X-API-Key": "tkey-a"}
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode("ascii")).digest()
).decode("ascii").rstrip("=")


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    db_path = tmp_path / "openai_adapter.db"
    monkeypatch.setenv("AI_FLEET_HUB_PUBLIC_URL", HUB)
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS", json.dumps(hash_key_map(TENANT_KEYS))
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(AGENT_KEYS))
    )
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    monkeypatch.delenv("AI_FLEET_CODEX_RUNNER_ENABLED", raising=False)
    monkeypatch.delenv("AI_FLEET_CODEX_AGENT_IDS", raising=False)
    storage.init_db()

    from app.main import app

    with TestClient(app) as client:
        for aid, name, product in (
            ("console", "Owner", ""),
            ("chatgpt", "ChatGPT", "ChatGPT"),
            ("codex", "Codex", "Codex"),
            ("worker-a", "Worker", "Muse"),
        ):
            if aid == "console":
                # Reserved system sender: seeded directly, never minted
                # via POST /agents (F1r).
                from app.messaging import now_iso

                storage.insert_agent(aid, "tenant-a", name, f"http://{aid}",
                                     [], "Pending", now_iso())
            else:
                r = client.post(
                    "/agents", headers=ADMIN,
                    json={"agent_id": aid, "name": name,
                          "endpoint": f"http://{aid}"},
                )
                assert r.status_code == 200, r.text
            admit_agent(client, "tkey-a", aid, account_ref=f"openai-{aid}")
            with storage.connect() as conn:
                conn.execute(
                    "UPDATE agents SET product = ? WHERE tenant_id = ? AND agent_id = ?",
                    (product, "tenant-a", aid),
                )
                conn.commit()
        yield client


def _register(client, scope="octopus:read octopus:write octopus:dispatch"):
    r = client.post(
        "/oauth/register",
        json={
            "client_name": "ChatGPT",
            "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": scope,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def _authorize(client, client_id, scope="octopus:read", agent_id="chatgpt",
               credential="tkey-a", resource=RESOURCE, redirect_uri=REDIRECT):
    return client.post(
        "/oauth/authorize",
        data={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": "state-123",
            "scope": scope,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "resource": resource,
            "agent_id": agent_id,
            "credential": credential,
            "decision": "approve",
        },
        follow_redirects=False,
    )


def _code(client, client_id, **kwargs):
    r = _authorize(client, client_id, **kwargs)
    assert r.status_code == 302, r.text
    params = parse_qs(urlparse(r.headers["location"]).query)
    assert params["iss"] == [HUB]
    assert params["state"] == ["state-123"]
    return params["code"][0]


def _token(client, client_id, code, verifier=VERIFIER, redirect_uri=REDIRECT,
           resource=RESOURCE):
    return client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
            "resource": resource,
        },
    )


def _tokens(client, scope="octopus:read", agent_id="chatgpt",
            credential="tkey-a"):
    client_id = _register(client)
    code = _code(client, client_id, scope=scope, agent_id=agent_id,
                 credential=credential)
    r = _token(client, client_id, code)
    assert r.status_code == 200, r.text
    return client_id, r.json()


def test_emergency_stop_blocks_credential_minting_side_effects(hub, monkeypatch):
    client_id = _register(hub)  # registration works before the stop
    redeem_code = hub.post("/connect-codes", headers=ADMIN, json={
        "agent_id": "stop-new", "name": "stop-new"})
    assert redeem_code.status_code == 200, redeem_code.text
    normal_code = hub.post("/connect-codes", headers=ADMIN, json={
        "agent_id": "normal-new", "name": "normal-new"})
    assert normal_code.status_code == 200, normal_code.text
    assert hub.post("/connect/redeem", json={
        "code": normal_code.json()["code"]}).status_code == 200
    auth_code = _code(hub, client_id)  # authorization works before the stop

    with storage.connect() as conn:
        before_clients = conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_clients").fetchone()["n"]
        before_codes = conn.execute(
            "SELECT COUNT(*) AS n FROM connect_codes").fetchone()["n"]
        before_tokens = conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_tokens").fetchone()["n"]
        before_auth_codes = conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_authorization_codes"
        ).fetchone()["n"]
        before_used_auth_codes = conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_authorization_codes"
            " WHERE used_at IS NOT NULL").fetchone()["n"]
        before_agents = [tuple(row) for row in conn.execute(
            "SELECT agent_id, status, product FROM agents"
            " WHERE tenant_id='tenant-a' ORDER BY agent_id").fetchall()]
        before_issued_keys = conn.execute(
            "SELECT COUNT(*) AS n FROM issued_agent_keys"
        ).fetchone()["n"]
        before_active_issued_keys = conn.execute(
            "SELECT COUNT(*) AS n FROM issued_agent_keys"
            " WHERE revoked_at IS NULL").fetchone()["n"]

    monkeypatch.setenv("OCTOPUS_MCP_EMERGENCY_STOP", "1")
    redeem = hub.post("/connect/redeem", json={"code": redeem_code.json()["code"]})
    assert redeem.status_code == 403, redeem.text
    assert "agent_key" not in redeem.json()
    assert hub.post("/connect-codes", headers=ADMIN,
                    json={"agent_id": "stop-new-2"}).status_code == 403
    assert hub.post("/oauth/register", json={
        "client_name": "blocked", "redirect_uris": [REDIRECT],
        "grant_types": ["authorization_code"],
        "response_types": ["code"], "token_endpoint_auth_method": "none",
        "scope": "octopus:read",
    }).status_code == 403
    assert _authorize(hub, client_id).status_code == 403
    assert _token(hub, client_id, auth_code).status_code == 403

    # The emergency stop blocks state-changing credential routes regardless
    # of caller; reads remain available and agent REST writes stay denied.
    agents = hub.get("/agents", headers=ADMIN)
    assert agents.status_code == 200, agents.text
    assert all(a["agent_id"] != "stop-new" for a in agents.json())
    assert hub.get("/tasks", headers={"X-API-Key": "worker-key"}).status_code == 200
    assert hub.post("/tasks", headers={"X-API-Key": "worker-key"},
                    json={"agent_id": "worker-a", "title": "during stop"}
                    ).status_code == 403

    with storage.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_clients").fetchone()["n"] == before_clients
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM connect_codes").fetchone()["n"] == before_codes
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_tokens").fetchone()["n"] == before_tokens
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_authorization_codes"
        ).fetchone()["n"] == before_auth_codes
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM oauth_authorization_codes"
            " WHERE used_at IS NOT NULL").fetchone()["n"] == before_used_auth_codes
        after_agents = [tuple(row) for row in conn.execute(
            "SELECT agent_id, status, product FROM agents"
            " WHERE tenant_id='tenant-a' ORDER BY agent_id").fetchall()]
        assert after_agents == before_agents
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM issued_agent_keys"
        ).fetchone()["n"] == before_issued_keys
        assert conn.execute(
            "SELECT COUNT(*) AS n FROM issued_agent_keys"
            " WHERE revoked_at IS NULL").fetchone()["n"] == before_active_issued_keys
        row = conn.execute(
            "SELECT used_at, revoked_at FROM connect_codes"
            " WHERE tenant_id='tenant-a' AND agent_id='stop-new'"
        ).fetchone()
        assert row["used_at"] is None and row["revoked_at"] is None


def _mcp(client, method, params=None, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post(
        "/mcp", headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


def _call(client, name, arguments, token):
    return _mcp(client, "tools/call", {"name": name, "arguments": arguments}, token)


def test_oauth_discovery_challenge_and_tool_metadata(hub):
    protected = hub.get("/.well-known/oauth-protected-resource")
    assert protected.status_code == 200
    assert protected.json()["resource"] == RESOURCE
    assert protected.json()["authorization_servers"] == [HUB]

    metadata = hub.get("/.well-known/oauth-authorization-server")
    assert metadata.status_code == 200
    body = metadata.json()
    assert body["issuer"] == HUB
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["token_endpoint_auth_methods_supported"] == ["none"]
    assert body["authorization_response_iss_parameter_supported"] is True
    assert body["client_id_metadata_document_supported"] is False
    assert "tkey-a" not in metadata.text
    assert "chatgpt-key" not in metadata.text

    unauthenticated = _mcp(hub, "ping")
    assert unauthenticated.status_code == 401
    challenge = unauthenticated.headers["www-authenticate"]
    assert f'resource_metadata="{HUB}/.well-known/oauth-protected-resource"' in challenge
    assert 'scope="octopus:read"' in challenge

    _, tokens = _tokens(hub)
    tools = _mcp(hub, "tools/list", token=tokens["access_token"])
    assert tools.status_code == 200, tools.text
    by_name = {tool["name"]: tool for tool in tools.json()["result"]["tools"]}
    assert by_name["get_profile"]["_meta"]["openai/profile"] is True
    for tool in by_name.values():
        assert set(tool["annotations"]) == {
            "title", "readOnlyHint", "destructiveHint",
            "idempotentHint", "openWorldHint",
        }
        assert tool["outputSchema"]["type"] == "object"

    profile = _call(hub, "get_profile", {}, tokens["access_token"])
    result = profile.json()["result"]
    assert result["structuredContent"]["agent_id"] == "chatgpt"
    assert result["structuredContent"]["id"].startswith("prf_")
    assert "tkey-a" not in profile.text
    assert "chatgpt-key" not in profile.text


def test_oauth_scope_enforcement_and_dispatch(hub):
    _, read_tokens = _tokens(hub, scope="octopus:read")
    denied = _call(
        hub, "send_task",
        {"agent_id": "worker-a", "title": "Should not dispatch"},
        read_tokens["access_token"],
    )
    assert denied.status_code == 403
    assert "insufficient_scope" in denied.headers["www-authenticate"]
    assert "octopus:dispatch" in denied.headers["www-authenticate"]

    _, dispatch_tokens = _tokens(
        hub, scope="octopus:read octopus:dispatch"
    )
    created = _call(
        hub, "send_task",
        {
            "agent_id": "worker-a",
            "title": "Review the adapter",
            "body": "Check OAuth scopes",
            "acceptance_criteria": "Report PASS or FAIL with evidence",
        },
        dispatch_tokens["access_token"],
    )
    assert created.status_code == 200, created.text
    result = created.json()["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["agent_id"] == "worker-a"
    assert result["structuredContent"]["created_by_agent_id"] == "chatgpt"


def test_oauth_pkce_redirect_resource_and_single_use_code(hub):
    client_id = _register(hub)

    bad_resource = _authorize(
        hub, client_id, resource="https://other.example/mcp"
    )
    assert bad_resource.status_code == 302
    params = parse_qs(urlparse(bad_resource.headers["location"]).query)
    assert params["error"] == ["invalid_target"]
    assert params["iss"] == [HUB]

    bad_redirect = _authorize(
        hub, client_id, redirect_uri="https://chatgpt.com/other"
    )
    assert bad_redirect.status_code == 400
    assert bad_redirect.json()["error"] == "invalid_request"

    code = _code(hub, client_id)
    wrong_verifier = _token(hub, client_id, code, verifier="x" * 64)
    assert wrong_verifier.status_code == 400
    assert wrong_verifier.json()["error"] == "invalid_grant"
    replay = _token(hub, client_id, code)
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"

    code = _code(hub, client_id)
    wrong_redirect = _token(
        hub, client_id, code, redirect_uri="https://chatgpt.com/other"
    )
    assert wrong_redirect.status_code == 400
    assert wrong_redirect.json()["error"] == "invalid_grant"

    invalid_client = hub.post(
        "/oauth/register",
        json={
            "redirect_uris": ["http://evil.example/callback"],
            "token_endpoint_auth_method": "client_secret_basic",
        },
    )
    assert invalid_client.status_code == 400


