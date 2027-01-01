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


