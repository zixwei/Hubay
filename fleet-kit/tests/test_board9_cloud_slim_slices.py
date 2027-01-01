"""Board-9 cloud-slim slices 2-4 pins (#fxtzvh/#kmbhva/#c44bys).

Local probe only; real deployment/real-device UNKNOWN.
"""
import base64
import os
import re
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


class OutboundInventoryPinTest(unittest.TestCase):
    """#fxtzvh architecture call-site inventory pin: a new raw
    outbound site outside the wired set turns this red."""

    def _sites(self, pattern):
        hits = set()
        for p in APP.rglob("*.py"):
            if re.search(pattern, p.read_text(errors="replace")):
                hits.add(str(p.relative_to(APP)))
        return hits

    # Bypass caliber (B1): the raw-open shapes are urlopen( call,
    # build_opener/opener.open(, and http.client connections.
    # outbound.py itself opens via build_opener(_NoRedirect);
    # api_adapter/backup_b2/wake_notify keep their own no-redirect
    # openers (pinned, not silent). A new site in any shape, or a
    # urlopen( call anywhere, turns this red.
    def test_no_urlopen_call_anywhere(self):
        self.assertEqual(self._sites(r"\burlopen\s*\("), set())
        self.assertEqual(self._sites(r"\burlopen\b"), {"outbound.py"})

    def test_build_opener_sites_pinned(self):
        expected = {"outbound.py", "api_adapter_part2.py", "backup_b2.py",
                    "wake_notify.py"}
        self.assertEqual(self._sites(r"build_opener\s*\("), expected)
        self.assertEqual(self._sites(r"opener\.open\s*\("), expected)

    def test_no_http_client_connection_sites(self):
        self.assertEqual(
            self._sites(r"\b(HTTPS?Connection)\s*\("), set())

    def test_smtplib_only_in_wake_notify(self):
        self.assertEqual(self._sites(r"smtplib\.SMTP"),
                         {"wake_notify.py"})

    def test_open_no_redirect_sites_pinned(self):
        self.assertEqual(self._sites(r"\bopen_no_redirect\b"), {
            "outbound.py", "billing.py", "fcm_sender.py",
            "login_identity.py", "nexus_proof.py", "oauth_hub.py",
            "oauth_hub_provider.py",
            "quota_adapters.py", "skillpedia.py", "vendor_runners.py",
        })


class SmtpHostGuardTest(unittest.TestCase):
    def test_metadata_refused_private_allowed(self):
        from app.outbound import OutboundRejected, check_smtp_host
        with self.assertRaises(OutboundRejected):
            check_smtp_host("169.254.169.254", 587)
        with self.assertRaises(OutboundRejected):
            check_smtp_host("metadata.google.internal", 465)
        with self.assertRaises(OutboundRejected):
            check_smtp_host("smtp.example.com", 587,
                            resolver=lambda h: ["169.254.169.254"])
        # Owner-private relay stays allowed.
        self.assertEqual(check_smtp_host("127.0.0.1", 25), "127.0.0.1")
        self.assertEqual(
            check_smtp_host("smtp.example.com", 587,
                            resolver=lambda h: ["93.184.216.34"]),
            "smtp.example.com")
        # B4: owner relay ports align with smtp_config 1-65535.
        for port in (1025, 8465, 25):
            self.assertEqual(
                check_smtp_host("127.0.0.1", port), "127.0.0.1")
        for port in (0, 65536, "587", True):
            with self.assertRaises(OutboundRejected):
                check_smtp_host("127.0.0.1", port)


class AllowlistStoreTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        self.exp = self.now + timedelta(days=30)

    def _add(self, **kw):
        from app import ssrf_allowlist_store as store
        args = dict(tenant_id="t1", purpose="fetch", scheme="http",
                    host="Example.COM", port=80, expires_at=self.exp,
                    actor_role="system_admin", actor="op",
                    now=self.now)
        args.update(kw)
        return store.add_entry(self.conn, **args)

    def test_add_list_load_delete_roundtrip(self):
        from app import ssrf_allowlist_store as store
        entry = self._add()
        self.assertEqual(entry.host, "example.com")
        loaded = store.load_allowlist(self.conn, "t1", "fetch")
        self.assertEqual(len(loaded), 1)
        self.assertTrue(loaded[0].matches(
            "t1", "fetch", "http", "example.com", 80, self.now))
        self.assertTrue(store.delete_entry(
            self.conn, tenant_id="t1", purpose="fetch", scheme="http",
            host="example.com", port=80))
        self.assertEqual(store.list_entries(self.conn), [])

    def test_tenant_admin_and_metadata_refused_nothing_persisted(self):
        from app import ssrf_allowlist_store as store
        from app.ssrf_guard import SSRFRejected
        with self.assertRaises(SSRFRejected):
            self._add(actor_role="tenant_admin")
        with self.assertRaises(SSRFRejected):
            self._add(host="169.254.169.254")
        with self.assertRaises(SSRFRejected):
            self._add(expires_at=self.now + timedelta(days=91))
        self.assertEqual(store.list_entries(self.conn), [])

    def test_audit_failure_persists_nothing(self):
        from app import ssrf_allowlist_store as store
        def boom(event):
            raise RuntimeError("audit down")
        with self.assertRaises(RuntimeError):
            self._add(audit_cb=boom)
        self.assertEqual(store.list_entries(self.conn), [])


class BackupCryptoTest(unittest.TestCase):
    def test_roundtrip_and_tamper(self):
        from app import backup_crypto
        key = os.urandom(32)
        blob = backup_crypto.encrypt_bytes(b"hello backup", key)
        self.assertNotIn(b"hello backup", blob)
        self.assertEqual(backup_crypto.decrypt_bytes(blob, key),
                         b"hello backup")
        bad = blob[:-1] + bytes([blob[-1] ^ 1])
        with self.assertRaises(Exception):
            backup_crypto.decrypt_bytes(bad, key)

    def test_key_loading_fail_closed(self):
        from app import backup_crypto
        self.assertIsNone(backup_crypto.load_key({}))
        good = base64.b64encode(os.urandom(32)).decode()
        self.assertEqual(len(backup_crypto.load_key(
            {backup_crypto.ENV_KEY: good})), 32)
        with self.assertRaises(ValueError):
            backup_crypto.load_key({backup_crypto.ENV_KEY: "!!!"})
        with self.assertRaises(ValueError):
            backup_crypto.load_key({backup_crypto.ENV_KEY:
                                    base64.b64encode(b"short").decode()})

    def test_backup_due(self):
        from app import backup_crypto
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        self.assertTrue(backup_crypto.backup_due(None, 24, now))
        self.assertFalse(backup_crypto.backup_due(
            now - timedelta(hours=1), 24, now))
        self.assertTrue(backup_crypto.backup_due(
            now - timedelta(hours=25), 24, now))
        self.assertFalse(backup_crypto.backup_due(None, 0, now))


