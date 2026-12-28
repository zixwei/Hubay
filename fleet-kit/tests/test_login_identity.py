"""Login identity C1-C8 pins (docs/login-identity-design.md).

C8 matrix names are kept verbatim; blocker pins (desktop
challenge, cross-tenant approve, link/exchange tenant, legacy
cross-provider, exact redirect, wiring/audit, non-object types)
sit alongside them, plus route-level TestClient checks.
"""
import base64
import hashlib
import json
import time
import urllib.parse
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

SECRET = "login-secret-marker-xyz"
DELETE = object()
ISSUERS = {"google_identity": "https://accounts.google.com",
           "chatgpt": "https://auth.openai.com"}


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "hub.db"))
    from app import storage as db
    db.init_db()
    monkeypatch.setenv("OCTOPUS_LOGIN_TXN_KEY", _b64(b"k" * 32))
    for p in ("GOOGLE_IDENTITY", "CHATGPT"):
        monkeypatch.setenv(f"OCTOPUS_LOGIN_{p}_CLIENT_ID", f"{p.lower()}-cid")
        monkeypatch.setenv(f"OCTOPUS_LOGIN_{p}_CLIENT_SECRET", SECRET)
        monkeypatch.setenv(
            f"OCTOPUS_LOGIN_{p}_REDIRECT_URI",
            f"https://hub.example/auth/login/{p.lower()}/callback")
    monkeypatch.delenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL", raising=False)
    monkeypatch.delenv("OCTOPUS_MCP_EMERGENCY_STOP", raising=False)
    monkeypatch.setenv("OCTOPUS_ALLOWED_HOSTS", "hub.example")
    from app import login_identity as li
    li._jwks_cache.clear()
    return li


@pytest.fixture()
def desktop():
    key = ed25519.Ed25519PrivateKey.generate()
    pub = _b64(key.public_key().public_bytes_raw())
    return key, pub


def _sign(desktop, challenge):
    key, pub = desktop
    return pub, _b64(key.sign(challenge.encode()))


def _start(li, desktop, provider="google_identity", intent="login", **kw):
    tenant = kw.get("session_tenant") if intent == "link" \
        else kw.get("tenant_id")
    chal = li.issue_challenge("start", provider, intent,
                              tenant_id=tenant)["challenge"]
    pub, sig = _sign(desktop, chal)
    url, cookie = li.start(provider, intent, pub, chal, sig, **kw)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    return url, cookie, q


def _exchange(li, desktop, code, provider="google_identity",
              intent="login", **kw):
    chal = li.issue_challenge("exchange", provider, intent,
                              exchange_code=code)["challenge"]
    pub, sig = _sign(desktop, chal)
    return li.exchange(code, pub, chal, sig, **kw)


def _idp(claims_override=None, sub="sub-1", provider="google_identity",
         scope="openid email profile"):
    """RSA key + JWKS + transport returning signed id_token."""
    key = rsa.generate_private_key(65537, 2048)
    nums = key.public_key().public_numbers()
    jwks = {"keys": [{"kid": "k1", "kty": "RSA",
                      "n": _b64(nums.n.to_bytes(256, "big")),
                      "e": _b64(nums.e.to_bytes(3, "big"))}]}

    def transport(url, headers, form):
        claims = {"iss": ISSUERS[provider], "aud": f"{provider}-cid",
                  "sub": sub, "nonce": transport.nonce,
                  "exp": time.time() + 600, "iat": time.time(),
                  "email": "a@example.com", "email_verified": True,
                  "name": "A"}
        for k, v in (claims_override or {}).items():
            if v is DELETE:
                claims.pop(k, None)
            else:
                claims[k] = v
        head = _b64(json.dumps({"alg": "RS256", "kid": "k1"}).encode())
        pay = _b64(json.dumps(claims).encode())
        sig = key.sign(f"{head}.{pay}".encode(),
                       padding.PKCS1v15(), hashes.SHA256())
        transport.id_token = f"{head}.{pay}.{_b64(sig)}"
        return 200, {"id_token": transport.id_token,
                     "access_token": "access-marker",
                     "refresh_token": "refresh-marker", "scope": scope}
    transport.key = key
    return transport, jwks


def _callback(li, desktop, claims=None, sub="sub-1",
              provider="google_identity", intent="login", scope=None,
              **kw):
    _, cookie, q = _start(li, desktop, provider=provider,
                          intent=intent, **kw)
    transport, jwks = _idp(claims, sub, provider,
                           scope or "openid email profile")
    transport.nonce = q["nonce"][0]
    out = li.callback(provider, "code-marker", q["state"][0], cookie,
                      transport=transport, jwks=jwks)
    return out, q, cookie, transport, jwks


def _bindings():
    from app import storage as db
    with db.connect() as conn:
        return conn.execute(
            "SELECT account_ref_hash, provider, tenant_id, role, status, "
            "display_name, email_masked FROM login_identity_bindings "
            "ORDER BY tenant_id").fetchall()


def _ref():
    return _bindings()[0][0]


def _seed(ref, provider="google_identity", tenant=None, role=None,
          status="pending"):
    from app import storage as db
    now = time.time()
    with db.connect() as conn:
        from app import login_identity as li
        li.ensure_schema(conn)
        conn.execute(
            "INSERT INTO login_identity_bindings VALUES "
            "(?,?,?,?,?,?,?,?,?)",
            (ref, provider, tenant, role, status, "", "", now, now))


