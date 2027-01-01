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
    # B-C7 r3: new_secret_hash acceptance expires with the
    # window too; only the current Hub-env secret (gsec)
    # stays accepted afterwards.
    assert not oauth_hub.secret_accepted("gmail", "new-secret",
                                         later)
    assert oauth_hub.secret_accepted("gmail", "gsec", later)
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
    # main.py facade+parts split (2027-01-01): read concatenation.
    _app_dir = pathlib.Path("fleet-kit/app") \
        if pathlib.Path("fleet-kit/app/main.py").exists() else \
        pathlib.Path("app")
    main = "".join((_app_dir / _n).read_text() for _n in (
        "main.py", "main_middleware.py", "main_wiring.py",
        "main_startup.py", "main_handlers.py"))
    # oauth routes moved to app/routers/oauth.py (main.py split);
    # the refresh scheduler stays in main.py.
    oauth_router = pathlib.Path(
        "fleet-kit/app/routers/oauth.py").read_text() \
        if pathlib.Path("fleet-kit/app/routers/oauth.py").exists() else \
        pathlib.Path("app/routers/oauth.py").read_text()
    assert "/oauth/{provider}/advanced-credential" in oauth_router
    assert "/oauth/{provider}/secret-switch" in oauth_router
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
    # Split into part files (2026-12-31): assertions unchanged,
    # read facade + parts concatenated.
    for part in sorted((root / "pages").glob(
            "third_party_connectors_section_*.dart")):
        section += part.read_text(encoding="utf-8")
    assert "hubOAuthProviderByConnectorId" in section
    assert "HubOAuthFlow.fromApi" in section
    oauth_router = pathlib.Path("fleet-kit/app/routers/oauth.py")
    if not oauth_router.exists():
        oauth_router = pathlib.Path("app/routers/oauth.py")
    assert "/oauth/{provider}/secret-rollback" in \
        oauth_router.read_text(encoding="utf-8")


# --- PR465 r3 blocker regression tests ---

def test_b_c4c6_r3_notion_empty_scope_rule(hub, monkeypatch):
    oauth_hub, state = hub
    # Any granted scope at callback exceeds Notion's pinned
    # empty ceiling; no binding is written.
    state["scope"] = "read"
    with pytest.raises(oauth_hub.OAuthError) as e:
        _bind(hub, "notion")
    assert e.value.code == "oauth_scope_exceeded"
    assert oauth_hub.list_bindings("tenant-a") == []
    # Empty/missing scope is the only pass (explicit rule).
    state["scope"] = ""
    _, _, result = _bind(hub, "notion")
    assert result["account"] == "ws-1"
    # Refresh carrying a scope is refused the same way.
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-2",
                                  "refresh_token": "rt-2",
                                  "scope": "write"}))
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.refresh("tenant-a", "notion", "ws-1")
    assert e.value.code == "oauth_scope_exceeded"
    # Refresh with no scope field passes for Notion only.
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-2",
                                  "refresh_token": "rt-2"}))
    assert oauth_hub.refresh(
        "tenant-a", "notion", "ws-1")["token_version"] == 2


def test_b_c4c6_r3_refresh_missing_scope_all_google(hub,
                                                    monkeypatch):
    oauth_hub, state = hub
    cases = [
        ("google_workspace",
         "openid email profile "
         "https://www.googleapis.com/auth/drive.readonly "
         "https://www.googleapis.com/auth/calendar.readonly"),
        ("gmail",
         "openid email "
         "https://www.googleapis.com/auth/gmail.readonly"),
        ("youtube",
         "openid email "
         "https://www.googleapis.com/auth/youtube.readonly"),
    ]
    for provider, scope in cases:
        state["scope"] = scope
        state["refresh"] = f"rt-{provider}"
        _bind(hub, provider)
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: (200, {"access_token": "at-2",
                                  "refresh_token": "rt-new"}))
    accounts = {"google_workspace": "sub-1", "gmail": "sub-1",
                "youtube": "youtube-channel:chan-9"}
    for provider, _scope in cases:
        with pytest.raises(oauth_hub.OAuthError) as e:
            oauth_hub.refresh("tenant-a", provider,
                              accounts[provider])
        assert e.value.code == "oauth_scope_missing", provider


