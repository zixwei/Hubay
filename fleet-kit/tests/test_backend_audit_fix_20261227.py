"""Backend audit fix pins (2026-12-27): ssrf_guard wired via
app.outbound, secret_scan wired into log sanitizer + shared-file
write gate, cost_calls deleted, operator backup entry.
"""
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.outbound import OutboundRejected, check_outbound_url
from app.secret_scan import redact_text, scan_text


def resolver_to(*ips):
    return lambda host: list(ips)


class OutboundCheckTest(unittest.TestCase):
    def test_private_literal_refused_strict(self):
        for url in ("https://10.0.0.5/x", "https://192.168.1.1/x",
                    "https://172.16.0.9/x", "https://127.0.0.1/x",
                    "https://[::1]/x", "https://2130706433/x"):
            with self.assertRaises(OutboundRejected, msg=url):
                check_outbound_url(url, purpose="t")

    def test_metadata_always_refused_even_owner_private(self):
        for url in ("http://169.254.169.254/latest/meta-data/",
                    "http://metadata.google.internal/",
                    "http://[fd00:ec2::254]/",
                    "http://100.100.100.200/"):
            with self.assertRaises(OutboundRejected, msg=url):
                check_outbound_url(url, purpose="t", allow_private=True)

    def test_owner_private_loopback_allowed(self):
        # Wake webhook local-listener exception.
        self.assertEqual(
            check_outbound_url("http://127.0.0.1:8765/wake",
                               purpose="wake_webhook",
                               allow_private=True),
            "http://127.0.0.1:8765/wake")
        self.assertEqual(
            check_outbound_url("http://192.168.1.20:9000/wake",
                               purpose="wake_webhook",
                               allow_private=True),
            "http://192.168.1.20:9000/wake")

    def test_dns_rebinding_to_private_refused(self):
        with self.assertRaises(OutboundRejected):
            check_outbound_url(
                "https://api.example.com/v1", purpose="t",
                resolver=resolver_to("93.184.216.34", "10.1.2.3"))

    def test_dns_redirect_target_private_refused(self):
        # Redirect hop revalidation caliber: a Location pointing at
        # private space is refused by the same check callers run
        # per hop (existing openers do not follow redirects at all).
        with self.assertRaises(OutboundRejected):
            check_outbound_url(
                "https://169.254.169.254/", purpose="t",
                resolver=resolver_to("169.254.169.254"))

    def test_public_allowed_and_unresolvable_passes(self):
        self.assertEqual(
            check_outbound_url(
                "https://api.example.com/v1", purpose="t",
                resolver=resolver_to("93.184.216.34")),
            "https://api.example.com/v1")

        def boom(host):
            raise OSError("nxdomain")
        self.assertEqual(
            check_outbound_url("https://nope.example.test/",
                               purpose="t", resolver=boom),
            "https://nope.example.test/")

    def test_scheme_and_userinfo_refused(self):
        for url in ("ftp://example.com/x",
                    "https://user:pass@example.com/x",
                    "file:///etc/passwd"):
            with self.assertRaises(OutboundRejected, msg=url):
                check_outbound_url(url, purpose="t")


class SecretScanWiringTest(unittest.TestCase):
    SECRET = "sk-live-1234567890abcdef"

    def test_redact_assignment_and_bearer(self):
        text = f'api_key = "{self.SECRET}" and Bearer {self.SECRET}'
        out = redact_text(text)
        self.assertNotIn(self.SECRET, out)
        self.assertIn("[redacted]", out)

    def test_redact_normal_text_unchanged(self):
        text = "task done, api_key is stored in the vault"
        self.assertEqual(redact_text(text), text)
        self.assertEqual(scan_text(text), [])

    def test_log_sanitizer_never_leaks_original(self):
        from app.observability.metrics import sanitize_log_text
        for text in (f'clientSecret: "{self.SECRET}"',
                     f"Authorization: Bearer {self.SECRET}",
                     f"api_key={self.SECRET}"):
            out = sanitize_log_text(text)
            self.assertNotIn(self.SECRET, out, text)

    def test_shared_file_gate_rejects_secret_text(self):
        from app import shared_files
        with TemporaryDirectory() as tmp:
            temp = Path(tmp) / "upload.tmp"
            temp.write_text(f'api_key = "{self.SECRET}"\n',
                            encoding="utf-8")
            with self.assertRaises(
                    shared_files.FileLibraryError) as ctx:
                shared_files.finalize_upload(
                    {"tenant_id": "t1", "auth_kind": "tenant"},
                    "notes.md", "text/markdown", temp,
                    temp.stat().st_size, "0" * 64)
            self.assertNotIn(self.SECRET, str(ctx.exception))
            self.assertFalse(temp.exists())


class CostCallsDeletedTest(unittest.TestCase):
    def test_module_gone_and_no_app_references(self):
        app_dir = Path(__file__).resolve().parent.parent / "app"
        self.assertFalse((app_dir / "cost_calls.py").exists())
        for py in app_dir.rglob("*.py"):
            self.assertNotIn(
                "cost_calls", py.read_text(encoding="utf-8"),
                str(py))


class BackupEntryTest(unittest.TestCase):
    def test_create_and_verify_backup_roundtrip(self):
        from app import backup
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "hub.db"
            conn = sqlite3.connect(src)
            conn.execute(
                "CREATE TABLE audit_log (seq INTEGER, prev_hash TEXT,"
                " entry_hash TEXT, created_at TEXT, actor TEXT,"
                " action TEXT, target TEXT, detail TEXT)")
            conn.execute("CREATE TABLE t (id INTEGER)")
            conn.execute("INSERT INTO t VALUES (1), (2)")
            conn.commit()
            conn.close()
            dest = Path(tmp) / "backups" / "b.db"
            manifest = backup.create_backup(src, dest)
            self.assertTrue(manifest["integrity"])
            self.assertEqual(manifest["counts"]["t"], 2)
            result = backup.verify_backup(dest)
            self.assertTrue(result["ok"], result["failures"])
            # Backup is a real openable DB with the data.
            check = sqlite3.connect(f"file:{dest}?mode=ro", uri=True)
            self.assertEqual(
                check.execute("SELECT COUNT(*) FROM t").fetchone()[0],
                2)
            check.close()

    def test_backup_route_is_operator_only(self):
        # Route exists and depends on operator auth; unauthenticated
        # and tenant/agent keys are refused by that dependency
        # (covered by identity tests), here we pin the wiring.
        from app import main
        routes = [r for r in main.app.routes
                  if getattr(r, "path", "") == "/ops/backup"]
        self.assertEqual(len(routes), 1)
        self.assertIn("POST", routes[0].methods)


if __name__ == "__main__":
    unittest.main()