# --- C8 matrix -------------------------------------------------------

def test_login_state_replay_refused(env, desktop):
    out, q, cookie, transport, jwks = _callback(env, desktop)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks=jwks)


def test_login_nonce_replay_refused(env, desktop):
    _, cookie, q = _start(env, desktop)
    transport, jwks = _idp()
    transport.nonce = "nonce-from-another-txn"
    with pytest.raises(env.LoginError) as e:
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks=jwks)
    assert e.value.code == "id_token_nonce_mismatch"


def test_login_callback_without_cookie_refused(env, desktop):
    _, cookie, q = _start(env, desktop)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], "")
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0],
                     "wrong-cookie")


def test_login_exchange_replay_refused(env, desktop):
    out, *_ = _callback(env, desktop)
    _exchange(env, desktop, out["exchange_code"])
    with pytest.raises(env.LoginError):
        _exchange(env, desktop, out["exchange_code"])


def test_login_exchange_other_desktop_refused(env, desktop):
    out, *_ = _callback(env, desktop)
    other = ed25519.Ed25519PrivateKey.generate()
    other_desktop = (other, _b64(other.public_key().public_bytes_raw()))
    with pytest.raises(env.LoginError):
        _exchange(env, other_desktop, out["exchange_code"])


def test_login_csrf_and_fixation_refused(env, desktop):
    # Attacker-started txn cannot be completed without its cookie,
    # and attacker-chosen state/exchange values are never accepted.
    _, cookie, q = _start(env, desktop)
    transport, jwks = _idp()
    transport.nonce = q["nonce"][0]
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0],
                     "victim-browser-cookie", transport=transport,
                     jwks=jwks)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", "attacker-state",
                     cookie, transport=transport, jwks=jwks)
    with pytest.raises(env.LoginError):
        _exchange(env, desktop, "attacker-chosen-exchange")


def test_login_link_requires_session(env, desktop):
    with pytest.raises(env.LoginError):
        _start(env, desktop, intent="link")


@pytest.mark.parametrize("claims", [
    {"aud": ["google_identity-cid", "other"]},
    {"aud": ["other", "third"]},
    {"aud": "other"},
    {"aud": ["google_identity-cid", "other"], "azp": "other"},
    {"azp": "other"},
])
def test_id_token_aud_array_azp_refused(env, desktop, claims):
    with pytest.raises(env.LoginError):
        _callback(env, desktop, claims)


def test_id_token_expired_refused(env, desktop):
    with pytest.raises(env.LoginError):
        _callback(env, desktop, {"exp": time.time() - 3600})
    with pytest.raises(env.LoginError):
        _callback(env, desktop, {"iat": time.time() + 3600})


def test_id_token_bad_signature_refused(env, desktop):
    _, cookie, q = _start(env, desktop)
    transport, jwks = _idp()
    transport.nonce = q["nonce"][0]
    good = transport
    def tampered(url, headers, form):
        status, body = good(url, headers, form)
        head, pay, sig = body["id_token"].split(".")
        claims = json.loads(base64.urlsafe_b64decode(
            pay + "=" * (-len(pay) % 4)))
        claims["sub"] = "attacker"
        pay2 = _b64(json.dumps(claims).encode())
        return status, {**body, "id_token": f"{head}.{pay2}.{sig}"}
    with pytest.raises(env.LoginError) as e:
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=tampered, jwks=jwks)
    assert e.value.code == "id_token_bad_signature"
    assert _bindings() == []


def test_jwks_unknown_kid_fail_closed(env, desktop):
    _, cookie, q = _start(env, desktop)
    transport, jwks = _idp()
    transport.nonce = q["nonce"][0]
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks={"keys": []})


def test_unverified_email_no_association(env, desktop):
    out, *_ = _callback(env, desktop, sub="sub-owner")
    env.approve(_ref(), "tenant-a")
    out2, *_ = _callback(env, desktop, sub="sub-other", claims={
        "email": "a@example.com", "email_verified": False})
    rows = _bindings()
    assert len(rows) == 2
    pending = [r for r in rows if r[4] == "pending"]
    assert pending and pending[0][2] is None and pending[0][6] == ""
    res = _exchange(env, desktop, out2["exchange_code"])
    assert res["status"] == "pending" and res["session_token"] is None


def test_cross_tenant_same_sub_isolated(env, desktop):
    out, *_ = _callback(env, desktop)
    ref = _ref()
    env.approve(ref, "tenant-a")
    # Same sub links into tenant-b: separate pending row, a intact.
    out_b, *_ = _callback(env, desktop, intent="link",
                          session_tenant="tenant-b")
    rows = {r[2]: r for r in _bindings()}
    assert rows["tenant-a"][4] == "approved"
    assert rows["tenant-b"][4] == "pending"
    env.approve(ref, "tenant-b")
    env.unlink(ref, "tenant-a")
    rows = {r[2]: r for r in _bindings() if r[2]}
    assert rows["tenant-b"][4] == "approved"
    assert rows["tenant-b"][3] == "tenant_admin"


