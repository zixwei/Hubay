# --- refresh: single-flight journal + CAS ------------------------------

def refresh(tenant_id, provider, account, audit_hook=None,
            replay_audit_hook=None):
    cfg = provider_config(provider)
    now = _now()
    attempt_id = _b64url(secrets.token_bytes(16))
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT token_version, envelope, key_version, "
            "refresh_status, refresh_lease_until FROM oauth_bindings "
            "WHERE tenant_id=? AND provider=? AND account=?",
            (tenant_id, provider, account)).fetchone()
        if row is None:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_not_bound", 404)
        version, envelope, key_version, status, lease = row
        if status == "pending" and lease <= now:
            # Lease expired mid-refresh: if the journal attempt is
            # still pending, the provider may already have rotated
            # the refresh token and the reply was lost. Never
            # replay the stored old token; go to reauthorization.
            journal = conn.execute(
                "SELECT status FROM oauth_refresh_journal WHERE "
                "tenant_id=? AND provider=? AND account=? AND "
                "status='pending' ORDER BY created_at DESC LIMIT 1",
                (tenant_id, provider, account)).fetchone()
            if journal is not None:
                conn.execute(
                    "UPDATE oauth_bindings SET refresh_status="
                    "'needs_reauth', refresh_lease_until=0 WHERE "
                    "tenant_id=? AND provider=? AND account=?",
                    (tenant_id, provider, account))
                conn.execute(
                    "UPDATE oauth_refresh_journal SET status='lost', "
                    "updated_at=? WHERE tenant_id=? AND provider=? "
                    "AND account=? AND status='pending'",
                    (now, tenant_id, provider, account))
                conn.execute("COMMIT")
                raise OAuthError("oauth_reauth_required", 409)
        if status == "pending" and lease > now:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_refresh_in_flight", 409)
        if status == "lost":
            # A lost response may already have rotated the refresh
            # token provider-side; replaying the stored old token
            # can revoke the family. Recover via reauthorization.
            conn.execute(
                "UPDATE oauth_bindings SET refresh_status="
                "'needs_reauth' WHERE tenant_id=? AND provider=? "
                "AND account=?", (tenant_id, provider, account))
            conn.execute("COMMIT")
            raise OAuthError("oauth_reauth_required", 409)
        conn.execute(
            "UPDATE oauth_bindings SET refresh_status='pending', "
            "refresh_lease_until=?, refresh_attempt=? "
            "WHERE tenant_id=? AND provider=? AND account=?",
            (now + REFRESH_LEASE_SECONDS, attempt_id,
             tenant_id, provider, account))
        conn.execute(
            "INSERT INTO oauth_refresh_journal VALUES "
            "(?,?,?,?,?,'pending',?,?)",
            (attempt_id, tenant_id, provider, account, version,
             now, now))
        conn.execute("COMMIT")
    payload = _decrypt(tenant_id, provider, account, envelope,
                       key_version)
    refresh_token = payload.get("refresh_token", "")
    if refresh_token:
        with db.connect() as conn:
            ensure_schema(conn)
            # B-C3 r3: replay is scoped to this
            # tenant+provider+account; the same token value
            # consumed under another scope is not replay here.
            replay = conn.execute(
                "SELECT 1 FROM oauth_refresh_consumed WHERE "
                "tenant_id=? AND provider=? AND account=? AND "
                "refresh_hash=? AND still_current=0",
                (tenant_id, provider, account,
                 _hash(refresh_token))).fetchone()
        if replay is not None:
            # C3 replay: whole-chain revocation, not just refusing
            # this request. Delete envelope + tombstone + alert
            # audit (distinct action, B-C3/C7). Audit failure is
            # never swallowed: the chain still dies, then 503.
            replay_audit_failed = False
            hook = replay_audit_hook or audit_hook
            if hook is not None:
                try:
                    hook(tenant_id, provider, account)
                except Exception:
                    replay_audit_failed = True
            with db.connect() as conn:
                ensure_schema(conn)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "DELETE FROM oauth_bindings WHERE tenant_id=? "
                    "AND provider=? AND account=?",
                    (tenant_id, provider, account))
                conn.execute(
                    "INSERT OR REPLACE INTO oauth_tombstones "
                    "VALUES (?,?,?,?)",
                    (tenant_id, provider, account, _now()))
                conn.execute(
                    "UPDATE oauth_refresh_journal SET "
                    "status='lost', updated_at=? WHERE attempt_id=?",
                    (_now(), attempt_id))
                conn.execute("COMMIT")
            if replay_audit_failed:
                raise OAuthError("oauth_audit_failed", 503)
            raise OAuthError("oauth_reauth_required", 409)
    if not refresh_token:
        _finish_refresh(attempt_id, tenant_id, provider, account,
                        "needs_reauth")
        raise OAuthError("oauth_reauth_required", 409)
    try:
        body = _exchange(provider, cfg, {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        })
    except OAuthError:
        # Lost/failed response: journal stays recoverable, the old
        # refresh token is never replayed by this attempt again,
        # and the stored envelope/version are untouched.
        _finish_refresh(attempt_id, tenant_id, provider, account,
                        "lost")
        raise
    # B-C4/C6 r2: granted scope re-checked on EVERY refresh;
    # a refresh response with no scope is refused for the
    # A-class providers (required scope missing), never
    # silently kept from the previous envelope.
    try:
        _check_granted_scope(provider, body)
    except OAuthError:
        _finish_refresh(attempt_id, tenant_id, provider,
                        account, "needs_reauth")
        raise
    new_payload = {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token", refresh_token),
        "token_type": body.get("token_type", "Bearer"),
        "scope": body.get("scope", payload.get("scope", "")),
    }
    new_envelope, new_key_version = _encrypt(
        tenant_id, provider, account, new_payload)
    audit_failed = False
    if audit_hook is not None:
        try:
            audit_hook(tenant_id, provider, account)
        except Exception:
            audit_failed = True
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE oauth_bindings SET envelope=?, key_version=?, "
            "token_version=token_version+1, refresh_status='idle', "
            "refresh_lease_until=0, updated_at=? WHERE tenant_id=? "
            "AND provider=? AND account=? AND token_version=? "
            "AND refresh_attempt=?",
            (new_envelope, new_key_version, _now(), tenant_id,
             provider, account, version, attempt_id))
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_refresh_conflict", 409)
        conn.execute(
            "UPDATE oauth_refresh_journal SET status='committed', "
            "updated_at=? WHERE attempt_id=?", (_now(), attempt_id))
        # B-C3 r2: the presented refresh token is recorded
        # consumed on every successful refresh, including when
        # the provider returns the same token (or none, Google
        # style). still_current=1 only while that exact token
        # remains the stored one, so a non-rotating provider is
        # not self-revoked; once a later refresh rotates away
        # from it the row flips to 0 and any resurfacing is
        # replay -> whole-chain revocation + alert audit.
        new_refresh = body.get("refresh_token") or refresh_token
        conn.execute(
            "INSERT INTO oauth_refresh_consumed VALUES "
            "(?,?,?,?,?,?) ON CONFLICT(tenant_id, provider, "
            "account, refresh_hash) DO UPDATE "
            "SET still_current=excluded.still_current",
            (_hash(refresh_token), tenant_id, provider, account,
             _now(), 1 if new_refresh == refresh_token else 0))
        if isinstance(body.get("expires_in"), (int, float)):
            conn.execute(
                "UPDATE oauth_bindings SET expires_at=? WHERE "
                "tenant_id=? AND provider=? AND account=?",
                (_now() + float(body["expires_in"]), tenant_id,
                 provider, account))
        if audit_failed:
            # Provider may already have rotated the token; neither
            # old nor new envelope may stay usable unaudited.
            conn.execute(
                "DELETE FROM oauth_bindings WHERE tenant_id=? "
                "AND provider=? AND account=?",
                (tenant_id, provider, account))
            conn.execute(
                "UPDATE oauth_refresh_journal SET status='lost', "
                "updated_at=? WHERE attempt_id=?",
                (_now(), attempt_id))
        conn.execute("COMMIT")
    if audit_failed:
        raise OAuthError("oauth_audit_failed", 503)
    return {"provider": provider, "account": account,
            "token_version": version + 1}


