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