def test_identity_connector_callback_crosstalk_refused(env, desktop):
    from app import storage as db
    out, q, cookie, transport, jwks = _callback(env, desktop)
    with db.connect() as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "oauth_bindings" in tables:
            n = conn.execute(
                "SELECT COUNT(*) FROM oauth_bindings").fetchone()[0]
            assert n == 0
    # A connector-style state/code pair does not complete identity.
    _, cookie2, q2 = _start(env, desktop)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "connector-code",
                     "connector-state", cookie2, transport=transport,
                     jwks=jwks)


def test_login_unconfigured_start_refused(env, desktop, monkeypatch):
    monkeypatch.delenv("OCTOPUS_LOGIN_CHATGPT_CLIENT_ID")
    chal = env.issue_challenge("start", "chatgpt", "login")["challenge"]
    pub, sig = _sign(desktop, chal)
    with pytest.raises(env.LoginError) as e:
        env.start("chatgpt", "login", pub, chal, sig)
    assert e.value.code == "login_provider_unconfigured"
    assert e.value.status == 503


def test_unknown_sub_pending_no_tenant(env, desktop):
    out, *_ = _callback(env, desktop)
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["status"] == "pending" and res["session_token"] is None
    row = _bindings()[0]
    assert row[2] is None and row[3] is None and row[4] == "pending"


def test_email_match_does_not_grant_owner(env, desktop):
    _callback(env, desktop, sub="sub-owner")
    env.approve(_ref(), "tenant-a")
    out, *_ = _callback(env, desktop, sub="sub-new",
                        claims={"email": "a@example.com",
                                "email_verified": True})
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["status"] == "pending" and res["session_token"] is None


def _audit_dump():
    from app import storage as db
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT actor, action, target, detail FROM audit_log"
        ).fetchall()
    return json.dumps([list(r) for r in rows])


def test_login_logs_no_code_state_token_secret(env, desktop):
    out, q, cookie, transport, jwks = _callback(env, desktop)
    env.approve(_ref(), "tenant-a")
    res = _exchange(env, desktop, out["exchange_code"])
    dump = _audit_dump()
    for secret in (q["state"][0], q["nonce"][0], cookie, "code-marker",
                   transport.id_token, "access-marker",
                   "refresh-marker", SECRET, out["exchange_code"],
                   res["session_token"]):
        assert secret not in dump
    for action in ("login.start", "login.callback", "login.approve",
                   "login.exchange"):
        assert action in dump


def test_login_session_cannot_get_connector_token(env, desktop):
    out, *_ = _callback(env, desktop)
    env.approve(_ref(), "tenant-a")
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["session_token"]
    from app import oauth_hub
    with pytest.raises(oauth_hub.OAuthError):
        oauth_hub.get_token("tenant-a", "google", "a@example.com")
    client = _client(env)
    r = client.get("/oauth/bindings",
                   headers={"X-API-Key": res["session_token"]})
    assert r.status_code == 401


def test_connector_token_cannot_create_session(env, desktop,
                                               monkeypatch):
    monkeypatch.setenv("OCTOPUS_OAUTH_MASTER_KEYS",
                       json.dumps({"1": _b64(b"k" * 32)}))
    from app import oauth_hub
    oauth_hub.paste_token("tenant-a", "notion", "acct",
                          "connector-token-marker")
    with pytest.raises(env.LoginError):
        _exchange(env, desktop, "connector-token-marker")
    client = _client(env)
    r = client.post("/auth/session", headers={
        "X-API-Key": "connector-token-marker",
        "X-Octopus-CSRF": "bootstrap",
        "Origin": "https://hub.example", "Host": "hub.example"})
    assert r.status_code == 401


def test_agent_key_cannot_login_owner(env, desktop, monkeypatch):
    from app.identity.keyhash import hash_key_map
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(
        {"agent-key-marker": {"agent_id": "agent-a",
                              "tenant_id": "tenant-a"}})))
    out, *_ = _callback(env, desktop)
    client = _client(env)
    r = client.post("/auth/login/approve",
                    json={"account_ref_hash": _ref()},
                    headers={"X-API-Key": "agent-key-marker"})
    assert r.status_code == 403
    with pytest.raises(env.LoginError):
        _exchange(env, desktop, "agent-key-marker")


def test_login_tokens_never_persisted(env, desktop):
    out, q, cookie, transport, jwks = _callback(env, desktop)
    env.approve(_ref(), "tenant-a")
    res = _exchange(env, desktop, out["exchange_code"])
    from app import storage as db
    with db.connect() as conn:
        dump = ""
        for table in ("login_identity_bindings", "identity_login_txns",
                      "identity_exchange_codes",
                      "identity_desktop_challenges", "audit_log"):
            dump += json.dumps([list(r) for r in conn.execute(
                f"SELECT * FROM {table}").fetchall()], default=str)
    for secret in (transport.id_token, "access-marker",
                   "refresh-marker", SECRET, q["state"][0], cookie,
                   out["exchange_code"], res["session_token"]):
        assert secret not in dump


def test_login_secret_not_in_client_artifacts(env, desktop):
    url, cookie, q = _start(env, desktop)
    assert SECRET not in url
    root = Path(__file__).resolve().parents[2]
    for rel in ("flutter-app", "chrome-extension", "assets"):
        base = root / rel
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in (
                    ".json", ".dart", ".js", ".ts", ".html", ".yaml",
                    ".yml", ".plist", ".xml"):
                text = path.read_text(errors="ignore")
                assert "OCTOPUS_LOGIN" not in text, path
                assert SECRET not in text, path


