# --- start / callback ------------------------------------------------

_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")


def start(tenant_id, provider, redirect_uri=None, audit_hook=None):
    """Mint state; returns (authorize_url, session_cookie_value).

    Audit-before-commit (same rule as _bind): the audit hook runs
    after validation but before the state row is inserted, so an
    audit failure mints nothing (503 oauth_audit_failed, zero state
    rows). The converse phantom (audit landed, insert then fails)
    over-reports an attempt, never under-reports an effect.
    """
    cfg = provider_config(provider)
    if not cfg["client_id"] or not cfg["client_secret"] \
            or not cfg["redirect_uri"]:
        raise OAuthError("oauth_not_configured", 503)
    if redirect_uri is not None and not isinstance(redirect_uri, str):
        raise OAuthError("oauth_redirect_mismatch", 400)
    if redirect_uri is not None and redirect_uri != cfg["redirect_uri"]:
        raise OAuthError("oauth_redirect_mismatch", 400)
    state = _b64url(secrets.token_bytes(32))
    session = _b64url(secrets.token_bytes(32))
    verifier = _b64url(secrets.token_bytes(48))[:64]
    assert _VERIFIER_RE.match(verifier)
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    # Verifier at rest is envelope-encrypted under a state-scoped
    # AAD; only its hash is in the clear column.
    enc, version = _encrypt(tenant_id, provider, "state-verifier",
                            {"verifier": verifier})
    now = _now()
    if audit_hook is not None:
        try:
            audit_hook(tenant_id, provider, "")
        except Exception:
            raise OAuthError("oauth_audit_failed", 503)
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute(
            "INSERT INTO oauth_states VALUES (?,?,?,?,?,?,?,?,?,?,0)",
            (_hash(state), tenant_id, _hash(session), provider,
             cfg["redirect_uri"], _hash(verifier), enc, version,
             now, now + STATE_TTL_SECONDS))
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "state": state,
    }
    if provider != "notion":
        # Google family: PKCE S256 (C2). Notion has no PKCE;
        # state + Hub-side secret exchange only, never claimed.
        params["code_challenge"] = challenge
        params["code_challenge_method"] = "S256"
    if cfg["scope"]:
        params["scope"] = cfg["scope"]
    if provider == "notion":
        params["owner"] = "user"
    if provider in GOOGLE_FAMILY:
        params["access_type"] = "offline"
        params["prompt"] = "consent"
    url = cfg["auth_url"] + "?" + urllib.parse.urlencode(params)
    return url, session


def callback(provider, code, state, session_cookie, admin_check,
             audit_hook=None):
    """Consume state atomically, exchange, bind. admin_check is
    called fresh here (role recheck), never cached from start."""
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    if not code or not state or not session_cookie:
        raise OAuthError("oauth_state_invalid", 400)
    now = _now()
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT tenant_id, session_hash, redirect_uri, "
            "verifier_hash, verifier_enc, key_version, expires_at, "
            "consumed FROM oauth_states WHERE state_hash=?",
            (_hash(state),)).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_state_invalid", 400)
        (tenant_id, session_hash, redirect_uri, verifier_hash,
         verifier_enc, key_version, expires_at, consumed) = row
        if consumed or expires_at <= now \
                or session_hash != _hash(session_cookie):
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_state_invalid", 400)
        cur = conn.execute(
            "UPDATE oauth_states SET consumed=1 WHERE state_hash=? "
            "AND consumed=0 AND expires_at>?",
            (_hash(state), now))
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_state_invalid", 400)
        conn.execute("COMMIT")
    # Role recheck at callback time, fresh assertion.
    if not admin_check(tenant_id):
        raise OAuthError("oauth_admin_required", 403)
    verifier = _decrypt(tenant_id, provider, "state-verifier",
                        verifier_enc, key_version)["verifier"]
    if _hash(verifier) != verifier_hash:
        raise OAuthError("oauth_state_invalid", 400)
    cfg = provider_config(provider)
    form = {"grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri}
    if provider != "notion":
        form["code_verifier"] = verifier
    body = _exchange(provider, cfg, form)
    _check_granted_scope(provider, body)
    account = _resolve_account(provider, body)
    if not account:
        raise OAuthError("oauth_account_unresolved", 502)
    payload = {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token", ""),
        "token_type": body.get("token_type", "Bearer"),
        "scope": body.get("scope", ""),
    }
    expires_in = body.get("expires_in")
    _bind(tenant_id, provider, account, payload, origin="oauth",
          scope_policy="connector",
          expires_at=(_now() + float(expires_in)
                      if isinstance(expires_in, (int, float))
                      else None),
          audit_hook=audit_hook)
    return {"tenant_id": tenant_id, "provider": provider,
            "account": account}


def _bind(tenant_id, provider, account, payload, origin,
          scope_policy, expires_at, audit_hook=None):
    envelope, version = _encrypt(tenant_id, provider, account, payload)
    now = _now()

    def _refused(existing):
        # Cross-tenant rebind always refuses (one code, the
        # other tenant never named). A fallback credential
        # never overwrites an existing binding. Same-tenant
        # OAuth reauthorization (B-WIRE r3) updates the row
        # and bumps token_version/updated_at so the client
        # poll can see the change instead of timing out.
        return existing is not None and (
            existing[0] != tenant_id or origin != "oauth")

    if audit_hook is not None:
        # Audit before the binding commits (its own connection, so
        # it must not run inside our BEGIN IMMEDIATE write lock).
        # Pre-check existence first so an already-bound refusal
        # does not emit a bind audit; the insert transaction
        # rechecks under the write lock.
        with db.connect() as conn:
            ensure_schema(conn)
            existing = conn.execute(
                "SELECT tenant_id FROM oauth_bindings "
                "WHERE provider=? AND account=?",
                (provider, account)).fetchone()
        if _refused(existing):
            raise OAuthError("oauth_already_bound", 409)
        try:
            audit_hook(tenant_id, provider, account)
        except Exception:
            raise OAuthError("oauth_audit_failed", 503)
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT tenant_id FROM oauth_bindings "
            "WHERE provider=? AND account=?",
            (provider, account)).fetchone()
        if _refused(existing):
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_already_bound", 409)
        if existing is not None:
            conn.execute(
                "UPDATE oauth_bindings SET envelope=?, "
                "key_version=?, origin=?, scope_policy=?, "
                "expires_at=?, refresh_status='idle', "
                "refresh_lease_until=0, refresh_attempt=NULL, "
                "token_version=token_version+1, updated_at=? "
                "WHERE tenant_id=? AND provider=? AND account=?",
                (envelope, version, origin, scope_policy,
                 expires_at, now, tenant_id, provider, account))
        else:
            conn.execute(
                "INSERT INTO oauth_bindings (tenant_id, provider, "
                "account, token_version, envelope, key_version, "
                "origin, scope_policy, expires_at, created_at, "
                "updated_at) VALUES (?,?,?,1,?,?,?,?,?,?,?)",
                (tenant_id, provider, account, envelope, version,
                 origin, scope_policy, expires_at, now, now))
        conn.execute(
            "DELETE FROM oauth_tombstones WHERE tenant_id=? "
            "AND provider=? AND account=?",
            (tenant_id, provider, account))
        conn.execute("COMMIT")