def test_b_c7_r3_rollback_state_consumed_by_exchange(hub,
                                                     monkeypatch):
    oauth_hub, _ = hub
    now = oauth_hub._now()
    oauth_hub.begin_secret_switch("gmail", "old-s", "gsec", "op",
                                  now=now)
    result = oauth_hub.rollback_secret("gmail", "old-s", now=now)
    assert result["rolled_back"] and result["rolled_back_at"]
    # New secret refused after rollback; old accepted.
    assert oauth_hub.secret_accepted("gmail", "old-s", now)
    assert not oauth_hub.secret_accepted("gmail", "gsec", now)
    # Rolled back but old secret not in Hub env: exchange
    # refuses explicitly instead of using the new secret.
    cfg = oauth_hub.provider_config("gmail")
    assert cfg["secret_rolled_back"]
    assert cfg["secret_rollback_unconfigured"]
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub._exchange("gmail", cfg, {"grant_type": "x"})
    assert e.value.code == "oauth_secret_rollback_not_configured"
    # With the old secret in env, provider_config makes it
    # active and the exchange presents it first.
    monkeypatch.setenv("OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET_OLD",
                       "old-s")
    cfg = oauth_hub.provider_config("gmail")
    assert cfg["client_secret"] == "old-s"
    assert not cfg["secret_rollback_unconfigured"]
    calls = []
    monkeypatch.setattr(
        oauth_hub, "transport",
        lambda m, u, h, f: calls.append(f.get("client_secret"))
        or (200, {"access_token": "at"}))
    oauth_hub._exchange("gmail", cfg, {"grant_type": "x"})
    assert calls == ["old-s"]


def test_b_c7_r3_begin_switch_atomic_and_supersedes(hub):
    oauth_hub, _ = hub
    now = oauth_hub._now()
    oauth_hub.begin_secret_switch("gmail", "old-s", "new-s", "op",
                                  now=now)
    # Concurrent-style second begin inside the window is
    # refused by the in-transaction recheck, row unchanged.
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.begin_secret_switch(
            "gmail", "new-s", "third-s", "op", now=now + 60)
    assert e.value.code == "oauth_secret_switch_active"
    row = oauth_hub._switch_row("gmail")
    assert row[2] == oauth_hub._hash("new-s")
    # After the window a new switch supersedes both hashes:
    # the previous new secret is no longer accepted.
    later = now + 73 * 3600
    oauth_hub.begin_secret_switch(
        "gmail", "new-s", "fourth-s", "op", now=later)
    assert oauth_hub.secret_accepted("gmail", "fourth-s", later)
    assert oauth_hub.secret_accepted("gmail", "new-s", later)
    assert not oauth_hub.secret_accepted("gmail", "old-s", later)
    assert not oauth_hub.secret_accepted(
        "gmail", "fourth-s", later + 73 * 3600)


def test_b_wire_r3_same_account_reauth_bumps_version(hub):
    oauth_hub, _ = hub
    _bind(hub, "google_workspace")
    before = oauth_hub.list_bindings("tenant-a")[0]
    assert before["token_version"] == 1 and before["updated_at"]
    # Same tenant + same account reauth updates in place.
    _bind(hub, "google_workspace")
    rows = oauth_hub.list_bindings("tenant-a")
    assert len(rows) == 1
    assert rows[0]["token_version"] == 2
    assert rows[0]["counts_as_connected"]
    # Cross-tenant rebind still refused, one code.
    with pytest.raises(oauth_hub.OAuthError) as e:
        _bind(hub, "google_workspace", tenant="tenant-b")
    assert e.value.code == "oauth_already_bound"
    # Paste fallback still never overwrites an OAuth binding.
    with pytest.raises(oauth_hub.OAuthError) as e:
        oauth_hub.paste_token("tenant-a", "google_workspace",
                              "sub-1", "short-token-123")
    assert e.value.code == "oauth_already_bound"