def test_login_scope_ceiling(env, desktop):
    _, _, q = _start(env, desktop)
    assert set(q["scope"][0].split()) == {"openid", "email", "profile"}
    assert q["code_challenge_method"] == ["S256"]


def test_login_granted_superset_refused(env, desktop):
    with pytest.raises(env.LoginError) as e:
        _callback(env, desktop, scope="openid email profile drive")
    assert e.value.code == "login_granted_scope_superset"


def test_legacy_hash_rekey_conflict_pending(env, desktop, monkeypatch):
    monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                       str(time.time() + 3600))
    legacy = hashlib.sha256(b"sub-1").hexdigest()
    _seed(legacy, provider="google", tenant="tenant-a",
          role="tenant_admin", status="approved")
    ref = env.account_ref_hash(ISSUERS["google_identity"],
                               "google_identity-cid", "sub-1")
    _seed(ref, tenant=None, status="pending")
    out, *_ = _callback(env, desktop)
    rows = {r[0]: r for r in _bindings()}
    assert rows[legacy][4] == "approved"  # untouched, not merged
    assert rows[ref][4] == "pending"
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["status"] == "pending" and res["session_token"] is None


def test_unlink_revokes_sessions(env, desktop):
    out, *_ = _callback(env, desktop)
    ref = _ref()
    env.approve(ref, "tenant-a")
    res = _exchange(env, desktop, out["exchange_code"])
    from app import browser_sessions
    assert browser_sessions.validate_session(res["session_token"])
    env.unlink(ref, "tenant-a")
    assert browser_sessions.validate_session(
        res["session_token"], touch=False) is None


@pytest.mark.parametrize("uri", [
    "http://hub.example/auth/login/google_identity/callback",
    "https://127.0.0.1/auth/login/google_identity/callback",
    "https://[::1]/auth/login/google_identity/callback",
    "https://localhost/auth/login/google_identity/callback",
    "https://x.localhost/auth/login/google_identity/callback",
    "https://user@hub.example/auth/login/google_identity/callback",
    "https://user:pw@hub.example/auth/login/google_identity/callback",
    "https://hub.example/auth/login/google_identity/callback#frag",
    "https://hub.example/auth/login/google_identity/callback?x=1",
    "https://hub.example:8443/auth/login/google_identity/callback",
    "https://hub.example/auth/login/google_identity/callback/",
    "https://hub.example/auth/login/chatgpt/callback",
    "https://hub.example/oauth/google/callback",
    "https://hub.example.evil.sslip.io/auth/login/google_identity/callback",
    "https://hub.example/auth/login/google_identity/callback/extra",
])
def test_login_redirect_mismatch_refused(env, monkeypatch, uri):
    monkeypatch.setenv("OCTOPUS_LOGIN_GOOGLE_IDENTITY_REDIRECT_URI", uri)
    with pytest.raises(env.LoginError) as e:
        env.provider_config("google_identity")
    assert e.value.status == 503
    # The exact registered form (incl. explicit 443) still passes.
    monkeypatch.setenv(
        "OCTOPUS_LOGIN_GOOGLE_IDENTITY_REDIRECT_URI",
        "https://hub.example:443/auth/login/google_identity/callback")
    assert env.provider_config("google_identity")["redirect_uri"]


def test_account_ref_hash_separates_client(env):
    a = env.account_ref_hash("https://accounts.google.com", "c1", "s")
    b = env.account_ref_hash("https://accounts.google.com", "c2", "s")
    assert a != b


# --- B-DESKTOP-CHALLENGE --------------------------------------------

def test_desktop_challenge_replay_expired_cross_refused(env, desktop):
    chal = env.issue_challenge("start", "google_identity", "login")
    assert chal["expires_at"] - time.time() <= 120
    pub, sig = _sign(desktop, chal["challenge"])
    env.start("google_identity", "login", pub, chal["challenge"], sig)
    with pytest.raises(env.LoginError):  # replay
        env.start("google_identity", "login", pub, chal["challenge"], sig)
    # Expired
    old = env.issue_challenge("start", "google_identity", "login",
                              now=time.time() - 121)["challenge"]
    pub, sig = _sign(desktop, old)
    with pytest.raises(env.LoginError):
        env.start("google_identity", "login", pub, old, sig)
    # Cross-purpose: exchange challenge cannot start
    cross = env.issue_challenge("exchange", "google_identity", "login",
                                exchange_code="x")["challenge"]
    pub, sig = _sign(desktop, cross)
    with pytest.raises(env.LoginError):
        env.start("google_identity", "login", pub, cross, sig)
    # Cross-provider / cross-intent / cross-tenant
    for kwargs, start_kw in [
            ({"provider": "chatgpt"}, {}),
            ({"intent": "link", "tenant_id": "tenant-a"},
             {"tenant_id": "tenant-a"}),
            ({"tenant_id": "tenant-a"}, {"tenant_id": "tenant-b"})]:
        issue_kw = {"purpose": "start", "provider": "google_identity",
                    "intent": "login"}
        issue_kw.update(kwargs)
        c = env.issue_challenge(**issue_kw)["challenge"]
        pub, sig = _sign(desktop, c)
        call = {"provider": "google_identity", "intent": "login"}
        call.update(start_kw)
        if kwargs.get("provider"):
            pass  # challenge issued for chatgpt, start google
        with pytest.raises(env.LoginError):
            env.start(call["provider"], call["intent"], pub, c, sig,
                      tenant_id=start_kw.get("tenant_id"),
                      session_tenant=start_kw.get("session_tenant"))
    # Never-issued challenge (desktop-chosen) refused
    pub, sig = _sign(desktop, "desktop-chosen")
    with pytest.raises(env.LoginError):
        env.start("google_identity", "login", pub, "desktop-chosen", sig)


