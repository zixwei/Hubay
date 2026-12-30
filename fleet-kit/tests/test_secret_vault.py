"""Secret vault (docs/secret-vault.md): encrypted storage, per-agent
grants, audit by name only.

All values here are fake test strings. The no-plaintext assertions scan
the raw database file bytes and the audit log for the fake value.
"""
import base64
import importlib.util
import json
import os
import sqlite3
import stat
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key_map

TENANT = {"X-API-Key": "key-a"}
# Current thin-client shape for gated sync writes (#x892lb P7).
CURRENT = {**TENANT, "X-Octopus-Client-Version": "0.1.90",
           "X-Octopus-Sync-Protocol": "2"}
TENANT_B = {"X-API-Key": "key-b"}
XUSE = {"X-API-Key": "key-xuse"}
MUSE = {"X-API-Key": "key-muse"}
FAKE = "fake-test-secret-value-0123456789"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "vault.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map({
            "key-xuse": {"agent_id": "xuse", "tenant_id": "tenant-a"},
            "key-muse": {"agent_id": "muse", "tenant_id": "tenant-a"},
        })),
    )
    # Master key from the file next to the DB (the embedded-Hub path),
    # never from a developer's real environment.
    for var in ("AI_FLEET_SECRET_MASTER_KEY",
                "AI_FLEET_SECRET_MASTER_KEY_FILE",
                "AI_FLEET_SECRET_MASTER_KEYS_OLD"):
        monkeypatch.delenv(var, raising=False)
    import app.config as config

    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    from app import storage as db

    db.init_db()
    yield db_path


@pytest.fixture
def client(fresh_db):
    from conftest import admit_agent

    from app.main import app

    c = TestClient(app)
    for agent_id in ("xuse", "muse"):
        r = c.post("/agents", headers=TENANT, json={
            "agent_id": agent_id, "name": agent_id,
            "endpoint": f"http://{agent_id}"})
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id,
                    account_ref=f"test-subscription-{agent_id}")
    return c


def _put(client, name="demo-api-key", value=FAKE, agent_ids=("xuse",),
         headers=TENANT):
    body = {"name": name, "value": value}
    if agent_ids is not None:
        body["agent_ids"] = list(agent_ids)
    return client.post("/secrets", headers=headers, json=body)


def test_granted_agent_reads_others_get_403(client):
    r = _put(client)
    assert r.status_code == 200, r.text
    assert FAKE not in r.text  # write-only: never echoed back
    assert r.json()["agent_ids"] == ["xuse"]

    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.status_code == 200, got.text
    assert got.json() == {"name": "demo-api-key", "value": FAKE}
    assert got.headers["cache-control"] == "no-store"

    # Registered + Active but not granted: 403, no value, and the same
    # answer as a secret that does not exist (no existence oracle).
    denied = client.get("/agent/secrets/demo-api-key", headers=MUSE)
    missing = client.get("/agent/secrets/no-such-secret", headers=MUSE)
    assert denied.status_code == missing.status_code == 403
    assert denied.json() == missing.json() == {"detail": "secret_not_granted"}
    assert FAKE not in denied.text

    # The tenant (owner) key manages but can never read a value back.
    assert client.get("/agent/secrets/demo-api-key",
                      headers=TENANT).status_code == 401
    # No credential at all.
    assert client.get("/agent/secrets/demo-api-key").status_code == 401
    # Agent keys cannot manage.
    assert _put(client, headers=XUSE).status_code == 403
    assert client.get("/secrets", headers=XUSE).status_code == 403
    assert client.delete("/secrets/demo-api-key",
                         headers=XUSE).status_code == 403


def test_list_shows_names_and_grants_never_values(client):
    _put(client)
    _put(client, name="other-key", value="fake-other-value",
         agent_ids=())
    listed = client.get("/secrets", headers=TENANT)
    assert listed.status_code == 200
    assert FAKE not in listed.text and "fake-other-value" not in listed.text
    by_name = {s["name"]: s for s in listed.json()}
    assert by_name["demo-api-key"]["agent_ids"] == ["xuse"]
    assert by_name["other-key"]["agent_ids"] == []
    assert "ciphertext" not in listed.text and "nonce" not in listed.text

    mine = client.get("/agent/secrets", headers=XUSE).json()
    assert [s["name"] for s in mine] == ["demo-api-key"]
    assert client.get("/agent/secrets", headers=MUSE).json() == []


