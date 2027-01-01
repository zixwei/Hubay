"""Audit-s3 third-party missing operations (8 items).

1 Hub bindings echo/merge data + client wiring
2 Hub disconnect DELETE revoke echo
3 manual refresh + needs_reauth reauth entry data
4 paste-token to Hub (tier split + account input, client)
5 advanced-credential to Hub, never counts as connected
6 secret-switch admin entry (no echo, no log of secret)
7 secret-rollback + switch status GET
8 get_token consumer internal route (tenant auth, write flag,
  error-code mapping, refresh token never leaves Hub)

Synthetic values only.
"""
import base64
import hashlib
import json
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KEY1 = base64.urlsafe_b64encode(b"k" * 32).decode()
TENANT = {"X-API-Key": "smoke-test-key"}


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    from app import config, oauth_hub
    monkeypatch.setattr(config, "DATABASE_PATH",
                        str(tmp_path / "hub.db"))
    from app import storage as _db
    _db.init_db()
    monkeypatch.setenv("OCTOPUS_OAUTH_MASTER_KEYS",
                       json.dumps({"1": KEY1}))
    for provider in ("NOTION", "GMAIL"):
        monkeypatch.setenv(f"OCTOPUS_OAUTH_{provider}_CLIENT_ID",
                           "cid")
        monkeypatch.setenv(
            f"OCTOPUS_OAUTH_{provider}_CLIENT_SECRET", "csec")
        monkeypatch.setenv(
            f"OCTOPUS_OAUTH_{provider}_REDIRECT_URI",
            f"https://hub.example/oauth/{provider.lower()}/callback")
    calls = []

    def fake_transport(method, url, headers, form):
        calls.append((method, url, dict(form or {})))
        if url.endswith("/revoke"):
            return 200, {}
        if form and form.get("grant_type") == "authorization_code":
            return 200, {"access_token": "at-1",
                         "refresh_token": "rt-1",
                         "workspace_id": "ws-1",
                         "token_type": "Bearer"}
        if form and form.get("grant_type") == "refresh_token":
            return 200, {"access_token": "at-2",
                         "refresh_token": "rt-2",
                         "token_type": "Bearer", "expires_in": 3600}
        return 200, {}

    monkeypatch.setattr(oauth_hub, "transport", fake_transport)
    return oauth_hub, calls


@pytest.fixture()
def client(hub):
    """Main app (existing /oauth routes) + audit-s3 router.

    main.py is not modified by this change, so the test mounts
    the new router the way the parent will: include_router.
    Mounting twice across tests is harmless (first match wins,
    same handlers)."""
    from fastapi.testclient import TestClient
    from app import main
    from app.routers import audit_s3_thirdparty
    if not any(getattr(r, "path", "") == "/internal/oauth/token"
               for r in main.app.routes):
        audit_s3_thirdparty.install(main.app)
    return TestClient(main.app)


def _bind_notion(hub, tenant="default"):
    oauth_hub, _ = hub
    url, session = oauth_hub.start(tenant, "notion")
    state = urllib.parse.parse_qs(
        urllib.parse.urlparse(url).query)["state"][0]
    return oauth_hub.callback("notion", "code-1", state, session,
                              lambda t: True)