def test_exchange_challenge_bound_to_code(env, desktop):
    out, *_ = _callback(env, desktop)
    out2, *_ = _callback(env, desktop, sub="sub-2")
    chal = env.issue_challenge(
        "exchange", "google_identity", "login",
        exchange_code=out2["exchange_code"])["challenge"]
    pub, sig = _sign(desktop, chal)
    with pytest.raises(env.LoginError):
        env.exchange(out["exchange_code"], pub, chal, sig)
    # Start-purpose challenge cannot exchange either.
    chal2 = env.issue_challenge("start", "google_identity",
                                "login")["challenge"]
    pub, sig = _sign(desktop, chal2)
    with pytest.raises(env.LoginError):
        env.exchange(out["exchange_code"], pub, chal2, sig)


# --- B-APPROVE-CROSS-TENANT ------------------------------------------

def test_approve_cross_tenant_and_bad_role_refused(env, desktop):
    _seed("ref-b", tenant="tenant-b", status="pending")
    with pytest.raises(env.LoginError) as e:
        env.approve("ref-b", "tenant-a")
    assert e.value.status == 403
    _seed("ref-null", tenant=None, status="pending")
    for role in ("owner", "admin", "", "tenant_owner", "tenant_member"):
        with pytest.raises(env.LoginError):
            env.approve("ref-null", "tenant-a", role=role)
    env.approve("ref-null", "tenant-a", role="tenant_admin")
    rows = {r[0]: r for r in _bindings()}
    assert rows["ref-null"][2:] == ("tenant-a", "tenant_admin",
                                    "approved", "", "")
    assert rows["ref-b"][4] == "pending"


def test_list_pending_tenant_isolation(env):
    _seed("ref-null", tenant=None)
    _seed("ref-a", tenant="tenant-a")
    _seed("ref-b", tenant="tenant-b")
    _seed("ref-approved", tenant="tenant-a", role="tenant_admin",
          status="approved")
    got = {p["account_ref_hash"] for p in env.list_pending("tenant-a")}
    assert got == {"ref-null", "ref-a"}


# --- B-LINK-EXCHANGE-TENANT ------------------------------------------

def test_link_exchange_no_session_linked_pending(env, desktop):
    out, *_ = _callback(env, desktop)
    ref = _ref()
    env.approve(ref, "tenant-a")
    out_b, *_ = _callback(env, desktop, intent="link",
                          session_tenant="tenant-b")
    res = _exchange(env, desktop, out_b["exchange_code"], intent="link")
    assert res["status"] == "pending" and res["session_token"] is None
    env.approve(ref, "tenant-b")
    out_b2, *_ = _callback(env, desktop, intent="link",
                           session_tenant="tenant-b")
    res = _exchange(env, desktop, out_b2["exchange_code"], intent="link")
    assert res["status"] == "linked" and res["session_token"] is None


def test_login_exchange_ambiguous_pin_and_role_null(env, desktop):
    out, *_ = _callback(env, desktop)
    ref = _ref()
    env.approve(ref, "tenant-a")
    _seed(ref, tenant="tenant-b", role="tenant_admin",
          status="approved")
    # No tenant pin + approved in two tenants -> ambiguous refuse.
    out2, *_ = _callback(env, desktop)
    with pytest.raises(env.LoginError) as e:
        _exchange(env, desktop, out2["exchange_code"])
    assert e.value.code == "login_exchange_ambiguous_tenant"
    # Pin selects that tenant.
    out3, *_ = _callback(env, desktop, tenant_id="tenant-b")
    res = _exchange(env, desktop, out3["exchange_code"])
    assert res["tenant_id"] == "tenant-b"
    assert res["role"] == "tenant_admin" and res["session_token"]
    # Role NULL refuses, never defaults to admin.
    from app import storage as db
    with db.connect() as conn:
        conn.execute("UPDATE login_identity_bindings SET role=NULL "
                     "WHERE account_ref_hash=? AND tenant_id='tenant-a'",
                     (ref,))
    out4, *_ = _callback(env, desktop, tenant_id="tenant-a")
    with pytest.raises(env.LoginError) as e:
        _exchange(env, desktop, out4["exchange_code"])
    assert e.value.code == "identity_role_missing"
    # Pre-existing approved tenant_member row mints no session.
    with db.connect() as conn:
        conn.execute("UPDATE login_identity_bindings "
                     "SET role='tenant_member' "
                     "WHERE account_ref_hash=? AND tenant_id='tenant-a'",
                     (ref,))
    out5, *_ = _callback(env, desktop, tenant_id="tenant-a")
    with pytest.raises(env.LoginError) as e:
        _exchange(env, desktop, out5["exchange_code"])
    assert e.value.code == "identity_role_missing"


# --- B-LEGACY-CROSS-PROVIDER ------------------------------------------

