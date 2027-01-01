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