def test_no_plaintext_in_database_or_audit(client, fresh_db):
    _put(client)
    client.get("/agent/secrets/demo-api-key", headers=XUSE)
    # Raw bytes of the DB and its WAL: ciphertext only.
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(fresh_db) + suffix)
        if path.exists():
            assert FAKE.encode() not in path.read_bytes(), suffix
    conn = sqlite3.connect(str(fresh_db))
    rows = conn.execute(
        "SELECT nonce, ciphertext, key_id FROM secrets").fetchall()
    assert len(rows) == 1
    assert all(FAKE not in col for col in rows[0])
    # Audit: who/when/which name, never the value.
    audit = client.get("/audit", headers=TENANT).json()
    assert FAKE not in json.dumps(audit)
    access = [e for e in audit if e["action"] == "secret.access"]
    assert len(access) == 1
    assert access[0]["target"] == "demo-api-key"
    assert access[0]["detail"]["principal"]["agent_id"] == "xuse"
    assert access[0]["created_at"]
    creates = [e for e in audit if e["action"] == "secret.create"]
    assert len(creates) == 1 and creates[0]["target"] == "demo-api-key"


def test_master_key_file_generated_0600(client, fresh_db):
    _put(client)
    key_file = fresh_db.parent / "keys" / "secret-master.key"
    assert key_file.exists()
    if os.name == "posix":
        assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    # The key itself is not in the database.
    raw_key = key_file.read_text().strip()
    assert raw_key.encode() not in Path(fresh_db).read_bytes()


def test_grants_replace_revoke_and_delete(client):
    _put(client, agent_ids=("xuse",))
    r = client.put("/secrets/demo-api-key/grants", headers=TENANT,
                   json={"agent_ids": ["muse"]})
    assert r.status_code == 200 and r.json()["agent_ids"] == ["muse"]
    assert client.get("/agent/secrets/demo-api-key",
                      headers=XUSE).status_code == 403
    assert client.get("/agent/secrets/demo-api-key",
                      headers=MUSE).status_code == 200
    # Granting an unknown agent is refused, grants unchanged.
    r = client.put("/secrets/demo-api-key/grants", headers=TENANT,
                   json={"agent_ids": ["ghost"]})
    assert r.status_code == 400 and r.json()["detail"] == "unknown_agent"
    assert client.get("/agent/secrets/demo-api-key",
                      headers=MUSE).status_code == 200
    # Delete removes the secret and its grants.
    assert client.delete("/secrets/demo-api-key",
                         headers=TENANT).status_code == 200
    assert client.get("/agent/secrets/demo-api-key",
                      headers=MUSE).status_code == 403
    assert client.get("/secrets", headers=TENANT).json() == []
    assert client.delete("/secrets/demo-api-key",
                         headers=TENANT).status_code == 404


def test_replace_value_keeps_grants_unless_given(client):
    _put(client)
    r = _put(client, value="fake-rotated-value", agent_ids=None)
    assert r.json()["created"] is False
    assert r.json()["agent_ids"] == ["xuse"]
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == "fake-rotated-value"


def test_cross_tenant_isolation(client):
    _put(client)
    # Tenant B sees nothing and cannot delete or grant tenant A's secret.
    assert client.get("/secrets", headers=TENANT_B).json() == []
    assert client.delete("/secrets/demo-api-key",
                         headers=TENANT_B).status_code == 404
    assert client.put("/secrets/demo-api-key/grants", headers=TENANT_B,
                      json={"agent_ids": []}).status_code == 404
    # Same name in tenant B is a different secret (AAD binds tenant+name).
    _put(client, value="fake-tenant-b-value", agent_ids=(), headers=TENANT_B)
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == FAKE