def _legacy_seed(sub="sub-1", tenant="tenant-a"):
    legacy = hashlib.sha256(sub.encode()).hexdigest()
    _seed(legacy, provider="google", tenant=tenant,
          role="tenant_admin", status="approved")
    return legacy


def test_legacy_rekey_google_single_row_preserves(env, desktop,
                                                  monkeypatch):
    monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                       str(time.time() + 3600))
    legacy = _legacy_seed()
    out, *_ = _callback(env, desktop)
    rows = _bindings()
    assert len(rows) == 1 and rows[0][0] != legacy
    assert rows[0][2:5] == ("tenant-a", "tenant_admin", "approved")
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["status"] == "approved" and res["session_token"]
    assert "login.rekey" in _audit_dump()


def test_legacy_chatgpt_same_sub_cannot_claim(env, desktop, monkeypatch):
    monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                       str(time.time() + 3600))
    legacy = _legacy_seed()
    out, *_ = _callback(env, desktop, provider="chatgpt")
    rows = {r[0]: r for r in _bindings()}
    assert rows[legacy][4] == "approved" and rows[legacy][2] == "tenant-a"
    res = _exchange(env, desktop, out["exchange_code"],
                    provider="chatgpt")
    assert res["status"] == "pending" and res["session_token"] is None


@pytest.mark.parametrize("setup", ["window_closed", "window_unset",
                                   "tombstone", "multi_row"])
def test_legacy_rekey_refused_variants(env, desktop, monkeypatch, setup):
    legacy = _legacy_seed()
    if setup == "window_closed":
        monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                           str(time.time() - 10))
    elif setup == "tombstone":
        monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                           str(time.time() + 3600))
        from app import storage as db
        with db.connect() as conn:
            env.ensure_schema(conn)
            conn.execute(
                "INSERT INTO identity_legacy_tombstones VALUES (?,?,?)",
                (legacy, "some-ref", time.time()))
    elif setup == "multi_row":
        monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                           str(time.time() + 3600))
        _seed(legacy, provider="google", tenant="tenant-b",
              role="tenant_member", status="approved")
    out, *_ = _callback(env, desktop)
    res = _exchange(env, desktop, out["exchange_code"])
    assert res["status"] == "pending" and res["session_token"] is None
    rows = [r for r in _bindings() if r[0] == legacy]
    assert rows and all(r[4] == "approved" for r in rows)


# --- B-NONOBJECT-500 ---------------------------------------------------

def test_nonobject_field_types_refused_400(env, desktop):
    pub, sig = _sign(desktop, "c")
    bad_calls = [
        lambda: env.start("google_identity", ["login"], pub, "c", sig),
        lambda: env.start("google_identity", "login", ["x"], "c", sig),
        lambda: env.start("google_identity", "login", pub, {"c": 1}, sig),
        lambda: env.start("google_identity", "login", pub, "c", 123),
        lambda: env.start("google_identity", "login", pub, "c", sig,
                          tenant_id={"t": 1}),
        lambda: env.start(123, "login", pub, "c", sig),
        lambda: env.exchange(["code"], pub, "c", sig),
        lambda: env.exchange("code", pub, None, sig),
        lambda: env.callback("google_identity", 123, "s", "cookie"),
        lambda: env.callback("google_identity", "c", {"s": 1}, "cookie"),
        lambda: env.callback("google_identity", "c", "s", ["cookie"]),
        lambda: env.approve({"ref": 1}, "tenant-a"),
        lambda: env.approve("ref", "tenant-a", role=["tenant_admin"]),
        lambda: env.issue_challenge(["start"], "google_identity",
                                    "login"),
        lambda: env.issue_challenge("start", "google_identity",
                                    "login", tenant_id=123),
        lambda: env.issue_challenge("exchange", "google_identity",
                                    "login", exchange_code=123),
        lambda: env.unlink(["ref"], "tenant-a"),
    ]
    for call in bad_calls:
        with pytest.raises(env.LoginError) as e:
            call()
        assert e.value.status == 400, e.value.code


@pytest.mark.parametrize("claims", [
    {"exp": "soon"}, {"exp": True}, {"exp": DELETE},
    {"iat": "now"}, {"iat": DELETE}, {"nbf": "later"},
    {"aud": ["google_identity-cid", 123]}, {"aud": 123},
    {"azp": 123}, {"sub": 123}, {"nonce": 123},
    {"iss": 123},
])
def test_id_token_claim_type_variants_refused(env, desktop, claims):
    with pytest.raises(env.LoginError):
        _callback(env, desktop, claims)


def test_id_token_display_claim_types_ignored(env, desktop):
    out, *_ = _callback(env, desktop, claims={
        "name": 123, "email": {"x": 1}, "email_verified": "true"})
    row = _bindings()[0]
    assert row[5] == "" and row[6] == "" and row[4] == "pending"


