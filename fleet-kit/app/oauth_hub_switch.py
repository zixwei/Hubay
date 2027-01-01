# --- B-C7 secret switch: 72h dual-read window, audited ---------------

def rollback_allowed(window_started_at, now=None):
    """72h single-secret switch window: rollback only inside the
    window and only to a secret valid inside it; outside, refuse."""
    now = _now() if now is None else now
    return window_started_at <= now <= \
        window_started_at + SWITCH_WINDOW_SECONDS


def begin_secret_switch(provider, old_secret, new_secret,
                        operator, audit_hook=None, now=None):
    """Record a secret switch (hashes only, never raw secrets).
    Audit runs before the row commits; audit failure records
    nothing. Dual-read of the old secret ends with the window."""
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    if not old_secret or not new_secret or old_secret == new_secret:
        raise OAuthError("oauth_secret_switch_invalid", 400)
    # audit-s3: main passes audit.principal(auth) (a dict) as
    # operator; the column is TEXT, so a dict bind 500s the
    # switch. Normalize to a stable string, never a secret.
    if isinstance(operator, dict):
        operator = ":".join(
            str(operator.get(k) or "")
            for k in ("kind", "agent_id")).strip(":")
    elif not isinstance(operator, str):
        operator = str(operator or "")
    now = _now() if now is None else now
    existing = _switch_row(provider)
    if existing is not None and \
            rollback_allowed(existing[0], now):
        # B-C7 r2: an open 72h window cannot be reset/extended
        # by beginning another switch; wait it out, then reissue.
        raise OAuthError("oauth_secret_switch_active", 409)
    if audit_hook is not None:
        try:
            audit_hook("", provider, operator or "")
        except Exception:
            raise OAuthError("oauth_audit_failed", 503)
    # B-C7 r3: check-then-insert is one BEGIN IMMEDIATE
    # transaction, so two concurrent begins cannot both pass
    # the open-window check; the loser is refused inside the
    # write lock (its audit row over-reports an attempt,
    # never an effect). Replacing an expired row also
    # supersedes its hashes: the previous new_secret_hash
    # stops being accepted the moment this row lands.
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT window_started_at FROM oauth_secret_switch "
            "WHERE provider=?", (provider,)).fetchone()
        if current is not None and \
                rollback_allowed(current[0], now):
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_secret_switch_active", 409)
        conn.execute(
            "INSERT OR REPLACE INTO oauth_secret_switch "
            "(provider, window_started_at, old_secret_hash, "
            "new_secret_hash, operator, created_at, "
            "rolled_back_at) VALUES (?,?,?,?,?,?,NULL)",
            (provider, now, _hash(old_secret), _hash(new_secret),
             operator or "", now))
        conn.execute("COMMIT")
    return {"provider": provider, "window_started_at": now,
            "window_ends_at": now + SWITCH_WINDOW_SECONDS}


def _switch_row(provider):
    with db.connect() as conn:
        ensure_schema(conn)
        return conn.execute(
            "SELECT window_started_at, old_secret_hash, "
            "new_secret_hash, rolled_back_at "
            "FROM oauth_secret_switch WHERE "
            "provider=?", (provider,)).fetchone()


def secret_accepted(provider, secret, now=None):
    """Acceptance is window-bound for both switch hashes
    (B-C7 r3): old and new secret hashes are accepted only
    inside the 72h window; after it, only the current
    Hub-env secret is accepted, so a stale new_secret_hash
    never stays valid forever, and a later switch replacing
    the row supersedes both hashes at once. After a recorded
    rollback inside the window the new secret is refused
    even if env still carries it: the old secret is active.
    No switch row means no OLD secret is ever accepted."""
    if not secret:
        return False
    row = _switch_row(provider)
    if row is not None:
        started, old_hash, new_hash, rolled_back_at = row
        if rolled_back_at is not None and \
                rollback_allowed(started, now):
            return _hash(secret) == old_hash
        if _hash(secret) in (old_hash, new_hash):
            # Hash-based acceptance expires with the window;
            # the same value is still accepted afterwards
            # only if it is the current Hub-env secret.
            return rollback_allowed(started, now) or \
                secret == provider_config(
                    provider)["client_secret"]
    return secret == provider_config(provider)["client_secret"]


def rollback_secret(provider, secret, audit_hook=None, now=None):
    """Explicit rollback to the old secret: inside window only,
    audited; outside the window refused (reissue instead).
    B-C7 r3: this records rolled_back_at state that
    provider_config/_exchange consume (old Hub-env secret
    becomes active, new secret refused); it is not an
    audit-only fake success. The state write is one atomic
    conditional UPDATE rechecking hash and window."""
    row = _switch_row(provider)
    now = _now() if now is None else now
    if row is None or _hash(secret or "") != row[1] \
            or not rollback_allowed(row[0], now):
        raise OAuthError("oauth_secret_rollback_refused", 409)
    if audit_hook is not None:
        try:
            audit_hook("", provider, "")
        except Exception:
            raise OAuthError("oauth_audit_failed", 503)
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE oauth_secret_switch SET rolled_back_at=? "
            "WHERE provider=? AND old_secret_hash=? AND "
            "window_started_at<=? AND "
            "window_started_at+?>=?",
            (now, provider, _hash(secret), now,
             SWITCH_WINDOW_SECONDS, now))
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            raise OAuthError("oauth_secret_rollback_refused", 409)
        conn.execute("COMMIT")
    return {"provider": provider, "rolled_back": True,
            "rolled_back_at": now,
            "window_ends_at": row[0] + SWITCH_WINDOW_SECONDS}


def backup_manifest():
    """Manifest fields for backup; key material is never a field."""
    with db.connect() as conn:
        ensure_schema(conn)
        counts = {}
        for table in ("oauth_states", "oauth_bindings",
                      "oauth_tombstones", "oauth_refresh_journal"):
            counts[table] = conn.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return {"tables": counts, "key_material": "excluded"}


def admin_still_valid(tenant_id):
    """Callback role recheck: the tenant must still be present in
    the configured tenant credential set at callback time.
    Start-time context is never reused. This checks presence in
    the current tenant key map values (hashed entries only); it
    does not by itself prove the same key as at start, so a key
    rotation that keeps the tenant in the map passes, while a
    tenant removed from the map mid-flow is refused. P2 sessions
    will replace this with a per-user role-epoch check at the
    same call point."""
    from app import config, identity
    tenant_map = identity._tenant_key_map()
    if tenant_map:
        tenants = {v for _, v in
                   identity._hashed_entries(tenant_map)}
        return tenant_id in tenants
    return tenant_id == config.DEFAULT_TENANT and bool(
        identity._single_key_hash())