def _dart(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    if rel.endswith("third_party_connectors_section.dart"):
        # Split into part files (2026-12-31): assertions unchanged,
        # read facade + parts concatenated.
        pages = ROOT / "flutter-app/lib/pages"
        for part in sorted(pages.glob(
                "third_party_connectors_section_*.dart")):
            text += part.read_text(encoding="utf-8")
    return text


# --- 1: bindings echo / merge ---------------------------------------

def test_1_bindings_echo_fields_for_merge(hub, client):
    oauth_hub, _ = hub
    _bind_notion(hub)
    oauth_hub.paste_token("default", "notion", "ws-paste",
                          "paste-token-123")
    resp = client.get("/oauth/bindings", headers=TENANT)
    assert resp.status_code == 200, resp.text
    rows = {r["account"]: r for r in resp.json()["bindings"]}
    assert rows["ws-1"]["connection_state"] == "connected"
    assert rows["ws-1"]["counts_as_connected"] is True
    assert rows["ws-1"]["needs_reauth"] is False
    assert rows["ws-1"]["origin"] == "oauth"
    assert rows["ws-paste"]["connection_state"] == "manual_token"
    assert rows["ws-paste"]["counts_as_connected"] is False
    assert "paste-token-123" not in resp.text
    # Client merges Hub rows into the connector cards.
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "_hubBindings" in section and "_hubFor" in section
    assert "_HubAccountRow" in section
    flow = _dart("flutter-app/lib/core/notion_oauth.dart")
    assert "refreshStatus" in flow and "needsReauth" in flow


# --- 2: disconnect DELETE revoke echo --------------------------------

def test_2_disconnect_delete_revoke_echo(hub, client):
    oauth_hub, calls = hub
    _bind_notion(hub)
    # Notion has no revoke endpoint: echoed unmeasured, not faked.
    resp = client.delete("/oauth/notion/binding",
                         params={"account": "ws-1"}, headers=TENANT)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "disconnected": True,
        "revoke_status": "unknown_no_revoke_endpoint"}
    assert oauth_hub.list_bindings("default") == []
    # Paste fallback: never revoked provider-side, echoed as such.
    client.post("/oauth/notion/paste-token", headers=TENANT,
                json={"account": "ws-p", "token": "paste-token-123"})
    resp = client.delete("/oauth/notion/binding",
                         params={"account": "ws-p"}, headers=TENANT)
    assert resp.json()["revoke_status"] == \
        "not_revoked_fallback_credential"
    assert not any(u.endswith("/revoke") for _, u, _ in calls)
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "_disconnectHub" in section
    assert "revoke_requested_unmeasured" in section


# --- 3: manual refresh + needs_reauth --------------------------------