def _raw_token(header, claims, key):
    head = _b64(json.dumps(header).encode())
    pay = _b64(json.dumps(claims).encode())
    sig = key.sign(f"{head}.{pay}".encode(),
                   padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{pay}.{_b64(sig)}"


def test_id_token_header_and_jwk_variants_refused(env, desktop):
    transport, jwks = _idp()
    key = transport.key
    cfg = env.provider_config("google_identity")
    claims = {"iss": ISSUERS["google_identity"],
              "aud": "google_identity-cid", "sub": "s", "nonce": "n",
              "exp": time.time() + 600, "iat": time.time()}
    good = _raw_token({"alg": "RS256", "kid": "k1"}, claims, key)
    assert env.verify_id_token(good, cfg, "n", jwks=jwks)["sub"] == "s"
    for header, payload in [
            (["not", "dict"], claims),
            ({"alg": "RS256", "kid": "k1"}, ["not", "dict"]),
            ({"alg": "none", "kid": "k1"}, claims),
            ({"alg": "HS256", "kid": "k1"}, claims),
            ({"alg": "RS256", "kid": 123}, claims)]:
        with pytest.raises(env.LoginError):
            env.verify_id_token(_raw_token(header, payload, key),
                                cfg, "n", jwks=jwks)
    base = dict(jwks["keys"][0])
    small = rsa.generate_private_key(65537, 1024)
    sn = small.public_key().public_numbers()
    for jwk in [{**base, "kty": "EC"}, {**base, "use": "enc"},
                {**base, "n": 123}, {**base, "e": None},
                {**base, "n": _b64(sn.n.to_bytes(128, "big"))},
                "not-a-dict"]:
        with pytest.raises(env.LoginError):
            env.verify_id_token(good, cfg, "n", jwks={"keys": [jwk]})
    for bad_jwks in [{"keys": "nope"}, ["nope"], {"nope": []}]:
        with pytest.raises(env.LoginError):
            env.verify_id_token(good, cfg, "n", jwks=bad_jwks)


def test_jwks_cache_ttl(env, monkeypatch):
    transport, jwks = _idp()
    cfg = env.provider_config("google_identity")
    now = time.time()
    claims = {"iss": ISSUERS["google_identity"],
              "aud": "google_identity-cid", "sub": "s", "nonce": "n",
              "exp": now + 10000, "iat": now}
    token = _raw_token({"alg": "RS256", "kid": "k1"}, claims,
                       transport.key)
    calls = []
    monkeypatch.setattr(env, "_fetch_jwks",
                        lambda url: calls.append(url) or jwks)
    env.verify_id_token(token, cfg, "n", now=now)
    env.verify_id_token(token, cfg, "n", now=now + 60)
    assert len(calls) == 1
    env.verify_id_token(token, cfg, "n",
                        now=now + env.JWKS_CACHE_TTL_SECONDS + 1)
    assert len(calls) == 2


# --- Route level -------------------------------------------------------

def _client(env):
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, base_url="https://hub.example")


def _owner_headers(tenant="tenant-a", role="tenant_admin"):
    from app import browser_sessions
    token, csrf, _ = browser_sessions.create_session(tenant, role=role)
    return {"Cookie": f"__Host-octopus_session={token}",
            "X-Octopus-CSRF": csrf,
            "Origin": "https://hub.example", "Host": "hub.example"}


def _assert_headers(resp):
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["referrer-policy"] == "no-referrer"


def test_route_providers_challenge_start_headers(env, desktop):
    client = _client(env)
    r = client.get("/auth/login/providers")
    assert r.status_code == 200
    _assert_headers(r)
    assert {p["provider"] for p in r.json()["providers"]} == {
        "google_identity", "chatgpt"}
    r = client.post("/auth/login/challenge", json={
        "purpose": "start", "provider": "google_identity",
        "intent": "login"})
    assert r.status_code == 200
    _assert_headers(r)
    chal = r.json()["challenge"]
    pub, sig = _sign(desktop, chal)
    r = client.post("/auth/login/google_identity/start", json={
        "intent": "login", "desktop_pubkey": pub, "challenge": chal,
        "signature": sig})
    assert r.status_code == 200, r.text
    _assert_headers(r)
    assert "authorize_url" in r.json()
    assert env.COOKIE_NAME in r.headers["set-cookie"]


def test_route_start_unconfigured_503_headers(env, desktop, monkeypatch):
    monkeypatch.delenv("OCTOPUS_LOGIN_CHATGPT_CLIENT_ID")
    client = _client(env)
    r = client.post("/auth/login/challenge", json={
        "purpose": "start", "provider": "chatgpt", "intent": "login"})
    chal = r.json()["challenge"]
    pub, sig = _sign(desktop, chal)
    r = client.post("/auth/login/chatgpt/start", json={
        "intent": "login", "desktop_pubkey": pub, "challenge": chal,
        "signature": sig})
    assert r.status_code == 503
    assert r.json()["detail"] == "login_provider_unconfigured"
    _assert_headers(r)
    assert "set-cookie" not in r.headers


