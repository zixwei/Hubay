# --- audit-s3 third-party missing operations ---------------------------

def secret_switch_status(provider, now=None):
    """Switch state for the admin UI (audit-s3 #7): window and
    rollback state only. Secret values and their hashes are
    never returned, so the status read cannot leak either."""
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    now = _now() if now is None else now
    row = _switch_row(provider)
    if row is None:
        return {"provider": provider, "switch_active": False,
                "window_started_at": None, "window_ends_at": None,
                "rolled_back": False, "rolled_back_at": None,
                "rollback_allowed": False}
    started, _old_hash, _new_hash, rolled_back_at = row
    return {"provider": provider,
            "switch_active": rollback_allowed(started, now),
            "window_started_at": started,
            "window_ends_at": started + SWITCH_WINDOW_SECONDS,
            "rolled_back": rolled_back_at is not None,
            "rolled_back_at": rolled_back_at,
            "rollback_allowed": rolled_back_at is None
            and rollback_allowed(started, now)}


def get_token_for_agent(tenant_id, provider, account, write=False,
                        audit_hook=None, refresh_audit_hook=None,
                        replay_audit_hook=None):
    """Consumer read for agents (audit-s3 #8).

    The refresh token never leaves the Hub: only the access
    token is returned, with use-time enforcement identical to
    get_token (paste read-only + 24h expiry) plus the states
    get_token alone cannot express: needs_reauth/lost refuse
    with 409 oauth_reauth_required (never replay, never hand
    out a dead token), and an expired OAuth access token is
    refreshed single-flight Hub-side before handing out.
    Audit runs before release; an audit failure releases
    nothing (503 oauth_audit_failed).
    """
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    if not isinstance(account, str) or not account:
        raise OAuthError("oauth_not_bound", 404)
    if not isinstance(write, bool):
        raise OAuthError("oauth_token_request_invalid", 400)
    for attempt in (0, 1):
        with db.connect() as conn:
            ensure_schema(conn)
            row = conn.execute(
                "SELECT origin, scope_policy, expires_at, "
                "refresh_status FROM oauth_bindings "
                "WHERE tenant_id=? AND provider=? AND account=?",
                (tenant_id, provider, account)).fetchone()
            tomb = conn.execute(
                "SELECT 1 FROM oauth_tombstones WHERE tenant_id=? "
                "AND provider=? AND account=?",
                (tenant_id, provider, account)).fetchone()
        if row is None or tomb is not None:
            raise OAuthError("oauth_not_bound", 404)
        origin, scope_policy, expires_at, refresh_status = row
        if refresh_status in ("needs_reauth", "lost"):
            raise OAuthError("oauth_reauth_required", 409)
        if write and scope_policy == "readonly":
            raise OAuthError("oauth_readonly_scope", 403)
        expired = expires_at is not None and expires_at <= _now()
        if expired and origin == "oauth" and attempt == 0:
            # Hub-side single-flight renewal; its journal/CAS
            # and replay rules apply unchanged, and a lost
            # response surfaces as its OAuthError, not a token.
            refresh(tenant_id, provider, account,
                    audit_hook=refresh_audit_hook,
                    replay_audit_hook=replay_audit_hook)
            continue
        # attempt 1 after a successful refresh: expires_at may
        # be stale when the provider sent no expires_in; the
        # access token itself is the fresh one, hand it out.
        payload = get_token(tenant_id, provider, account,
                            write=write)
        if audit_hook is not None:
            try:
                audit_hook(tenant_id, provider, account)
            except Exception:
                raise OAuthError("oauth_audit_failed", 503)
        return {"provider": provider, "account": account,
                "access_token": payload.get("access_token", ""),
                "token_type": payload.get("token_type", "Bearer"),
                "scope": payload.get("scope", ""),
                "origin": origin, "scope_policy": scope_policy,
                "expires_at": expires_at,
                "counts_as_connected": origin == "oauth",
                "write": write}
    raise OAuthError("oauth_token_expired", 410)  # unreachable
