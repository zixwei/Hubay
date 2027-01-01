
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