def test_validation_never_echoes_value(client):
    for body, detail in [
        ({"name": "bad name!", "value": FAKE}, "invalid_secret_name"),
        ({"name": "ok-name", "value": ""}, "invalid_secret_value"),
        ({"name": "ok-name", "value": 12345}, "invalid_secret_value"),
        ({"name": "ok-name", "value": "x" * (64 * 1024 + 1)},
         "secret_value_too_large"),
        ({"name": "ok-name", "value": FAKE, "agent_ids": ["ghost"]},
         "unknown_agent"),
    ]:
        r = client.post("/secrets", headers=TENANT, json=body)
        assert r.status_code in (400, 413), r.text
        assert r.json()["detail"] == detail
        assert FAKE not in r.text


def test_master_key_rotation(client, monkeypatch):
    _put(client)
    from app import secret_vault

    old_key = secret_vault.current_master_key()
    new_key = base64.urlsafe_b64encode(b"\x01" * 32).decode()
    monkeypatch.setenv("AI_FLEET_SECRET_MASTER_KEY", new_key)
    monkeypatch.setenv(
        "AI_FLEET_SECRET_MASTER_KEYS_OLD",
        base64.urlsafe_b64encode(old_key).decode())
    # Still readable via the old key before rotation.
    assert client.get("/agent/secrets/demo-api-key",
                      headers=XUSE).json()["value"] == FAKE
    r = client.post("/secrets/rotate", headers=CURRENT)
    assert r.status_code == 200 and r.json() == {
        "rotated": 1, "failed": [],
        "old_kid_before": 0, "old_kid_after": 0}
    # After rotation the old key is no longer needed.
    monkeypatch.delenv("AI_FLEET_SECRET_MASTER_KEYS_OLD")
    assert client.get("/agent/secrets/demo-api-key",
                      headers=XUSE).json()["value"] == FAKE
    # And the old key alone can no longer decrypt it.
    monkeypatch.setenv(
        "AI_FLEET_SECRET_MASTER_KEY",
        base64.urlsafe_b64encode(old_key).decode())
    r = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert r.status_code == 503
    assert r.json()["detail"] == "secret_decrypt_failed"
    assert FAKE not in r.text


def test_invalid_master_key_env_fails_closed(client, monkeypatch):
    monkeypatch.setenv("AI_FLEET_SECRET_MASTER_KEY", "not-a-key")
    r = _put(client)
    assert r.status_code == 503
    assert r.json()["detail"] == "secret_vault_unavailable"
    assert FAKE not in r.text and "not-a-key" not in r.text


def _load_agent_connect():
    script = (Path(__file__).resolve().parents[1]
              / "scripts" / "agent_connect.py")
    spec = importlib.util.spec_from_file_location("agent_connect", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_agent_connect_secrets_list_and_get(monkeypatch, capsys):
    mod = _load_agent_connect()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None):
        calls.append((method, path))
        if path == "/agent/secrets":
            return 200, [{"name": "demo-api-key",
                          "updated_at": "2026-12-13T00:00:00+00:00"}]
        if path == "/agent/secrets/demo-api-key":
            return 200, {"name": "demo-api-key", "value": FAKE}
        if path == "/agent/secrets/other-key":
            return 403, {"detail": "secret_not_granted"}
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)

    class Args:
        json = False
        name = "demo-api-key"

    assert mod.cmd_secrets_list(Args()) == 0
    assert capsys.readouterr().out == "demo-api-key\n"

    assert mod.cmd_secrets_get(Args()) == 0
    out = capsys.readouterr()
    assert out.out == FAKE + "\n"  # stdout only, for the caller to capture
    assert out.err == ""

    Args.name = "other-key"
    assert mod.cmd_secrets_get(Args()) == 1
    out = capsys.readouterr()
    assert out.out == "" and "secret_not_granted" in out.err

    Args.name = "bad name!"
    assert mod.cmd_secrets_get(Args()) == 2


# --- #r9bsit: saved item clicked again shows contents; non-password
# fields echo, password fields never do, changing the account does
# not mean re-typing the password. All values fake. ---

