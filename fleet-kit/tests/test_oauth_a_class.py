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


# --- PR465 blocker regression tests (B-*) ---

def test_b_c4c6_env_scope_cannot_widen(hub, monkeypatch):
    oauth_hub, _ = hub
    monkeypatch.setenv(
        "OCTOPUS_OAUTH_GMAIL_SCOPE",
        "openid email https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/drive.readonly")
    cfg = oauth_hub.provider_config("gmail")
    assert "drive" not in cfg["scope"]


def test_b_c4c6_granted_superset_refused(hub):
    oauth_hub, state = hub
    state["scope"] = ("openid email "
                      "https://www.googleapis.com/auth/gmail.readonly "
                      "https://www.googleapis.com/auth/drive.readonly")
    with pytest.raises(oauth_hub.OAuthError) as e:
        _bind(hub, "gmail")
    assert e.value.code == "oauth_scope_exceeded"
    assert oauth_hub.list_bindings("tenant-a") == []


def test_b_c4c6_refresh_scope_superset_refused(hub):
    oauth_hub, state = hub
    _bind(hub, "google_workspace")
    state["scope"] = ("openid email profile "
                      "https://www.googleapis.com/auth/drive.readonly "
                      "https://www.googleapis.com/auth/calendar.readonly "
                      "https://www.googleapis.com/auth/gmail.readonly")
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    assert e.value.code == "oauth_scope_exceeded"


def test_b_c3_disconnect_status_and_fallback_no_revoke(hub,
                                                       monkeypatch):
    oauth_hub, _ = hub
    calls = []
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: calls.append(u) or (500, {}))
    oauth_hub.paste_token("tenant-a", "gmail", "me@example.com",
                          "short-token-123")
    result = oauth_hub.disconnect("tenant-a", "gmail",
                                  "me@example.com")
    assert result["revoke_status"] == \
        "not_revoked_fallback_credential"
    assert calls == []  # fallback never revoked provider-side
    oauth_hub.advanced_credential("tenant-a", "notion", "ws-x",
                                  "long-credential-123")
    result = oauth_hub.disconnect("tenant-a", "notion", "ws-x")
    assert result["revoke_status"] == \
        "not_revoked_fallback_credential"
    assert calls == []


def test_b_c3_disconnect_provider_5xx_reported(hub, monkeypatch):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    monkeypatch.setattr(oauth_hub, "transport",
                        lambda m, u, h, f: (503, {}))
    result = oauth_hub.disconnect("tenant-a", "google_workspace",
                                  "sub-1")
    assert result["revoke_status"] == \
        "revoke_failed_status_503_unmeasured"
    assert result["disconnected"] is True


def test_b_c3_replay_audit_failure_not_swallowed(hub):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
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
    seen = []

    def bad_hook(t, p, a):
        seen.append(p)
        raise RuntimeError("audit down")

    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.refresh("tenant-a", "google_workspace", "sub-1",
                          replay_audit_hook=bad_hook)
    assert e.value.code == "oauth_audit_failed"
    assert seen == ["google_workspace"]
    assert oauth_hub.list_bindings("tenant-a") == []


def test_b_c7_secret_switch_window(hub):
    oauth_hub, _ = hub
    now = oauth_hub._now()
    audits = []
    oauth_hub.begin_secret_switch(
        "gmail", "old-secret", "new-secret", "op-1",
        audit_hook=lambda t, p, a: audits.append(p), now=now)
    assert audits == ["gmail"]
    assert oauth_hub.secret_accepted("gmail", "old-secret", now)
    assert oauth_hub.secret_accepted("gmail", "new-secret", now)
    later = now + 73 * 3600
    assert not oauth_hub.secret_accepted("gmail", "old-secret",
                                         later)
    assert oauth_hub.secret_accepted("gmail", "new-secret", later)
    assert oauth_hub.rollback_secret("gmail", "old-secret",
                                     now=now)["rolled_back"]
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.rollback_secret("gmail", "old-secret", now=later)
    assert e.value.code == "oauth_secret_rollback_refused"
    # Hash-only at rest: raw secrets never in the switch table.
    from app import storage as db
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM oauth_secret_switch").fetchone()
    assert "old-secret" not in str(row)
    assert "new-secret" not in str(row)