def test_3_manual_refresh_and_needs_reauth(hub, client):
    oauth_hub, _ = hub
    _bind_notion(hub)
    resp = client.post("/oauth/notion/refresh", headers=TENANT,
                       json={"account": "ws-1"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["token_version"] == 2
    # Force needs_reauth: binding echo flips the flag the
    # client renders the reauthorization entry from.
    from app import storage as db
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET refresh_status='needs_reauth' "
            "WHERE provider='notion' AND account='ws-1'")
    rows = oauth_hub.list_bindings("default")
    assert rows[0]["needs_reauth"] is True
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "_refreshHub" in section and "_reauthHub" in section
    assert "needsReauth" in section


# --- 4: paste-token to Hub -------------------------------------------

def test_4_paste_token_hub_readonly_24h(hub, client):
    resp = client.post("/oauth/notion/paste-token", headers=TENANT,
                       json={"account": "ws-paste",
                             "token": "paste-token-456"})
    assert resp.status_code == 200, resp.text
    assert "paste-token-456" not in resp.text
    assert resp.json()["scope_policy"] == "readonly"
    assert resp.json()["expires_in"] == 24 * 3600
    # Account input is mandatory and validated Hub-side.
    resp = client.post("/oauth/notion/paste-token", headers=TENANT,
                       json={"account": "bad account!",
                             "token": "paste-token-456"})
    assert resp.status_code == 400
    # Client: tier split + account input, paste goes to Hub.
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "hubFallback" in section and "hubAccount" in section
    assert "pasteToken" in section
    flow = _dart("flutter-app/lib/core/notion_oauth.dart")
    assert "/paste-token" in flow


# --- 5: advanced-credential ------------------------------------------

def test_5_advanced_credential_not_connected(hub, client):
    oauth_hub, _ = hub
    resp = client.post("/oauth/notion/advanced-credential",
                       headers=TENANT,
                       json={"account": "ws-adv",
                             "token": "advanced-cred-123"})
    assert resp.status_code == 200, resp.text
    assert "advanced-cred-123" not in resp.text
    assert resp.json()["counts_as_connected"] is False
    assert resp.json()["connection_state"] == "advanced_credential"
    rows = oauth_hub.list_bindings("default")
    assert rows[0]["counts_as_connected"] is False
    assert rows[0]["connection_state"] == "advanced_credential"
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "advancedCredential" in section
    assert "不计已连接" in section


# --- 6: secret-switch admin entry ------------------------------------

def test_6_secret_switch_admin_no_echo(hub, client):
    # No key: refused. Tenant (admin) key: recorded hash-only.
    resp = client.post("/oauth/notion/secret-switch",
                       json={"old_secret": "old-secret-1",
                             "new_secret": "new-secret-1"})
    assert resp.status_code == 401
    resp = client.post("/oauth/notion/secret-switch", headers=TENANT,
                       json={"old_secret": "old-secret-1",
                             "new_secret": "new-secret-1"})
    assert resp.status_code == 200, resp.text
    assert "old-secret-1" not in resp.text
    assert "new-secret-1" not in resp.text
    from app import storage as db
    with db.connect() as conn:
        row = conn.execute(
            "SELECT old_secret_hash, new_secret_hash "
            "FROM oauth_secret_switch WHERE provider='notion'"
        ).fetchone()
    assert row[0] == hashlib.sha256(b"old-secret-1").hexdigest()
    assert row[1] == hashlib.sha256(b"new-secret-1").hexdigest()
    section = _dart(
        "flutter-app/lib/pages/third_party_connectors_section.dart")
    assert "_SecretSwitchAdminTile" in section
    assert "_oldController.clear()" in section


# --- 7: rollback + switch status GET ---------------------------------

def test_7_rollback_and_switch_status_get(hub, client):
    oauth_hub, _ = hub
    resp = client.get("/oauth/notion/secret-switch", headers=TENANT)
    assert resp.status_code == 200, resp.text
    assert resp.json()["switch_active"] is False
    assert resp.headers["cache-control"] == "no-store"
    client.post("/oauth/notion/secret-switch", headers=TENANT,
                json={"old_secret": "old-secret-1",
                      "new_secret": "new-secret-1"})
    resp = client.get("/oauth/notion/secret-switch", headers=TENANT)
    body = resp.json()
    assert body["switch_active"] is True
    assert body["rollback_allowed"] is True
    assert body["rolled_back"] is False
    # Status never carries secret values or hashes.
    assert "old-secret-1" not in resp.text
    assert hashlib.sha256(b"old-secret-1").hexdigest() \
        not in resp.text
    resp = client.post("/oauth/notion/secret-rollback",
                       headers=TENANT,
                       json={"secret": "old-secret-1"})
    assert resp.status_code == 200, resp.text
    assert "old-secret-1" not in resp.text
    resp = client.get("/oauth/notion/secret-switch", headers=TENANT)
    assert resp.json()["rolled_back"] is True
    assert resp.json()["rollback_allowed"] is False
    # Unknown provider / no auth.
    assert client.get("/oauth/nope/secret-switch",
                      headers=TENANT).status_code == 404
    assert client.get(
        "/oauth/notion/secret-switch").status_code == 401
    assert oauth_hub.secret_switch_status("gmail")[
        "switch_active"] is False


# --- 8: get_token consumer internal route ----------------------------

def test_8_internal_token_route(hub, client):
    oauth_hub, _ = hub
    _bind_notion(hub)
    # No auth refused; tenant read returns access token only.
    resp = client.post("/internal/oauth/token",
                       json={"provider": "notion",
                             "account": "ws-1"})
    assert resp.status_code == 401
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-1", "write": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["access_token"] == "at-1"
    assert "refresh_token" not in body
    assert "rt-1" not in resp.text
    assert resp.headers["cache-control"] == "no-store"
    # Error-code mapping: unknown provider / not bound / bad body.
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "nope", "account": "x"})
    assert (resp.status_code, resp.json()["error"]) == \
        (404, "oauth_provider_unknown")
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion", "account": "zz"})
    assert (resp.status_code, resp.json()["error"]) == \
        (404, "oauth_not_bound")
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-1", "write": "yes"})
    assert (resp.status_code, resp.json()["error"]) == \
        (400, "oauth_token_request_invalid")
    # Cross-tenant is indistinguishable not-bound.
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.get_token_for_agent("tenant-b", "notion", "ws-1")
    assert e.value.code == "oauth_not_bound"