def test_b_c1_r3_per_provider_secret_required_utf16_alignments():
    import pathlib
    wf = pathlib.Path(".github/workflows/flutter-app.yml")
    if not wf.exists():
        wf = pathlib.Path("../.github/workflows/flutter-app.yml")
    text = wf.read_text(encoding="utf-8")
    # Both scan steps require each provider secret by name.
    assert text.count("connector secret not configured for") == 2
    assert text.count("explicit skip is a failure") == 2
    for name in ("google_workspace =", "gmail =", "youtube =",
                 "notion ="):
        assert text.count(name) >= 2, name
    # UTF16 scanned at offset 0 and offset 1 in both steps,
    # via the GetString index/count overload. A shifted
    # byte[] variable assigned through an if-expression
    # enumerates to $null in PowerShell for empty/small
    # files, and GetString($null) threw in build-windows;
    # pin the null-safe shape so it cannot regress.
    assert text.count(
        "GetString($cfgBytes, 1, $cfgBytes.Length - 1)") == 2
    assert text.count(
        "GetString($bytes, 1, $bytes.Length - 1)") == 2
    assert "GetString($cfgShifted)" not in text
    assert "GetString($shifted)" not in text
    assert "$cfgShifted = if" not in text
    assert "$shifted = if" not in text
    assert text.count("if ($null -eq $cfgBytes)") == 1
    assert text.count("if ($null -eq $bytes)") == 1
    assert text.count("[byte[]]::new(0)") == 2
    # gmail/youtube: own secret if configured, else shared
    # workspace connector secret (repo has no separate
    # gmail/youtube secret); both scan steps, both providers.
    assert text.count(
        "else { $env:GOOGLE_WORKSPACE_OAUTH_CLIENT_SECRET }") == 4


def test_b_c3_r3_consumed_scoped_no_cross_tenant_poison(hub):
    oauth_hub, state = hub
    # gmail consumes rt-1 (rotates away, still_current=0).
    state["scope"] = ("openid email "
                      "https://www.googleapis.com/auth/gmail.readonly")
    state["refresh"] = "rt-1"
    _bind(hub, "gmail")
    oauth_hub.refresh("tenant-a", "gmail", "sub-1")
    # Same token value under youtube scope is not replay.
    state["scope"] = (
        "openid email "
        "https://www.googleapis.com/auth/youtube.readonly")
    state["refresh"] = "rt-1"
    _bind(hub, "youtube")
    result = oauth_hub.refresh(
        "tenant-a", "youtube", "youtube-channel:chan-9")
    assert result["token_version"] == 2
    assert {r["provider"] for r in
            oauth_hub.list_bindings("tenant-a")} == {
                "gmail", "youtube"}


def test_b_c3_r3_consumed_legacy_pk_migrated(hub):
    oauth_hub, _ = hub
    from app import storage as db
    with db.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS oauth_refresh_consumed")
        conn.execute(
            "CREATE TABLE oauth_refresh_consumed ("
            "refresh_hash TEXT PRIMARY KEY, tenant_id TEXT, "
            "provider TEXT, account TEXT, created_at REAL, "
            "still_current INTEGER NOT NULL DEFAULT 0)")
        conn.execute(
            "INSERT INTO oauth_refresh_consumed VALUES "
            "(?,?,?,?,?,0)",
            (oauth_hub._hash("rt-old"), "tenant-a", "gmail",
             "sub-1", oauth_hub._now()))
    with db.connect() as conn:
        oauth_hub.ensure_schema(conn)
        pk = [r[1] for r in sorted(
            (r for r in conn.execute(
                "PRAGMA table_info(oauth_refresh_consumed)")
             if r[5]), key=lambda r: r[5])]
        rows = conn.execute(
            "SELECT tenant_id, provider, account FROM "
            "oauth_refresh_consumed").fetchall()
    assert pk == ["tenant_id", "provider", "account",
                  "refresh_hash"]
    assert [tuple(r) for r in rows] == [
        ("tenant-a", "gmail", "sub-1")]