def test_route_approve_pending_owner_only(env, desktop):
    out, *_ = _callback(env, desktop)
    ref = _ref()
    client = _client(env)
    # No session / member session: 403 with headers.
    r = client.post("/auth/login/approve",
                    json={"account_ref_hash": ref})
    assert r.status_code == 403
    _assert_headers(r)
    r = client.get("/auth/login/pending")
    assert r.status_code == 403
    _assert_headers(r)
    member = _owner_headers(role="tenant_member")
    r = client.get("/auth/login/pending", headers=member)
    assert r.status_code == 403
    r = client.post("/auth/login/approve",
                    json={"account_ref_hash": ref}, headers=member)
    assert r.status_code == 403
    # Owner of tenant-b sees the unassigned pending; owner of
    # tenant-a approves it; then it leaves both lists.
    owner_b = _owner_headers(tenant="tenant-b")
    r = client.get("/auth/login/pending", headers=owner_b)
    assert r.status_code == 200
    _assert_headers(r)
    assert [p["account_ref_hash"] for p in r.json()["pending"]] == [ref]
    assert r.json()["pending"][0]["email_masked"] == "a***@example.com"
    # Member session is not admin-equivalent on tenant routes.
    r = client.post("/agents", json={"name": "x"}, headers=member)
    assert r.status_code == 403
    owner_a = _owner_headers(tenant="tenant-a")
    # tenant_member is not grantable until member authz exists.
    r = client.post("/auth/login/approve",
                    json={"account_ref_hash": ref,
                          "role": "tenant_member"}, headers=owner_a)
    assert r.status_code == 400, r.text
    r = client.post("/auth/login/approve",
                    json={"account_ref_hash": ref,
                          "role": "tenant_admin"}, headers=owner_a)
    assert r.status_code == 200, r.text
    _assert_headers(r)
    r = client.get("/auth/login/pending", headers=owner_b)
    assert r.json()["pending"] == []


def test_route_callback_clears_cookie_and_headers(env):
    client = _client(env)
    r = client.get("/auth/login/google_identity/callback",
                   params={"code": "x", "state": "y"},
                   headers={"Cookie": f"{env.COOKIE_NAME}=bogus"})
    assert r.status_code in (400, 403)
    _assert_headers(r)
    assert "Max-Age=0" in r.headers["set-cookie"]


def test_route_nonobject_body_400_headers(env):
    client = _client(env)
    for path, payload in [
            ("/auth/login/exchange", ["not", "object"]),
            ("/auth/login/exchange", {"exchange_code": 123,
                                      "desktop_pubkey": "x",
                                      "challenge": "c",
                                      "signature": "s"}),
            ("/auth/login/challenge", "nope"),
            ("/auth/login/google_identity/start",
             {"intent": ["login"]})]:
        r = client.post(path, json=payload)
        assert r.status_code == 400, (path, r.text)
        _assert_headers(r)


def test_route_stale_session_login_ok_link_refused(env, desktop):
    client = _client(env)
    stale = {"Cookie": "__Host-octopus_session=stale-token-value"}
    r = client.post("/auth/login/challenge", json={
        "purpose": "start", "provider": "google_identity",
        "intent": "login"}, headers=stale)
    assert r.status_code == 200, r.text
    chal = r.json()["challenge"]
    pub, sig = _sign(desktop, chal)
    r = client.post("/auth/login/google_identity/start", json={
        "intent": "login", "desktop_pubkey": pub, "challenge": chal,
        "signature": sig}, headers=stale)
    assert r.status_code == 200, r.text
    r = client.post("/auth/login/challenge", json={
        "purpose": "start", "provider": "google_identity",
        "intent": "link"}, headers=stale)
    assert r.status_code == 403
    _assert_headers(r)
    r = client.post("/auth/login/google_identity/start", json={
        "intent": "link", "desktop_pubkey": pub, "challenge": chal,
        "signature": sig}, headers=stale)
    assert r.status_code == 403
    _assert_headers(r)


def test_route_emergency_stop_refuses_mints(env, desktop, monkeypatch):
    monkeypatch.setenv("OCTOPUS_MCP_EMERGENCY_STOP", "1")
    client = _client(env)
    pub, sig = _sign(desktop, "c")
    for method, path, payload in [
            ("POST", "/auth/login/challenge",
             {"purpose": "start", "provider": "google_identity",
              "intent": "login"}),
            ("POST", "/auth/login/google_identity/start",
             {"intent": "login", "desktop_pubkey": pub,
              "challenge": "c", "signature": sig}),
            ("POST", "/auth/login/exchange",
             {"exchange_code": "x", "desktop_pubkey": pub,
              "challenge": "c", "signature": sig}),
            ("POST", "/auth/login/approve",
             {"account_ref_hash": "ref"}),
            ("GET", "/auth/login/google_identity/callback", None)]:
        r = client.request(method, path, json=payload)
        assert r.status_code == 403, (path, r.text)
        _assert_headers(r)
    r = client.get("/auth/login/providers")
    assert r.status_code == 200


def test_legacy_rekey_link_other_tenant_pending(env, desktop,
                                                monkeypatch):
    monkeypatch.setenv("OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL",
                       str(time.time() + 3600))
    _legacy_seed(tenant="tenant-a")
    out, *_ = _callback(env, desktop, intent="link",
                        session_tenant="tenant-b")
    rows = {r[2]: r for r in _bindings()}
    assert rows["tenant-a"][4] == "approved"
    assert rows["tenant-b"][4] == "pending"
    res = _exchange(env, desktop, out["exchange_code"], intent="link")
    assert res["status"] == "pending" and res["session_token"] is None


def test_exchange_challenge_tenant_not_pinned(env, desktop):
    out, *_ = _callback(env, desktop)
    chal = env.issue_challenge(
        "exchange", "google_identity", "login", tenant_id="tenant-x",
        exchange_code=out["exchange_code"])["challenge"]
    pub, sig = _sign(desktop, chal)
    res = env.exchange(out["exchange_code"], pub, chal, sig)
    assert res["status"] == "pending"
