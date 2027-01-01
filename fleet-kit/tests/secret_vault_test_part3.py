def test_expiry_cross_tenant_isolated(client):
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE, "validity_days": 2})
    # Tenant B sees no reminders and cannot renew tenant A's timer;
    # its claim attempt burns nothing of A's.
    assert client.get("/secrets/expiry/reminders",
                      headers=TENANT_B).json() == {"reminders": []}
    assert client.put("/secrets/demo-api-key/expiry",
                      headers=TENANT_B,
                      json={"validity_days": 5}).status_code == 404
    assert client.get("/secrets/demo-api-key",
                      headers=TENANT_B).status_code == 404
    mine = client.get("/secrets/expiry/reminders",
                      headers=TENANT).json()["reminders"]
    assert [r["threshold_days"] for r in mine] == [7, 3]


def test_reminder_claim_concurrent_no_duplicates(client):
    import threading

    from app import secret_vault as vault_service

    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE, "validity_days": 2})
    results = []

    def claim():
        results.extend(
            vault_service.due_expiry_reminders("tenant-a"))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r["threshold_days"] for r in results) == [3, 7]


def test_days_remaining_ceiling_boundary():
    from datetime import datetime, timedelta, timezone

    from app.secret_vault import _expiry_fields

    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    # Just past an exact day boundary still counts the extra day.
    fields = _expiry_fields(
        {"expires_at": (now + timedelta(
            seconds=86400.5)).isoformat()}, now)
    assert fields["days_remaining"] == 2
    fields = _expiry_fields(
        {"expires_at": (now + timedelta(days=1)).isoformat()}, now)
    assert fields["days_remaining"] == 1
    fields = _expiry_fields(
        {"expires_at": (now - timedelta(seconds=1)).isoformat()}, now)
    assert fields["expired"] is True
    assert fields["days_remaining"] == 0
    assert fields["next_reminder_at"] is None