SMTP_FAKE_PASSWORD = "fake-smtp-password-0123456789"
SMTP_VALUE = json.dumps({
    "host": "smtp.example.com", "port": 465,
    "username": "old@example.com", "password": SMTP_FAKE_PASSWORD,
    "from": "old@example.com", "use_ssl": True, "use_tls": True,
    "hub_url": "https://hub.example.com",
    "api_token": "fake-token-0123456789",
    "mystery_field": "fake-unknown-0123456789",
})


def _put_smtp(client, value=SMTP_VALUE, **extra):
    body = {"name": "octopus-wake-smtp", "value": value, "agent_ids": []}
    body.update(extra)
    return client.post("/secrets", headers=TENANT, json=body)


def _stored_smtp():
    from app import secret_vault

    return json.loads(
        secret_vault.get_for_hub("tenant-a", "octopus-wake-smtp"))


def test_detail_echoes_non_password_fields_never_password(client):
    assert _put_smtp(client).status_code == 200
    r = client.get("/secrets/octopus-wake-smtp", headers=TENANT)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    # Password, token and unknown fields never leave the Hub.
    for leaked in (SMTP_FAKE_PASSWORD, "fake-token-0123456789",
                   "fake-unknown-0123456789"):
        assert leaked not in r.text
    detail = r.json()
    assert detail["structured"] is True
    assert detail["password_set"] is True
    assert detail["fields"] == {
        "host": "smtp.example.com", "port": 465,
        "username": "old@example.com", "from": "old@example.com",
        "use_ssl": True, "use_tls": True,
        "hub_url": "https://hub.example.com",
    }
    assert detail["sensitive_field_names"] == [
        "api_token", "mystery_field", "password"]
    # Agent keys and other tenants get nothing.
    assert client.get("/secrets/octopus-wake-smtp",
                      headers=XUSE).status_code == 403
    assert client.get("/secrets/octopus-wake-smtp",
                      headers=TENANT_B).status_code == 404
    assert client.get("/secrets/no-such-secret",
                      headers=TENANT).status_code == 404


def test_detail_echoes_connector_sync_metadata_never_key(client):
    # #342 connector cloud sync: identity/version/fingerprint echo
    # so the app merges by (identity, version); key never echoes.
    value = json.dumps({
        "key": FAKE, "label": "me", "stable_id": "gh-42",
        "identities": "email:me@example.com",
        "connected_at": "2026-12-19T00:00:00.000",
        "base_url": "https://api.github.com",
        "version": 1766000000000, "fingerprint": "abc123",
    })
    r = client.post("/secrets", headers=CURRENT, json={
        "name": "connector.github.a1", "value": value})
    assert r.status_code == 200, r.text
    r = client.get("/secrets/connector.github.a1", headers=TENANT)
    assert r.status_code == 200, r.text
    assert FAKE not in r.text
    detail = r.json()
    assert detail["password_set"] is True
    assert detail["fields"] == {
        "label": "me", "stable_id": "gh-42",
        "identities": "email:me@example.com",
        "connected_at": "2026-12-19T00:00:00.000",
        "base_url": "https://api.github.com",
        "version": 1766000000000, "fingerprint": "abc123",
        # #342 tombstone-pair join: PUT ensured the known-null
        # cleared marker, so the pair reads known with null stamps.
        "tomb_stamp": None, "cleared_stamp": None,
        "cleared_kind": None, "pair_known": True,
        # cred_stamp = credential row updated_at (server stamp).
        "cred_stamp": int(datetime.fromisoformat(
            detail["updated_at"]).timestamp() * 1000),
    }
    assert detail["sensitive_field_names"] == ["key"]


def test_detail_plain_value_echoes_nothing(client):
    _put(client)
    r = client.get("/secrets/demo-api-key", headers=TENANT)
    assert r.status_code == 200, r.text
    assert FAKE not in r.text
    detail = r.json()
    assert detail["structured"] is False
    assert detail["fields"] == {}
    assert detail["password_set"] is True


