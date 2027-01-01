def test_both_key_files_differ_fails_closed(client, fresh_db):
    _put(client)
    from app import secret_vault

    separated = Path(fresh_db).parent / "keys" / "secret-master.key"
    legacy = Path(fresh_db).parent / "secret-master.key"
    assert separated.is_file() and not legacy.exists()
    legacy.write_text(
        base64.urlsafe_b64encode(b"\x07" * 32).decode() + "\n")
    with pytest.raises(secret_vault.VaultError):
        secret_vault.current_master_key()
    # Identical copy is fine and uses the separated key.
    legacy.write_text(separated.read_text())
    assert secret_vault.current_master_key() == \
        secret_vault._load_or_create_key_file(separated)
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == FAKE


def test_preexisting_keys_dir_perms_tightened(client, fresh_db):
    if os.name != "posix":
        pytest.skip("posix modes only")
    keys_dir = Path(fresh_db).parent / "keys"
    keys_dir.mkdir(mode=0o777)
    os.chmod(keys_dir, 0o777)
    _put(client)
    key_file = keys_dir / "secret-master.key"
    assert stat.S_IMODE(keys_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    # Pre-existing key file in a wide dir: load path tightens too.
    os.chmod(keys_dir, 0o777)
    from app import secret_vault

    secret_vault.current_master_key()
    assert stat.S_IMODE(keys_dir.stat().st_mode) == 0o700


# --- wuse #535 r3 FAIL: non-ASCII kid must fail closed as
# VaultError (not TypeError from compare_digest(str, str)), and
# one bad row must not abort migration for other tenants. ---

NON_ASCII_KIDS = ["租户:v1", "tenant-a:v1é", "é" * 16, "tenant-a：v1"]


@pytest.mark.parametrize("bad_kid", NON_ASCII_KIDS)
def test_tenant_row_non_ascii_kid_fails_closed(client, fresh_db, bad_kid):
    _put(client)
    from app import secret_vault, storage as db

    _set_kid(fresh_db, "tenant-a", "demo-api-key", bad_kid)
    row = db.get_secret("tenant-a", "demo-api-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "demo-api-key", row)
    # Legit ASCII kid restored: baseline still decrypts.
    _set_kid(fresh_db, "tenant-a", "demo-api-key", "tenant-a:v1")
    row = db.get_secret("tenant-a", "demo-api-key")
    assert secret_vault._decrypt(
        [secret_vault.current_master_key()],
        "tenant-a", "demo-api-key", row) == FAKE


@pytest.mark.parametrize("bad_kid", NON_ASCII_KIDS)
def test_old_row_non_ascii_kid_fails_closed(client, fresh_db, bad_kid):
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE)
    from app import secret_vault, storage as db

    _set_kid(fresh_db, "tenant-a", "legacy-key", bad_kid)
    row = db.get_secret("tenant-a", "legacy-key")
    with pytest.raises(secret_vault.VaultError):
        secret_vault._decrypt(
            [secret_vault.current_master_key()],
            "tenant-a", "legacy-key", row)


def test_non_ascii_kid_migration_failed_others_migrate(client, fresh_db):
    # Broken non-ASCII old row in tenant-a; good old rows in both
    # tenants must still migrate, broken row lands in failed.
    _insert_old_kid_row("tenant-a", "broken-key", "fake-broken-value")
    _set_kid(fresh_db, "tenant-a", "broken-key", "租户:v1")
    _insert_old_kid_row("tenant-a", "legacy-key", FAKE,
                        agent_ids=("xuse",))
    _insert_old_kid_row("tenant-b", "legacy-key", "fake-tenant-b-value")
    from app import secret_vault
    from app.main import _migrate_old_kid_secrets

    assert secret_vault.old_kid_count() == 3
    result = _migrate_old_kid_secrets()
    assert result["old_kid_before"] == 3
    assert result["old_kid_after"] == 1
    assert result["failed"] == ["tenant-a/broken-key"]
    assert result["tenants"] == ["tenant-a", "tenant-b"]
    assert ("tenant-a", "legacy-key", "tenant-a:v1") in _kid_rows(fresh_db)
    assert ("tenant-b", "legacy-key", "tenant-b:v1") in _kid_rows(fresh_db)
    got = client.get("/agent/secrets/legacy-key", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE
    # Per-tenant rotate likewise reports, never raises TypeError.
    rotated = secret_vault.rotate("tenant-a")
    assert rotated["failed"] == ["broken-key"]


def _make_lead(agent_id="muse"):
    from app import storage as db
    rec = db.get_agent(agent_id, tenant_id="tenant-a")
    db.update_agent_profile(agent_id, "tenant-a", rec["name"], "lead")


def test_lead_agent_writes_secret_with_grants_and_audit(client):
    _make_lead()
    r = client.post("/secrets", headers=MUSE, json={
        "name": "lead-written", "value": FAKE, "agent_ids": ["xuse"]})
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True
    assert r.json()["agent_ids"] == ["xuse"]
    assert FAKE not in r.text
    got = client.get("/agent/secrets/lead-written", headers=XUSE)
    assert got.status_code == 200 and got.json()["value"] == FAKE
    audit = client.get("/audit", headers=TENANT).json()
    creates = [e for e in audit if e["action"] == "secret.create"
               and e.get("target") == "lead-written"]
    assert creates and "muse" in json.dumps(creates)
    assert FAKE not in json.dumps(audit)


def test_non_lead_agent_write_403(client):
    r = client.post("/secrets", headers=XUSE, json={
        "name": "nope", "value": FAKE, "agent_ids": ["xuse"]})
    assert r.status_code == 403
    assert r.json() == {"detail": "lead credential required"}
    assert client.get("/secrets", headers=TENANT).json() == []


def test_lead_overwrite_requires_confirmation(client):
    _make_lead()
    body = {"name": "lead-written", "value": FAKE,
            "agent_ids": ["xuse"]}
    assert client.post("/secrets", headers=MUSE,
                       json=body).status_code == 200
    again = client.post("/secrets", headers=MUSE, json={
        **body, "value": "fake-rotated-value"})
    assert again.status_code == 409
    assert again.json() == {
        "detail": "secret_overwrite_confirmation_required"}
    ok = client.post("/secrets", headers=MUSE, json={
        **body, "value": "fake-rotated-value",
        "confirm_overwrite": True})
    assert ok.status_code == 200 and ok.json()["created"] is False
    got = client.get("/agent/secrets/lead-written", headers=XUSE)
    assert got.json()["value"] == "fake-rotated-value"
    # Tenant admin path unchanged: no confirmation needed.
    assert _put(client, name="lead-written",
                value=FAKE).status_code == 200


# --- Protected names: agent principal 403 (wuse FAIL 6554297732) ---

_PROTECTED_DETAIL = {
    "detail": "protected secret name: tenant admin credential required"}
# Connector sync writes sit behind the client-version gate (426);
# send the current-client shape so the 403 itself is what is pinned.
_MUSE_CURRENT = {**MUSE, "X-Octopus-Client-Version": "0.1.90",
                 "X-Octopus-Sync-Protocol": "2"}


@pytest.mark.parametrize("name", [
    "octopus-wake-smtp",
    "hubay-fcm-service-account",
    "hubay-quota-manus",
    "hubay-quota-deepseek",
    "hubay-quota-xai",
])
def test_lead_write_hub_only_secret_403(client, name):
    # B-HUB-ONLY-LEAD-WRITE pin: create and overwrite both 403, even
    # with confirm_overwrite; the tenant-written value is untouched.
    _make_lead()
    assert _put(client, name=name, agent_ids=()).status_code == 200
    for body in (
            {"name": name, "value": "fake-lead-value",
             "agent_ids": ["muse"], "confirm_overwrite": True},
            {"name": name, "value": "fake-lead-value"}):
        r = client.post("/secrets", headers=MUSE, json=body)
        assert r.status_code == 403, r.text
        assert r.json() == _PROTECTED_DETAIL
    listed = client.get("/secrets", headers=TENANT).json()
    assert [s["name"] for s in listed] == [name]
    assert listed[0]["agent_ids"] == []


def test_lead_create_hub_only_secret_403(client):
    _make_lead()
    r = client.post("/secrets", headers=MUSE, json={
        "name": "hubay-fcm-service-account", "value": FAKE,
        "agent_ids": ["muse"]})
    assert r.status_code == 403 and r.json() == _PROTECTED_DETAIL
    assert client.get("/secrets", headers=TENANT).json() == []


@pytest.mark.parametrize("name", [
    "connector.github.muse",
    "connector-tombstone.github.muse",
    "connector-cleared.github.muse",
])
def test_lead_write_connector_names_403(client, name):
    # B-CONNECTOR-PAIR-LEAD-WRITE pin: credential / tombstone /
    # cleared all 403 for an agent principal -- no overwrite, no
    # self-grant, no tombstone creation without (or with) confirm.
    _make_lead()
    r = client.post("/secrets", headers=_MUSE_CURRENT, json={
        "name": name, "value": FAKE, "agent_ids": ["muse"],
        "confirm_overwrite": True})
    assert r.status_code == 403, r.text
    assert r.json() == _PROTECTED_DETAIL
    assert client.get("/secrets", headers=TENANT).json() == []


def test_lead_overwrite_connector_credential_403(client):
    _make_lead()
    cred = {"name": "connector.github.muse",
            "value": json.dumps({"token": FAKE, "version": 1}),
            "agent_ids": []}
    assert client.post(
        "/secrets", headers=CURRENT, json=cred).status_code == 200
    r = client.post("/secrets", headers=_MUSE_CURRENT, json={
        **cred, "value": json.dumps({"token": "fake-lead-token",
                                      "version": 2}),
        "agent_ids": ["muse"], "confirm_overwrite": True})
    assert r.status_code == 403 and r.json() == _PROTECTED_DETAIL
    listed = client.get("/secrets", headers=TENANT).json()
    cred_rows = [s for s in listed if s["name"] == cred["name"]]
    assert cred_rows and cred_rows[0]["agent_ids"] == []
    # The lead cannot read it back either (no self-grant happened).
    assert client.get(
        "/agent/secrets/connector.github.muse",
        headers=MUSE).status_code == 403


@pytest.mark.parametrize("name", [
    "Connector.github.muse",
    "connector.github",
    "connector-tombstone.github.muse.extra",
    "Octopus-Wake-Smtp",
])
def test_lead_write_protected_name_variants_403(client, name):
    # Fail-closed shape pins: case / segment-count variants of a
    # protected name are still agent-write 403.
    _make_lead()
    r = client.post("/secrets", headers=_MUSE_CURRENT, json={
        "name": name, "value": FAKE, "agent_ids": ["muse"],
        "confirm_overwrite": True})
    assert r.status_code == 403, r.text
    assert r.json() == _PROTECTED_DETAIL