def test_b_wire_routes_and_scheduler_registered():
    import pathlib
    main = pathlib.Path("fleet-kit/app/main.py").read_text() \
        if pathlib.Path("fleet-kit/app/main.py").exists() else \
        pathlib.Path("app/main.py").read_text()
    assert "/oauth/{provider}/advanced-credential" in main
    assert "/oauth/{provider}/secret-switch" in main
    assert "_oauth_refresh_loop" in main
    assert "refresh_due" in main


# --- PR465 r2 blocker regression tests ---

def test_b_c4c6_refresh_no_scope_refused(hub, monkeypatch):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-2",
                                  "refresh_token": "rt-2"}))
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    assert e.value.code == "oauth_scope_missing"


def test_b_c4c6_non_string_scope_refused(hub):
    oauth_hub, state = hub
    state["scope"] = ["openid", "email"]
    with pytest.raises(oauth_hub.OAuthError) as e:
        _bind(hub, "google_workspace")
    assert e.value.code == "oauth_scope_invalid"
    assert oauth_hub.list_bindings("tenant-a") == []


def test_b_c4c6_env_urls_pinned(hub, monkeypatch):
    oauth_hub, _ = hub
    monkeypatch.setenv("OCTOPUS_OAUTH_GMAIL_TOKEN_URL",
                       "https://evil.example/token")
    monkeypatch.setenv("OCTOPUS_OAUTH_GMAIL_AUTH_URL",
                       "https://evil.example/auth")
    monkeypatch.setenv("OCTOPUS_OAUTH_GMAIL_REVOKE_URL",
                       "https://evil.example/revoke")
    cfg = oauth_hub.provider_config("gmail")
    assert cfg["token_url"] == "https://oauth2.googleapis.com/token"
    assert cfg["auth_url"].startswith("https://accounts.google.com/")
    assert cfg["revoke_url"] == "https://oauth2.googleapis.com/revoke"


def test_b_c3_same_token_consumed_then_replay_audited(hub, monkeypatch):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    scope = ("openid email profile "
             "https://www.googleapis.com/auth/drive.readonly "
             "https://www.googleapis.com/auth/calendar.readonly")
    # Provider returns the SAME refresh token: consumed row is
    # recorded still_current, next refresh is not self-revoked.
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-2",
                                  "refresh_token": "rt-1",
                                  "scope": scope}))
    oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    from app import storage as db
    with db.connect() as conn:
        row = conn.execute(
            "SELECT still_current FROM oauth_refresh_consumed "
            "WHERE refresh_hash=?",
            (oauth_hub._hash("rt-1"),)).fetchone()
    assert tuple(row) == (1,)
    # Next refresh rotates away: row flips to still_current=0.
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-3",
                                  "refresh_token": "rt-9",
                                  "scope": scope}))
    oauth_hub.refresh("tenant-a", "google_workspace", "sub-1")
    with db.connect() as conn:
        row = conn.execute(
            "SELECT still_current FROM oauth_refresh_consumed "
            "WHERE refresh_hash=?",
            (oauth_hub._hash("rt-1"),)).fetchone()
    assert tuple(row) == (0,)
    # Resurfacing rt-1 now is replay: whole chain + audit hook.
    payload = oauth_hub.get_token(
        "tenant-a", "google_workspace", "sub-1")
    payload["refresh_token"] = "rt-1"
    envelope, version = oauth_hub._encrypt(
        "tenant-a", "google_workspace", "sub-1", payload)
    with db.connect() as conn:
        conn.execute(
            "UPDATE oauth_bindings SET envelope=?, key_version=?",
            (envelope, version))
    seen = []
    with pytest.raises(oauth_hub.OAuthError):
        oauth_hub.refresh(
            "tenant-a", "google_workspace", "sub-1",
            replay_audit_hook=lambda t, p, a: seen.append(p))
    assert seen == ["google_workspace"]
    assert oauth_hub.list_bindings("tenant-a") == []


def test_b_c7_switch_cannot_reset_and_accepted(hub):
    oauth_hub, _ = hub
    now = oauth_hub._now()
    oauth_hub.begin_secret_switch("gmail", "old-s", "new-s", "op",
                                  now=now)
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.begin_secret_switch(
            "gmail", "new-s", "third-s", "op", now=now + 3600)
    assert e.value.code == "oauth_secret_switch_active"
    # Current Hub-env secret accepted with no switch row (youtube).
    assert oauth_hub.secret_accepted("youtube", "gsec", now)
    assert not oauth_hub.secret_accepted("youtube", "old-s", now)
    assert oauth_hub.secret_accepted("gmail", "old-s", now)
    assert not oauth_hub.secret_accepted(
        "gmail", "old-s", now + 73 * 3600)