class AllowlistConsumerTest(unittest.TestCase):
    """B2: persisted allowlist is consumed by check_outbound_url."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        from app import ssrf_allowlist_store as store
        store.add_entry(
            self.conn, tenant_id="t1", purpose="fetch", scheme="http",
            host="10.0.0.5", port=80,
            expires_at=self.now + timedelta(days=30),
            actor_role="system_admin", actor="op", now=self.now)
        self.entries = store.load_allowlist(self.conn, "t1", "fetch")

    def test_allowlisted_private_passes_others_refused(self):
        from app.outbound import OutboundRejected, check_outbound_url
        url = "http://10.0.0.5/"
        self.assertEqual(check_outbound_url(
            url, purpose="fetch", tenant_id="t1",
            allowlist=self.entries, now=self.now), url)
        for kw in (dict(tenant_id="t2"), dict(purpose="other")):
            args = dict(purpose="fetch", tenant_id="t1",
                        allowlist=self.entries, now=self.now)
            args.update(kw)
            with self.assertRaises(OutboundRejected):
                check_outbound_url(url, **args)
        with self.assertRaises(OutboundRejected):  # wrong port
            check_outbound_url("http://10.0.0.5:8080/", purpose="fetch",
                               tenant_id="t1", allowlist=self.entries,
                               now=self.now)
        with self.assertRaises(OutboundRejected):  # expired
            check_outbound_url(url, purpose="fetch", tenant_id="t1",
                               allowlist=self.entries,
                               now=self.now + timedelta(days=31))
        with self.assertRaises(OutboundRejected):  # no tenant
            check_outbound_url(url, purpose="fetch",
                               allowlist=self.entries, now=self.now)

    def test_metadata_never_allowlisted(self):
        from app.outbound import OutboundRejected, check_outbound_url
        from app.ssrf_guard import AllowlistEntry
        fake = [AllowlistEntry(
            "t1", "fetch", "http", "169.254.169.254", 80,
            self.now + timedelta(days=1), "op")]
        with self.assertRaises(OutboundRejected):
            check_outbound_url("http://169.254.169.254/", purpose="fetch",
                               tenant_id="t1", allowlist=fake,
                               now=self.now)


class OpsAllowlistFieldValidationTest(unittest.TestCase):
    """B5: bad field types are 400, never 500."""

    def test_bad_fields_400(self):
        from fastapi import HTTPException
        from app.routers.ops import (ops_ssrf_allowlist_add,
                                     ops_ssrf_allowlist_delete)
        good = dict(tenant_id="t1", purpose="fetch", scheme="http",
                    host="10.0.0.5", port=80,
                    expires_at="2027-01-15T00:00:00+00:00")
        bads = [dict(good, port="abc"), dict(good, port=[80]),
                dict(good, port={}), dict(good, port=True),
                dict(good, port=0), dict(good, tenant_id=123),
                dict(good, host=["x"]), dict(good, purpose=None),
                dict(good, expires_at=123), dict(good, scheme=1)]
        for body in bads:
            with self.assertRaises(HTTPException) as ctx:
                ops_ssrf_allowlist_add(body, auth={})
            self.assertEqual(ctx.exception.status_code, 400, body)
        # DELETE has no expires_at field; the rest must still 400.
        for body in [b for b in bads
                     if not isinstance(b.get("expires_at"), int)]:
            with self.assertRaises(HTTPException) as ctx:
                ops_ssrf_allowlist_delete(body, auth={})
            self.assertEqual(ctx.exception.status_code, 400, body)


class ScheduledBackupChainTest(unittest.TestCase):
    """B3: full run_scheduled_backup chain."""

    def _src(self, tmp):
        src = Path(tmp) / "src.db"
        conn = sqlite3.connect(src)
        conn.execute("CREATE TABLE audit_log (seq INTEGER, "
                     "prev_hash TEXT, entry_hash TEXT, "
                     "created_at TEXT, actor TEXT, action TEXT, "
                     "target TEXT, detail TEXT)")
        conn.execute("CREATE TABLE t (id INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit(); conn.close()
        return src

    def test_bad_key_nothing_on_disk(self):
        import tempfile
        from app import backup_crypto
        with tempfile.TemporaryDirectory() as tmp:
            src = self._src(tmp)
            dest = Path(tmp) / "backups"
            with self.assertRaises(ValueError):
                backup_crypto.run_scheduled_backup(
                    src, dest,
                    env={backup_crypto.ENV_KEY: "!!!"})
            self.assertEqual(list(dest.glob("*")), [])

    def test_encrypted_chain_verify_and_prune(self):
        import tempfile
        from unittest import mock
        from app import backup, backup_crypto
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        env = {backup_crypto.ENV_KEY:
               base64.b64encode(os.urandom(32)).decode()}
        with tempfile.TemporaryDirectory() as tmp:
            src = self._src(tmp)
            dest = Path(tmp) / "backups"
            result = backup_crypto.run_scheduled_backup(
                src, dest, now=now, env=env)
            self.assertTrue(result["encrypted"])
            enc = dest / result["name"]
            self.assertTrue(enc.name.endswith(".db.enc"))
            self.assertEqual(list(dest.glob("*.db")), [])
            with mock.patch.dict(os.environ, env):
                verdict = backup.verify_backup(enc, now=now)
            self.assertTrue(verdict["ok"], verdict)
            # No key: explicit failure, not sha/unreadable noise.
            with mock.patch.dict(os.environ, {}, clear=True):
                verdict = backup.verify_backup(enc, now=now)
            self.assertEqual(verdict["failures"],
                             ["backup_encrypted_key_required"])
            pruned = backup.prune_expired_backups(
                dest, now=now + timedelta(days=20))
            self.assertEqual(pruned["deleted"], [enc.name])
            self.assertFalse(enc.exists())
            self.assertFalse(backup.manifest_path(enc).exists())

    def test_backup_due_naive_iso(self):
        from app import backup_crypto
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        self.assertTrue(backup_crypto.backup_due(
            "2026-12-29T00:00:00", 24, now))
        self.assertFalse(backup_crypto.backup_due(
            "2026-12-31T00:00:00", 24, now))


if __name__ == "__main__":
    unittest.main()