def test_8_internal_token_write_and_states(hub, client):
    oauth_hub, _ = hub
    oauth_hub.paste_token("default", "notion", "ws-paste",
                          "paste-token-123")
    # Read ok, write refused read-only.
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-paste"})
    assert resp.status_code == 200
    assert resp.json()["counts_as_connected"] is False
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-paste", "write": True})
    assert (resp.status_code, resp.json()["error"]) == \
        (403, "oauth_readonly_scope")
    # Expired paste: 410 at use time.
    from app import storage as db
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET expires_at=0 "
            "WHERE account='ws-paste'")
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-paste"})
    assert (resp.status_code, resp.json()["error"]) == \
        (410, "oauth_token_expired")
    # needs_reauth: 409 + flag, dead token never handed out.
    _bind_notion(hub)
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET "
            "refresh_status='needs_reauth' WHERE account='ws-1'")
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-1"})
    assert resp.status_code == 409
    assert resp.json()["error"] == "oauth_reauth_required"
    assert resp.json()["needs_reauth"] is True
    assert "at-1" not in resp.text


def test_8_internal_token_expired_oauth_refreshes(hub, client):
    oauth_hub, calls = hub
    _bind_notion(hub)
    from app import storage as db
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET expires_at=0 "
            "WHERE account='ws-1'")
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-1"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["access_token"] == "at-2"
    assert "rt-2" not in resp.text
    assert any(f.get("grant_type") == "refresh_token"
               for _, _, f in calls)


def test_8_internal_token_agent_key(hub, client, monkeypatch):
    oauth_hub, _ = hub
    from app.identity.keyhash import hash_key_map
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a"})))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(
        hash_key_map({"key-agent-a": {
            "agent_id": "agent-a", "tenant_id": "tenant-a"}})))
    oauth_hub.paste_token("tenant-a", "notion", "ws-a",
                          "paste-token-123")
    from conftest import admit_agent
    resp = client.post("/agents", headers={"X-API-Key": "key-a"},
                       json={"agent_id": "agent-a", "name": "A",
                             "endpoint": "http://agent-a"})
    assert resp.status_code == 200, resp.text
    admit_agent(client, "key-a", "agent-a",
                account_ref="audit-s3-agent-acct")
    # Agent in the same tenant can consume; secret-switch
    # status stays admin-only for the same agent key.
    resp = client.post("/internal/oauth/token",
                       headers={"X-API-Key": "key-agent-a"},
                       json={"provider": "notion", "account": "ws-a"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["access_token"] == "paste-token-123"
    resp = client.get("/oauth/notion/secret-switch",
                      headers={"X-API-Key": "key-agent-a"})
    assert resp.status_code == 403


def test_8_internal_token_audit_failure_releases_nothing(
        hub, client, monkeypatch):
    oauth_hub, _ = hub
    _bind_notion(hub)
    from app.routers import audit_s3_thirdparty as router_mod

    def boom(*args, **kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr(router_mod.audit, "record", boom)
    resp = client.post("/internal/oauth/token", headers=TENANT,
                       json={"provider": "notion",
                             "account": "ws-1"})
    assert resp.status_code == 503
    assert resp.json()["error"] == "oauth_audit_failed"
    assert "at-1" not in resp.text
