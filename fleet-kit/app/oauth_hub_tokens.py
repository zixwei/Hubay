# --- paste-token fallback ---------------------------------------------

def paste_token(tenant_id, provider, account, token,
                audit_hook=None):
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    if not isinstance(account, str) or not re.fullmatch(
            r"[A-Za-z0-9._@-]{1,128}", account or "") \
            or not token or len(token) < 8:
        raise OAuthError("oauth_paste_invalid", 400)
    _bind(tenant_id, provider, account,
          {"access_token": token, "refresh_token": "",
           "token_type": "Bearer", "scope": "readonly"},
          origin="paste", scope_policy="readonly",
          expires_at=_now() + PASTE_TTL_SECONDS,
          audit_hook=audit_hook)
    return {"provider": provider, "account": account,
            "scope_policy": "readonly",
            "expires_in": PASTE_TTL_SECONDS}


def advanced_credential(tenant_id, provider, account, credential,
                        audit_hook=None):
    """C5 long-term credential advanced fallback: Hub envelope
    only, never echoed, never presented as OAuth-connected."""
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    if not isinstance(account, str) or not re.fullmatch(
            r"[A-Za-z0-9._@-]{1,128}", account or "") \
            or not credential or len(credential) < 8:
        raise OAuthError("oauth_paste_invalid", 400)
    _bind(tenant_id, provider, account,
          {"access_token": credential, "refresh_token": "",
           "token_type": "Bearer", "scope": "readonly"},
          origin="advanced", scope_policy="readonly",
          expires_at=None, audit_hook=audit_hook)
    return {"provider": provider, "account": account,
            "connection_state": "advanced_credential",
            "counts_as_connected": False}


def get_token(tenant_id, provider, account, write=False):
    """Use-time enforcement: paste bindings are read-only and
    expire at read time, not by sweeper alone."""
    with db.connect() as conn:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT envelope, key_version, scope_policy, expires_at, "
            "origin "
            "FROM oauth_bindings WHERE tenant_id=? AND provider=? "
            "AND account=?", (tenant_id, provider, account)).fetchone()
        tomb = conn.execute(
            "SELECT 1 FROM oauth_tombstones WHERE tenant_id=? "
            "AND provider=? AND account=?",
            (tenant_id, provider, account)).fetchone()
    if row is None or tomb is not None:
        raise OAuthError("oauth_not_bound", 404)
    envelope, version, scope_policy, expires_at, origin = row
    if write and scope_policy == "readonly":
        raise OAuthError("oauth_readonly_scope", 403)
    if origin == "paste" and expires_at is not None \
            and expires_at <= _now():
        raise OAuthError("oauth_token_expired", 410)
    return _decrypt(tenant_id, provider, account, envelope, version)


def list_bindings(tenant_id):
    with db.connect() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT provider, account, origin, scope_policy, "
            "token_version, key_version, expires_at, refresh_status, "
            "updated_at "
            "FROM oauth_bindings WHERE tenant_id=? ORDER BY provider, "
            "account", (tenant_id,)).fetchall()
    # C5: paste/advanced fallback is never presented as an OAuth
    # connection and never counts as connected.
    states = {"oauth": "connected", "paste": "manual_token",
              "advanced": "advanced_credential"}
    return [{"provider": r[0], "account": r[1], "origin": r[2],
             "scope_policy": r[3], "token_version": r[4],
             "key_version": r[5], "expires_at": r[6],
             "refresh_status": r[7], "updated_at": r[8],
             "connection_state": states.get(r[2], r[2]),
             "counts_as_connected": r[2] == "oauth",
             # audit-s3: client renders a reauthorization entry
             # off this flag instead of guessing from status text.
             "needs_reauth": r[7] in ("needs_reauth", "lost")}
            for r in rows]