def test_keep_sensitive_fields_change_account_without_password(client):
    assert _put_smtp(client).status_code == 200
    # Change only the account; password field left blank.
    changed = json.dumps({
        "host": "smtp.example.com", "port": 465,
        "username": "new@example.com", "password": "",
        "from": "new@example.com", "use_ssl": True, "use_tls": True,
        "hub_url": "https://hub.example.com",
    })
    r = _put_smtp(client, value=changed, keep_sensitive_fields=True)
    assert r.status_code == 200, r.text
    assert SMTP_FAKE_PASSWORD not in r.text
    stored = _stored_smtp()
    assert stored["username"] == "new@example.com"
    assert stored["from"] == "new@example.com"
    assert stored["password"] == SMTP_FAKE_PASSWORD  # kept, not re-typed
    # Unknown/sensitive fields the form does not know survive too.
    assert stored["api_token"] == "fake-token-0123456789"
    assert stored["mystery_field"] == "fake-unknown-0123456789"

    # A typed new password overwrites; blank afterwards keeps the new one.
    rotated = json.loads(changed)
    rotated["password"] = "fake-new-password-9876543210"
    r = _put_smtp(client, value=json.dumps(rotated),
                  keep_sensitive_fields=True)
    assert r.status_code == 200, r.text
    assert _stored_smtp()["password"] == "fake-new-password-9876543210"

    # Clearing the account with the password blank clears both.
    cleared = json.loads(changed)
    cleared["username"] = ""
    r = _put_smtp(client, value=json.dumps(cleared),
                  keep_sensitive_fields=True)
    assert r.status_code == 200, r.text
    stored = _stored_smtp()
    assert stored["username"] == "" and stored["password"] == ""

    # Without the flag the value stands exactly as sent (old behaviour).
    r = _put_smtp(client, value=changed)
    assert r.status_code == 200, r.text
    assert _stored_smtp()["password"] == ""


def test_keep_sensitive_fields_on_create_stores_as_sent(client):
    r = _put_smtp(client, keep_sensitive_fields=True)
    assert r.status_code == 200, r.text
    assert _stored_smtp()["password"] == SMTP_FAKE_PASSWORD


# --- Expiry: owner-entered validity, countdown, three reminders ---

def _set_expires_at(db_path, name, expires_at):
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE secrets SET expires_at=? WHERE name=?",
            (expires_at, name))
        conn.commit()


def test_validity_days_starts_countdown(client):
    r = client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE,
        "agent_ids": ["xuse"], "validity_days": 30})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["validity_days"] == 30
    assert meta["expires_at"] is not None
    assert meta["expired"] is False
    assert meta["days_remaining"] == 30
    assert meta["next_reminder_at"] is not None
    # No reminder is due 30 days out.
    got = client.get("/secrets/expiry/reminders", headers=TENANT)
    assert got.status_code == 200
    assert got.json() == {"reminders": []}
    # The agent list carries the countdown too.
    listed = client.get("/agent/secrets", headers=XUSE).json()
    assert listed[0]["validity_days"] == 30
    assert listed[0]["expired"] is False


def test_invalid_validity_days_rejected(client):
    for bad in (0, -1, True, 1.5, "30", 3651):
        r = client.post("/secrets", headers=TENANT, json={
            "name": "demo-api-key", "value": FAKE,
            "validity_days": bad})
        assert r.status_code == 400, (bad, r.text)
        assert r.json() == {"detail": "invalid_validity_days"}
        assert FAKE not in r.text


def test_omitted_validity_keeps_timer_null_clears(client):
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE, "validity_days": 10})
    before = client.get("/secrets", headers=TENANT).json()[0]
    # Rewrite without mentioning validity: timer untouched.
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": "fake-new-value"})
    after = client.get("/secrets", headers=TENANT).json()[0]
    assert after["expires_at"] == before["expires_at"]
    assert after["validity_days"] == 10
    # Explicit null clears expiry (never expires).
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": "fake-new-value",
        "validity_days": None})
    cleared = client.get("/secrets", headers=TENANT).json()[0]
    assert cleared["expires_at"] is None
    assert cleared["validity_days"] is None
    assert cleared["expired"] is False
    assert cleared["days_remaining"] is None


