# --- disconnect / tombstone -------------------------------------------

def disconnect(tenant_id, provider, account,
               audit_hook=None):
    cfg = provider_config(provider)
    payload = None
    origin = None
    with db.connect() as conn:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT origin FROM oauth_bindings WHERE tenant_id=? "
            "AND provider=? AND account=?",
            (tenant_id, provider, account)).fetchone()
        origin = row[0] if row else None
    try:
        payload = get_token(tenant_id, provider, account)
    except OAuthError:
        payload = None
    revoke_status = "unknown_no_revoke_endpoint"
    if origin in ("paste", "advanced"):
        # B-C3: a user-owned fallback credential is never revoked
        # provider-side by a Hub disconnect; local delete only.
        revoke_status = "not_revoked_fallback_credential"
    elif payload and cfg["revoke_url"]:
        try:
            status, _body = transport(
                "POST", cfg["revoke_url"],
                {"Content-Type":
                 "application/x-www-form-urlencoded"},
                {"token": payload.get("refresh_token")
                 or payload.get("access_token", "")})
            if status in (200, 204):
                revoke_status = "revoke_requested_unmeasured"
            else:
                revoke_status = \
                    f"revoke_failed_status_{status}_unmeasured"
        except Exception:
            revoke_status = "revoke_failed_unmeasured"
            # tombstone still lands; token is dead locally
    now = _now()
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
            "DELETE FROM oauth_bindings WHERE tenant_id=? "
            "AND provider=? AND account=?",
            (tenant_id, provider, account))
        conn.execute(
            "INSERT OR REPLACE INTO oauth_tombstones VALUES "
            "(?,?,?,?)", (tenant_id, provider, account, now))
        deleted = cur.rowcount
        # Deletion commits even if audit failed: a revoked
        # credential must never stay usable for lack of audit.
        conn.execute("COMMIT")
    if audit_failed:
        raise OAuthError("oauth_audit_failed", 503)
    # C3: measured old-token invalidation needs a real account;
    # until then revoke is reported unmeasured, never as proven.
    return {"disconnected": deleted == 1,
            "revoke_status": revoke_status}


