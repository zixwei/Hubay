"""A-class logical providers (docs/oauth-plan.md C1-C8)."""
import base64
import json
import urllib.parse

import pytest

KEY1 = base64.urlsafe_b64encode(b"k" * 32).decode()


def _id_token(sub="sub-1"):
    payload = base64.urlsafe_b64encode(
        json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"h.{payload}.s"


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    from app import config, oauth_hub
    monkeypatch.setattr(config, "DATABASE_PATH",
                        str(tmp_path / "hub.db"))
    from app import storage as _db
    _db.init_db()
    monkeypatch.setenv("OCTOPUS_OAUTH_MASTER_KEYS",
                       json.dumps({"1": KEY1}))
    # One shared Google client in Hub env only (C1/C4).
    monkeypatch.setenv("OCTOPUS_OAUTH_GOOGLE_CLIENT_ID", "gcid")
    monkeypatch.setenv("OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET", "gsec")
    for name in ("GOOGLE_WORKSPACE", "GMAIL", "YOUTUBE"):
        monkeypatch.setenv(
            f"OCTOPUS_OAUTH_{name}_REDIRECT_URI",
            f"https://hub.example/oauth/{name.lower()}/callback")
    monkeypatch.setenv("OCTOPUS_OAUTH_NOTION_CLIENT_ID", "ncid")
    monkeypatch.setenv("OCTOPUS_OAUTH_NOTION_CLIENT_SECRET", "nsec")
    monkeypatch.setenv(
        "OCTOPUS_OAUTH_NOTION_REDIRECT_URI",
        "https://hub.example/oauth/notion/callback")
    scopes = {
        "drive": "openid email profile "
                 "https://www.googleapis.com/auth/drive.readonly "
                 "https://www.googleapis.com/auth/calendar.readonly",
    }
    state = {"scope": scopes["drive"], "refresh": "rt-1"}

    def fake(method, url, headers, form):
        if "youtube/v3/channels" in url:
            assert headers["Authorization"] == "Bearer at-1"
            return 200, {"items": [{"id": "chan-9"}]}
        if form and form.get("grant_type") == "authorization_code":
            return 200, {"access_token": "at-1",
                         "refresh_token": state["refresh"],
                         "id_token": _id_token(),
                         "scope": state["scope"],
                         "expires_in": 3600,
                         "token_type": "Bearer",
                         "workspace_id": "ws-1"}
        if form and form.get("grant_type") == "refresh_token":
            return 200, {"access_token": "at-2",
                         "refresh_token": "rt-2",
                         "scope": state["scope"],
                         "expires_in": 3600,
                         "token_type": "Bearer"}
        return 200, {}

    monkeypatch.setattr(oauth_hub, "transport", fake)
    return oauth_hub, state


def _bind(hub, provider, tenant="tenant-a"):
    oauth_hub, _ = hub
    url, session = oauth_hub.start(tenant, provider)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    result = oauth_hub.callback(provider, "code", q["state"][0],
                                session, lambda t: True)
    return url, q, result


def test_google_workspace_pkce_s256_offline_readonly(hub):
    _, q, result = _bind(hub, "google_workspace")
    assert q["code_challenge_method"] == ["S256"]
    assert q["access_type"] == ["offline"]
    assert "drive.readonly" in q["scope"][0]
    assert "gmail" not in q["scope"][0]  # C4 no scope union
    assert result["account"] == "sub-1"


def test_gmail_independent_binding_same_sub(hub):
    oauth_hub, state = hub
    _bind(hub, "google_workspace")
    state["scope"] = ("openid email "
                      "https://www.googleapis.com/auth/gmail.readonly")
    _, _, result = _bind(hub, "gmail")
    assert result["account"] == "sub-1"
    rows = oauth_hub.list_bindings("tenant-a")
    assert {r["provider"] for r in rows} == {
        "google_workspace", "gmail"}
    # Disconnecting gmail spares workspace (C4).
    oauth_hub.disconnect("tenant-a", "gmail", "sub-1")
    rows = oauth_hub.list_bindings("tenant-a")
    assert [r["provider"] for r in rows] == ["google_workspace"]


def test_granted_scope_missing_no_binding(hub):
    oauth_hub, state = hub
    state["scope"] = "openid email"
    with pytest.raises(oauth_hub.OAuthError) as e:
        _bind(hub, "gmail")
    assert e.value.code == "oauth_scope_missing"
    assert oauth_hub.list_bindings("tenant-a") == []


def test_youtube_channel_identity(hub):
    _, _, state = hub[0], None, hub[1]
    state["scope"] = ("openid email "
                      "https://www.googleapis.com/auth/youtube.readonly")
    _, _, result = _bind(hub, "youtube")
    assert result["account"] == "youtube-channel:chan-9"


def test_unconfigured_status_wording(hub, monkeypatch):
    oauth_hub, _ = hub
    monkeypatch.delenv("OCTOPUS_OAUTH_GMAIL_REDIRECT_URI")
    status = oauth_hub.provider_status("gmail")
    assert status["configured"] is False
    assert "未配置" in status["message"]
    assert oauth_hub.provider_status("youtube")["configured"]


def test_paste_and_advanced_not_connected(hub):
    oauth_hub, _ = hub
    oauth_hub.paste_token("tenant-a", "gmail", "me@example.com",
                          "short-token-123")
    oauth_hub.advanced_credential("tenant-a", "notion", "ws-x",
                                  "long-credential-123")
    rows = {r["provider"]: r
            for r in oauth_hub.list_bindings("tenant-a")}
    assert rows["gmail"]["connection_state"] == "manual_token"
    assert rows["notion"]["connection_state"] == \
        "advanced_credential"
    assert not any(r["counts_as_connected"] for r in rows.values())


def test_refresh_replay_whole_chain_revocation(hub):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    # Simulate a replayed old refresh token resurfacing in the
    # envelope: whole chain must be revoked (C3).
    from app import storage as db
    payload = oauth_hub.get_token(
        "tenant-a", "google_workspace", "sub-1")
    payload["refresh_token"] = "rt-1"
    envelope, version = oauth_hub._encrypt(
        "tenant-a", "google_workspace", "sub-1", payload)
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET envelope=?, key_version=?",
            (envelope, version))
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    assert e.value.code == "oauth_reauth_required"
    assert oauth_hub.list_bindings("tenant-a") == []


def test_refresh_due_scan(hub):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    from app import storage as db
    with db.connect() as conn:
        conn.execute("UPDATE oauth_bindings SET expires_at=?",
                     (oauth_hub._now() + 60,))
    results = oauth_hub.refresh_due()
    assert results[0]["result"] == "refreshed"
    assert oauth_hub.get_token(
        "tenant-a", "google_workspace", "sub-1"
    )["access_token"] == "at-2"