def test_three_reminders_each_once(client, fresh_db):
    from datetime import datetime, timedelta, timezone

    # A 2-day validity: the 7d and 3d reminders are due at once,
    # the 1d reminder fires a day before expiry. Three in total.
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE, "validity_days": 2})
    first = client.get(
        "/secrets/expiry/reminders", headers=TENANT).json()["reminders"]
    assert [r["threshold_days"] for r in first] == [7, 3]
    assert all(r["name"] == "demo-api-key" for r in first)
    # Claimed reminders never repeat.
    again = client.get(
        "/secrets/expiry/reminders", headers=TENANT).json()["reminders"]
    assert again == []
    # Move expiry inside the last day: the third reminder fires.
    soon = datetime.now(timezone.utc) + timedelta(hours=12)
    _set_expires_at(fresh_db, "demo-api-key", soon.isoformat())
    third = client.get(
        "/secrets/expiry/reminders", headers=TENANT).json()["reminders"]
    assert [r["threshold_days"] for r in third] == [1]
    assert third[0]["days_remaining"] == 1
    assert client.get(
        "/secrets/expiry/reminders", headers=TENANT
    ).json()["reminders"] == []
    # Renewing (saving with a fresh validity) re-arms all three.
    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE, "validity_days": 2})
    rearmed = client.get(
        "/secrets/expiry/reminders", headers=TENANT).json()["reminders"]
    assert [r["threshold_days"] for r in rearmed] == [7, 3]


def test_expired_secret_refused_like_ungranted(client, fresh_db):
    from datetime import datetime, timedelta, timezone

    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE,
        "agent_ids": ["xuse"], "validity_days": 1})
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    _set_expires_at(fresh_db, "demo-api-key", past.isoformat())
    denied = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    missing = client.get("/agent/secrets/no-such-secret", headers=XUSE)
    assert denied.status_code == missing.status_code == 403
    assert denied.json() == missing.json()
    # Owner still sees it, marked expired; no late reminders claim.
    meta = client.get("/secrets", headers=TENANT).json()[0]
    assert meta["expired"] is True
    assert meta["days_remaining"] == 0
    assert client.get(
        "/secrets/expiry/reminders", headers=TENANT
    ).json()["reminders"] == []
    # Agent list shows expired so it can ask the owner to renew.
    listed = client.get("/agent/secrets", headers=XUSE).json()
    assert listed[0]["expired"] is True


def test_set_expiry_without_rewriting_value(client):
    _put(client)
    r = client.put("/secrets/demo-api-key/expiry", headers=TENANT,
                   json={"validity_days": 5})
    assert r.status_code == 200, r.text
    assert r.json()["validity_days"] == 5
    assert r.json()["days_remaining"] == 5
    # Value untouched: granted agent still reads it.
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == FAKE
    # Absent field refused; explicit null clears.
    absent = client.put("/secrets/demo-api-key/expiry", headers=TENANT,
                        json={})
    assert absent.status_code == 400
    cleared = client.put("/secrets/demo-api-key/expiry", headers=TENANT,
                         json={"validity_days": None})
    assert cleared.json()["expires_at"] is None
    missing = client.put("/secrets/no-such/expiry", headers=TENANT,
                         json={"validity_days": 5})
    assert missing.status_code == 404


def test_validity_legal_variants_not_refused(client):
    # Legal variants must never be refused (0 false blocks), incl.
    # both bounds of the 1..3650 range.
    for days in (1, 2, 7, 30, 365, 3650):
        r = client.post("/secrets", headers=TENANT, json={
            "name": "demo-api-key", "value": FAKE,
            "validity_days": days})
        assert r.status_code == 200, (days, r.text)
        assert r.json()["validity_days"] == days
        assert r.json()["days_remaining"] == days
        assert r.json()["expired"] is False