def test_rename_secret_preserves_value_grants_expiry(client):
    r = client.post("/secrets", headers=TENANT, json={
        "name": "old-key", "value": FAKE, "agent_ids": ["xuse"],
        "validity_days": 30})
    assert r.status_code == 200, r.text
    expires_at = r.json()["expires_at"]
    r = client.put("/secrets/old-key/rename", headers=TENANT,
                   json={"new_name": "new-key"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "new-key"
    assert r.json()["agent_ids"] == ["xuse"]
    assert r.json()["expires_at"] == expires_at
    assert FAKE not in r.text
    names = [s["name"] for s in client.get("/secrets", headers=TENANT).json()]
    assert names == ["new-key"]
    got = client.get("/agent/secrets/new-key", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE
    assert client.get("/agent/secrets/old-key",
                      headers=XUSE).status_code == 403


def test_rename_secret_refusals_change_nothing(client):
    _put(client, name="old-key")
    _put(client, name="taken-key", value="fake-other-value", agent_ids=())
    # Onto an existing name: 409, both rows untouched.
    r = client.put("/secrets/old-key/rename", headers=TENANT,
                   json={"new_name": "taken-key"})
    assert r.status_code == 409
    assert r.json() == {"detail": "secret_name_exists"}
    # Same name / invalid name / missing secret.
    assert client.put("/secrets/old-key/rename", headers=TENANT,
                      json={"new_name": "old-key"}).status_code == 400
    assert client.put("/secrets/old-key/rename", headers=TENANT,
                      json={"new_name": "bad name!"}).status_code == 400
    assert client.put("/secrets/nope/rename", headers=TENANT,
                      json={"new_name": "x-key"}).status_code == 404
    # Agent keys cannot rename.
    assert client.put("/secrets/old-key/rename", headers=XUSE,
                      json={"new_name": "x-key"}).status_code == 403
    names = sorted(
        s["name"] for s in client.get("/secrets", headers=TENANT).json())
    assert names == ["old-key", "taken-key"]
    got = client.get("/agent/secrets/old-key", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE


# --- Key-per-tenant (muse定版 2026-12-29): HKDF(root, tenant),
# kid f"{tenant}:v1", dual-read old kid, old-kid scan = 0,
# root key directory separate from the DB directory. ---

def _kid_rows(fresh_db):
    conn = sqlite3.connect(str(fresh_db))
    try:
        return conn.execute(
            "SELECT tenant_id, name, key_id FROM secrets"
            " ORDER BY tenant_id, name").fetchall()
    finally:
        conn.close()


def _insert_old_kid_row(tenant_id, name, value, agent_ids=()):
    """A pre-migration row: raw root key, fingerprint kid."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from app import secret_vault, storage as db
    from app.messaging import now_iso

    root = secret_vault.current_master_key()
    nonce = os.urandom(12)
    ciphertext = AESGCM(root).encrypt(
        nonce, value.encode(), f"{tenant_id}\x00{name}".encode())
    db.upsert_secret(
        tenant_id, name,
        base64.urlsafe_b64encode(nonce).decode(),
        base64.urlsafe_b64encode(ciphertext).decode(),
        secret_vault.key_id(root), now_iso(),
        agent_ids=list(agent_ids))


def test_new_writes_use_tenant_kid(client, fresh_db):
    _put(client)
    _put(client, value="fake-tenant-b-value", agent_ids=(), headers=TENANT_B)
    assert _kid_rows(fresh_db) == [
        ("tenant-a", "demo-api-key", "tenant-a:v1"),
        ("tenant-b", "demo-api-key", "tenant-b:v1"),
    ]


def test_cross_tenant_decrypt_fails(client, fresh_db):
    _put(client)
    _put(client, value="fake-tenant-b-value", agent_ids=(), headers=TENANT_B)
    from app import secret_vault

    # Tenant B's derived key cannot open tenant A's row, and a row
    # copied across tenants (kid + ciphertext) still fails: the kid
    # names tenant-a but derivation/AAD bind tenant-b.
    conn = sqlite3.connect(str(fresh_db))
    nonce, ciphertext, kid = conn.execute(
        "SELECT nonce, ciphertext, key_id FROM secrets"
        " WHERE tenant_id='tenant-a'").fetchone()
    conn.execute(
        "UPDATE secrets SET nonce=?, ciphertext=?, key_id=?"
        " WHERE tenant_id='tenant-b'", (nonce, ciphertext, kid))
    conn.commit()
    conn.close()
    from app import storage as db

    row_b = db.get_secret("tenant-b", "demo-api-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-b", "demo-api-key", row_b)
    # Tenant A still reads its own row.
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == FAKE


def test_old_kid_dual_read_then_zero(client, fresh_db):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE, agent_ids=("xuse",))
    _insert_old_kid_row("tenant-b", "legacy-key", "fake-tenant-b-value")
    from app import secret_vault

    # Dual-read: old-kid rows decrypt before any migration.
    got = client.get("/agent/secrets/legacy-key", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE
    assert secret_vault.old_kid_count() == 2
    result = secret_vault.reencrypt_old_kids()
    assert result["old_kid_before"] == 2
    assert result["old_kid_after"] == 0
    assert result["failed"] == []
    assert secret_vault.old_kid_count() == 0
    assert _kid_rows(fresh_db) == [
        ("tenant-a", "legacy-key", "tenant-a:v1"),
        ("tenant-b", "legacy-key", "tenant-b:v1"),
    ]
    got = client.get("/agent/secrets/legacy-key", headers=XUSE)
    assert got.json()["value"] == FAKE


def test_old_kid_zero(client, fresh_db):
    _put(client)
    from app import secret_vault

    assert secret_vault.old_kid_count() == 0
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE)
    assert secret_vault.old_kid_count() == 1
    r = client.post("/secrets/rotate", headers=CURRENT)
    assert r.status_code == 200 and r.json()["failed"] == []
    assert secret_vault.old_kid_count() == 0


def test_key_db_separate(client, fresh_db):
    _put(client)
    from app import secret_vault

    key_path = secret_vault._master_key_path()
    assert key_path.parent != Path(fresh_db).parent
    assert key_path.is_file()
    if os.name == "posix":
        assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(key_path.parent.stat().st_mode) == 0o700


def test_grant_403(client):
    _put(client, agent_ids=("xuse",))
    # Ungranted agent and cross-tenant agent both 403, no oracle.
    assert client.get("/agent/secrets/demo-api-key",
                      headers=MUSE).status_code == 403
    assert client.get("/agent/secrets/demo-api-key",
                      headers=TENANT_B).status_code in (401, 403)
    assert client.get("/agent/secrets/demo-api-key",
                      headers=XUSE).status_code == 200


# --- wuse #535 FAIL rework: kid verified, migration wired,
# key precedence fail-closed, keys/ dir perms. ---

def _set_kid(fresh_db, tenant_id, name, kid):
    conn = sqlite3.connect(str(fresh_db))
    conn.execute(
        "UPDATE secrets SET key_id=? WHERE tenant_id=? AND name=?",
        (kid, tenant_id, name))
    conn.commit()
    conn.close()


@pytest.mark.parametrize("bad_kid", [
    "tenant-a:v2", "tenant-a:v01", "tenant-a:v0", "tenant-b:v1",
    "Tenant-A:v1", " tenant-a:v1", "tenant-a:v1 ", "tenant-a",
    "garbage", "", "0" * 16,
])
def test_tenant_row_kid_tamper_fails_closed(client, fresh_db, bad_kid):
    _put(client)
    from app import secret_vault, storage as db

    _set_kid(fresh_db, "tenant-a", "demo-api-key", bad_kid)
    row = db.get_secret("tenant-a", "demo-api-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "demo-api-key", row)
    # Legit kid restored: baseline still decrypts.
    _set_kid(fresh_db, "tenant-a", "demo-api-key", "tenant-a:v1")
    row = db.get_secret("tenant-a", "demo-api-key")
    assert secret_vault._decrypt(
        [secret_vault.current_master_key()],
        "tenant-a", "demo-api-key", row) == FAKE


@pytest.mark.parametrize("bad_kid", [
    "garbage", "", "tenant-a:v1", "tenant-a:v2", "f" * 16,
])
def test_old_row_kid_tamper_fails_closed(client, fresh_db, bad_kid):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE)
    from app import secret_vault, storage as db

    _set_kid(fresh_db, "tenant-a", "legacy-key", bad_kid)
    row = db.get_secret("tenant-a", "legacy-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "legacy-key", row)


@pytest.mark.parametrize("bad_kid", [None, 123, b"tenant-a:v1", 1.5])
def test_non_string_kid_fails_closed(client, bad_kid):
    _put(client)
    from app import secret_vault, storage as db

    row = dict(db.get_secret("tenant-a", "demo-api-key"))
    row["key_id"] = bad_kid
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "demo-api-key", row)


def test_old_row_unknown_root_fingerprint_fails(client, fresh_db):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE)
    from app import secret_vault, storage as db

    # Fingerprint of a root we do not hold authorizes nothing,
    # even though the ciphertext is under the current root.
    _set_kid(fresh_db, "tenant-a", "legacy-key",
             secret_vault.key_id(b"\x09" * 32))
    row = db.get_secret("tenant-a", "legacy-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "legacy-key", row)


def test_startup_migration_entry_two_tenants(client, fresh_db):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE,
                        agent_ids=("xuse",))
    _insert_old_kid_row("tenant-b", "legacy-key", "fake-tenant-b-value")
    _insert_old_kid_row("tenant-b", "broken-key", "fake-broken-value")
    _set_kid(fresh_db, "tenant-b", "broken-key", "garbage")
    from app import secret_vault
    from app.main import _migrate_old_kid_secrets

    assert secret_vault.old_kid_count() == 3
    result = _migrate_old_kid_secrets()
    assert result["old_kid_before"] == 3
    # Broken row stays old and is visible by tenant/name.
    assert result["old_kid_after"] == 1
    assert result["failed"] == ["tenant-b/broken-key"]
    assert result["tenants"] == ["tenant-a", "tenant-b"]
    got = client.get("/agent/secrets/legacy-key", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE
    # Idempotent: second run only retries the broken row.
    again = _migrate_old_kid_secrets()
    assert again["old_kid_before"] == 1
    assert again["failed"] == ["tenant-b/broken-key"]


def test_rotate_reports_old_kid_counts(client, fresh_db):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE)
    r = client.post("/secrets/rotate", headers=CURRENT)
    assert r.status_code == 200, r.text
    assert r.json()["old_kid_before"] == 1
    assert r.json()["old_kid_after"] == 0
    assert r.json()["failed"] == []