def test_b_c7_old_secret_retry_only_auth_failure(hub, monkeypatch):
    oauth_hub, _ = hub
    now = oauth_hub._now()
    oauth_hub.begin_secret_switch("gmail", "old-s", "gsec", "op",
                                  now=now)
    monkeypatch.setenv("OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET_OLD",
                       "old-s")
    calls = []

    def flaky(method, url, headers, form):
        calls.append(form.get("client_secret"))
        if len(calls) == 1:
            return 500, {"error": "server_error"}
        return 200, {"access_token": "at"}

    monkeypatch.setattr(oauth_hub, "transport", flaky)
    cfg = oauth_hub.provider_config("gmail")
    with pytest.raises(oauth_hub.OAuthError):
        oauth_hub._exchange("gmail", cfg, {"grant_type": "x"})
    assert calls == ["gsec"]  # 5xx: no old-secret retry

    calls.clear()

    def auth_fail(method, url, headers, form):
        calls.append(form.get("client_secret"))
        if len(calls) == 1:
            return 401, {"error": "invalid_client"}
        return 200, {"access_token": "at"}

    monkeypatch.setattr(oauth_hub, "transport", auth_fail)
    body = oauth_hub._exchange("gmail", cfg, {"grant_type": "x"})
    assert body["access_token"] == "at"
    assert calls == ["gsec", "old-s"]  # shared Google env name


def test_b_c1_workflow_scan_gmail_youtube_utf16_no_vacuous():
    import pathlib
    wf = pathlib.Path(".github/workflows/flutter-app.yml")
    if not wf.exists():
        wf = pathlib.Path("../.github/workflows/flutter-app.yml")
    text = wf.read_text(encoding="utf-8")
    for name in ("GMAIL_OAUTH_CLIENT_SECRET",
                 "YOUTUBE_OAUTH_CLIENT_SECRET"):
        assert text.count(name) >= 3, name
    assert "BigEndianUnicode" in text  # UTF16 scan
    assert "must not pass vacuously" in text
    assert "value scan vacuous" not in text
    # Restored secret-name assertion: connector secret env names
    # are scan-only, never written into oauth_config sections.
    for line in text.splitlines():
        if "client_secret = $env:" in line:
            assert "GOOGLE_OAUTH_CLIENT_SECRET" in line, line
        for name in ("GOOGLE_WORKSPACE_OAUTH_CLIENT_SECRET",
                     "GMAIL_OAUTH_CLIENT_SECRET",
                     "YOUTUBE_OAUTH_CLIENT_SECRET",
                     "NOTION_OAUTH_CLIENT_SECRET"):
            if name in line and "client_id" in line:
                raise AssertionError(line)


def test_b_c8_docs_seven_places_present():
    import pathlib
    root = pathlib.Path("docs")
    if not (root / "connectors-mail.md").exists():
        root = pathlib.Path("../docs")
    for name in ("connectors-mail.md", "google-login.md",
                 "notion-oauth.md", "connectors-batch1-comms.md",
                 "oauth-hub-plan.md",
                 "cloud-slim-p3-design-clauses.md",
                 "connectors-youtube.md"):
        assert (root / name).exists(), name


def test_b_wire_client_hub_flow_no_local_secret():
    import pathlib
    root = pathlib.Path("flutter-app/lib")
    if not (root / "core/notion_oauth.dart").exists():
        root = pathlib.Path("../flutter-app/lib")
    notion = (root / "core/notion_oauth.dart").read_text(
        encoding="utf-8")
    assert "/oauth/providers" in notion
    assert "clientSecret" not in notion
    assert "refreshToken" not in notion
    assert "53682" not in notion  # no local loopback exchange
    section = (root / "pages/third_party_connectors_section.dart") \
        .read_text(encoding="utf-8")
    assert "hubOAuthProviderByConnectorId" in section
    assert "HubOAuthFlow.fromApi" in section
    main = pathlib.Path("fleet-kit/app/main.py")
    if not main.exists():
        main = pathlib.Path("app/main.py")
    assert "/oauth/{provider}/secret-rollback" in \
        main.read_text(encoding="utf-8")