def test_invalid_validity_full_matrix_no_write(client):
    # Full bad-shape matrix (review probe set): every variant is a
    # 400 invalid_validity_days, never a 500, never echoes the
    # value, and writes nothing.
    _put(client)
    before = client.get("/secrets", headers=TENANT).json()[0]
    bad_values = (0, -1, 3651, 10 ** 30, True, False, 1.5, 30.0,
                  "30", "", [], [30], {}, {"days": 30})
    for bad in bad_values:
        r = client.post("/secrets", headers=TENANT, json={
            "name": "demo-api-key", "value": "fake-other-value",
            "validity_days": bad})
        assert r.status_code == 400, (bad, r.text)
        assert r.json() == {"detail": "invalid_validity_days"}
        assert FAKE not in r.text and "fake-other-value" not in r.text
        put = client.put("/secrets/demo-api-key/expiry",
                         headers=TENANT, json={"validity_days": bad})
        assert put.status_code == 400, (bad, put.text)
    # Raw JSON number spellings a strict client would never send:
    # NaN / Infinity parse to floats, 1e2 to 100.0 -- all refused.
    for raw in ('{"name":"demo-api-key","value":"x",'
                '"validity_days":NaN}',
                '{"name":"demo-api-key","value":"x",'
                '"validity_days":Infinity}',
                '{"name":"demo-api-key","value":"x",'
                '"validity_days":1e2}'):
        r = client.post("/secrets", headers={
            **TENANT, "Content-Type": "application/json"},
            content=raw)
        assert r.status_code == 400, (raw, r.text)
    # Non-object bodies are refused, not crashed on.
    for raw in ('[1,2]', '"text"', '42'):
        r = client.post("/secrets", headers={
            **TENANT, "Content-Type": "application/json"},
            content=raw)
        assert r.status_code in (400, 422), (raw, r.text)
    after = client.get("/secrets", headers=TENANT).json()[0]
    assert after["expires_at"] == before["expires_at"]
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == FAKE  # no partial write


def test_reserved_names_detail_reachable_reminders_claim(client):
    # B2 regression: the reminders endpoint is a two-segment path,
    # so legal secret names that used to collide keep their detail
    # route (plain and percent-encoded), and reminders still claim.
    for name in ("expiry-reminders", "expiry"):
        r = client.post("/secrets", headers=TENANT, json={
            "name": name, "value": FAKE, "validity_days": 2})
        assert r.status_code == 200, (name, r.text)
        detail = client.get(f"/secrets/{name}", headers=TENANT)
        assert detail.status_code == 200, (name, detail.text)
        assert detail.json()["name"] == name
        assert "fields" in detail.json()
    encoded = client.get("/secrets/%65xpiry-reminders",
                         headers=TENANT)
    assert encoded.status_code == 200, encoded.text
    assert encoded.json()["name"] == "expiry-reminders"
    reminders = client.get("/secrets/expiry/reminders",
                           headers=TENANT).json()["reminders"]
    assert {r["name"] for r in reminders} == {
        "expiry-reminders", "expiry"}
    assert client.get("/secrets/expiry/reminders",
                      headers=TENANT).json()["reminders"] == []


def test_expired_value_only_update_does_not_recover(client, fresh_db):
    # B3 pin: omitting validity keeps the timer, including an
    # expired one -- recovery requires setting a new validity.
    # Docs/labels say exactly this; this test keeps them honest.
    from datetime import datetime, timedelta, timezone

    client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": FAKE,
        "agent_ids": ["xuse"], "validity_days": 1})
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    _set_expires_at(fresh_db, "demo-api-key", past.isoformat())
    meta = client.get("/secrets", headers=TENANT).json()[0]
    assert meta["expired"] is True
    assert meta["next_reminder_at"] is None
    # Value-only update: succeeds as a write, still expired.
    r = client.post("/secrets", headers=TENANT, json={
        "name": "demo-api-key", "value": "fake-rotated-value"})
    assert r.status_code == 200, r.text
    assert r.json()["expired"] is True
    assert client.get("/agent/secrets/demo-api-key",
                      headers=XUSE).status_code == 403
    # Renewal (new validity) is the recovery path.
    renewed = client.put("/secrets/demo-api-key/expiry",
                         headers=TENANT, json={"validity_days": 30})
    assert renewed.json()["expired"] is False
    got = client.get("/agent/secrets/demo-api-key", headers=XUSE)
    assert got.json()["value"] == "fake-rotated-value"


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
