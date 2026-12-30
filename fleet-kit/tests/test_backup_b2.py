"""B2 offsite hook pins: SigV4 upload of backup+manifest, restore
spot-check round-trip, traversal refusal, unconfigured disabled.
Transport is faked; no network, no real credentials."""
import sqlite3

import pytest

from app import backup as backup_mod
from app import backup_b2
from app import config


@pytest.fixture(autouse=True)
def b2_config(monkeypatch):
    monkeypatch.setattr(config, "B2_KEY_ID", "test-key-id")
    monkeypatch.setattr(config, "B2_APPLICATION_KEY", "test-app-key")
    monkeypatch.setattr(config, "B2_BUCKET", "hubay-backup")
    monkeypatch.setattr(config, "B2_ENDPOINT",
                        "https://s3.us-east-005.backblazeb2.com")
    monkeypatch.setattr(config, "B2_REGION", "us-east-005")
    monkeypatch.setattr(config, "B2_PREFIX", "hub")


def _make_backup(tmp_path):
    src = tmp_path / "src.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE audit_log (seq INTEGER PRIMARY KEY,"
                 " prev_hash TEXT, entry_hash TEXT, created_at TEXT,"
                 " actor TEXT, action TEXT, target TEXT, detail TEXT)")
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit(); conn.close()
    dest = tmp_path / "hubay-backup-test.db"
    backup_mod.create_backup(src, dest)
    return dest


def test_upload_and_restore_check_round_trip(tmp_path):
    dest = _make_backup(tmp_path)
    store = {}

    def transport(method, url, headers, payload):
        assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
        assert "test-app-key" not in str(headers)
        key = url.split("/hubay-backup/", 1)[1]
        if method == "PUT":
            store[key] = payload
            return 200, b""
        return (200, store[key]) if key in store else (404, b"")

    up = backup_b2.upload_backup(dest, transport=transport)
    assert up["ok"] and up["key"] == "hub/hubay-backup-test.db"
    assert set(store) == {up["key"], up["key"] + ".manifest.json"}
    check = backup_b2.restore_check(up["key"], transport=transport)
    assert check["ok"] and check["restore_counts_match"] is True
    assert check["sha256"] == up["sha256"]


def test_restore_check_refuses_traversal(tmp_path):
    with pytest.raises(backup_b2.B2Error):
        backup_b2.restore_check("../hubay-backup-test.db",
                                transport=lambda *a: (200, b""))
    with pytest.raises(backup_b2.B2Error):
        backup_b2.restore_check("hub/../../etc.db",
                                transport=lambda *a: (200, b""))


def test_unconfigured_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "B2_KEY_ID", "")
    assert backup_b2.configured() is False
    with pytest.raises(backup_b2.B2Error):
        backup_b2.upload_backup(_make_backup(tmp_path),
                                transport=lambda *a: (200, b""))


def test_config_allowlist_rejects_bad_variants(monkeypatch):
    monkeypatch.setattr(config, "B2_KEY_ID", "k")
    monkeypatch.setattr(config, "B2_APPLICATION_KEY", "a")
    monkeypatch.setattr(config, "B2_BUCKET", "hubay-backup")
    monkeypatch.setattr(config, "B2_REGION", "us-east-005")
    monkeypatch.setattr(config, "B2_PREFIX", "hub")
    monkeypatch.setattr(
        config, "B2_ENDPOINT",
        "https://s3.us-east-005.backblazeb2.com")
    assert backup_b2.configured() is True
    for bad in ("http://s3.us-east-005.backblazeb2.com",
                "ftp://s3.us-east-005.backblazeb2.com",
                "https://user:pass@s3.us-east-005.backblazeb2.com",
                "https://evil.example",
                "https://s3.us-east-005.backblazeb2.com?x=1",
                "https://s3.us-east-005.backblazeb2.com#f"):
        monkeypatch.setattr(config, "B2_ENDPOINT", bad)
        assert backup_b2.configured() is False, bad
    monkeypatch.setattr(
        config, "B2_ENDPOINT",
        "https://s3.us-east-005.backblazeb2.com")
    for bad in ("../other", "b?x=1", "b#frag", "b/with/slash"):
        monkeypatch.setattr(config, "B2_BUCKET", bad)
        assert backup_b2.configured() is False, bad
    monkeypatch.setattr(config, "B2_BUCKET", "hubay-backup")
    for bad in ("../other", "hub/../../etc"):
        monkeypatch.setattr(config, "B2_PREFIX", bad)
        assert backup_b2.configured() is False, bad


def test_restore_check_bad_manifest_shape_and_oversize(monkeypatch):
    store = {}

    def transport(method, url, headers, payload):
        key = url.split("/hubay-backup/", 1)[1]
        if method == "PUT":
            store[key] = payload
            return 200, b""
        return 200, store[key]

    for bad in (b"[]", b'"x"', b'{"audit_verify": "x"}'):
        store["hub/x.db"] = b"db"
        store["hub/x.db.manifest.json"] = bad
        result = backup_b2.restore_check("hub/x.db",
                                         transport=transport)
        assert result["ok"] is False
        assert result["failures"] == ["manifest_shape_invalid"]
    store["hub/x.db"] = b"db"
    store["hub/x.db.manifest.json"] = b"x" * (
        backup_b2.MAX_MANIFEST_BYTES + 1)
    try:
        backup_b2.restore_check("hub/x.db", transport=transport)
        raise AssertionError("oversize manifest accepted")
    except backup_b2.B2Error as exc:
        assert "too_large" in str(exc)