def refresh_due(within_seconds=600, audit_hook=None,
                replay_audit_hook=None):
    """Hub-side pre-renewal scan (plan section 2 gap): refresh
    OAuth bindings expiring soon; failures surface as status,
    never silently, and old refresh tokens are never replayed
    (refresh() journal/CAS rules apply unchanged)."""
    horizon = _now() + within_seconds
    with db.connect() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT tenant_id, provider, account FROM "
            "oauth_bindings WHERE origin='oauth' AND "
            "expires_at IS NOT NULL AND expires_at<=? AND "
            "refresh_status='idle'", (horizon,)).fetchall()
    results = []
    for tenant_id, provider, account in rows:
        try:
            refresh(tenant_id, provider, account,
                    audit_hook=audit_hook,
                    replay_audit_hook=replay_audit_hook)
            results.append({"provider": provider,
                            "account": account, "result": "refreshed"})
        except OAuthError as exc:
            results.append({"provider": provider,
                            "account": account, "result": exc.code})
    return results


def _finish_refresh(attempt_id, tenant_id, provider, account, status):
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute(
            "UPDATE oauth_bindings SET refresh_status=?, "
            "refresh_lease_until=0 WHERE tenant_id=? AND provider=? "
            "AND account=? AND refresh_attempt=?",
            (status, tenant_id, provider, account, attempt_id))
        conn.execute(
            "UPDATE oauth_refresh_journal SET status=?, updated_at=? "
            "WHERE attempt_id=?", (status, _now(), attempt_id))


def rotate_key_versions():
    """Re-encrypt every binding under the current key version,
    row-level CAS on token_version so live refresh is not raced."""
    keys = _master_keys()
    current = _current_key_version(keys)
    rotated = 0
    with db.connect() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT tenant_id, provider, account, token_version, "
            "envelope, key_version FROM oauth_bindings").fetchall()
    for tenant_id, provider, account, version, envelope, kv in rows:
        if kv == current:
            continue
        payload = _decrypt(tenant_id, provider, account, envelope, kv)
        new_envelope, _ = _encrypt(tenant_id, provider, account,
                                   payload, version=current)
        with db.connect() as conn:
            ensure_schema(conn)
            cur = conn.execute(
                "UPDATE oauth_bindings SET envelope=?, "
                "key_version=? WHERE tenant_id=? AND provider=? "
                "AND account=? AND token_version=? AND key_version=?",
                (new_envelope, current, tenant_id, provider, account,
                 version, kv))
            rotated += cur.rowcount
    return {"rotated": rotated, "key_version": current}


