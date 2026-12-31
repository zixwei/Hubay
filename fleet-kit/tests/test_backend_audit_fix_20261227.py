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
        # FastAPI >= 0.163 keeps included routers lazy in app.routes;
        # collect_routes is the single source that walks them (the
        # handler moved to app/routers/ops.py, main.py split).
        from app.route_inventory import collect_routes
        routes = [(method, path)
                  for method, path, _module in collect_routes(main.app)
                  if path == "/ops/backup"]
        self.assertEqual(routes, [("POST", "/ops/backup")])


if __name__ == "__main__":
    unittest.main()


class RedirectRefusedTest(unittest.TestCase):
    """wuse B-REDIRECT pins: a 302 must never be followed at any
    wired call site, and Authorization must not reach the target.
    check_outbound_url is stubbed to pass (simulating a public
    initial URL); the local servers stand in for public origin ->
    private/metadata redirect target."""

    @classmethod
    def setUpClass(cls):
        import os
        os.environ["no_proxy"] = "127.0.0.1,localhost"
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading
        cls.hits = []

        class Target(BaseHTTPRequestHandler):
            def do_GET(self):
                RedirectRefusedTest.hits.append(
                    self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def do_POST(self):
                self.do_GET()

            def log_message(self, *a):
                pass

        cls.target = HTTPServer(("127.0.0.1", 0), Target)
        target_url = (f"http://127.0.0.1:{cls.target.server_port}"
                      "/latest/meta-data/")
        cls.target_url = target_url

        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", target_url)
                self.end_headers()

            def do_POST(self):
                self.do_GET()

            def log_message(self, *a):
                pass

        cls.origin = HTTPServer(("127.0.0.1", 0), Redirector)
        cls.origin_url = f"http://127.0.0.1:{cls.origin.server_port}/v1"
        for srv in (cls.target, cls.origin):
            threading.Thread(target=srv.serve_forever,
                             daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.origin.shutdown()
        cls.target.shutdown()

    def setUp(self):
        type(self).hits.clear()

    def _stub_check(self, module):
        orig = module.check_outbound_url
        module.check_outbound_url = lambda url, purpose: url
        self.addCleanup(setattr, module, "check_outbound_url", orig)

    def test_vendor_http_json_redirect_refused(self):
        from app import vendor_runners
        self._stub_check(vendor_runners)
        with self.assertRaises(vendor_runners.VendorRunnerError):
            vendor_runners._http_json(
                "POST", self.origin_url,
                {"Authorization": "Bearer vendor-secret"},
                {"x": 1}, timeout=5)
        self.assertEqual(self.hits, [])

    def test_vendor_stream_redirect_refused(self):
        from app import vendor_runners
        self._stub_check(vendor_runners)
        with self.assertRaises(vendor_runners.VendorRunnerError):
            list(vendor_runners._http_stream_lines(
                self.origin_url,
                {"Authorization": "Bearer vendor-secret"}, timeout=5))
        self.assertEqual(self.hits, [])

    def test_oauth_transport_redirect_not_followed(self):
        from app import oauth_hub
        self._stub_check(oauth_hub)
        status, _body = oauth_hub._default_transport(
            "POST", self.origin_url,
            {"Authorization": "Bearer oauth-secret"},
            {"client_secret": "oauth-secret"})
        self.assertEqual(status, 302)
        self.assertEqual(self.hits, [])

    def test_skillpedia_fetch_redirect_refused(self):
        import urllib.error
        from app import skillpedia
        self._stub_check(skillpedia)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            skillpedia._fetch_full(self.origin_url, timeout=5)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(self.hits, [])


class SharedGateBypassTest(unittest.TestCase):
    """wuse B-SHARED pins: secret text under any name/type is
    rejected at the content layer; true binary and placeholders
    still pass the gate (quota/storage may still refuse later,
    so pass cases assert the error is not the secret gate)."""

    SECRET = "sk-live-1234567890abcdef"

    def _finalize(self, name, ctype, data: bytes):
        from app import shared_files
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        temp = Path(tmp.name) / "upload.tmp"
        temp.write_bytes(data)
        try:
            shared_files.finalize_upload(
                {"tenant_id": "t-gate", "auth_kind": "tenant"},
                name, ctype, temp, len(data), "0" * 64)
        except Exception as exc:  # gate or later storage refusal
            return exc, temp
        return None, temp

    def test_secret_rejected_under_bypass_names(self):
        payload = f'api_key = "{self.SECRET}"\n'.encode()
        for name, ctype in (
                ("notes.env", "application/octet-stream"),
                (".env", "application/octet-stream"),
                ("notes.bin", "application/octet-stream"),
                ("notes", "application/octet-stream"),
                ("notes.txt.exe", "application/octet-stream"),
                ("notes.md", "text/markdown")):
            exc, temp = self._finalize(name, ctype, payload)
            self.assertIsNotNone(exc, name)
            self.assertIn("疑似含有密钥", str(exc), name)
            self.assertNotIn(self.SECRET, str(exc), name)
            self.assertFalse(temp.exists(), name)

    def test_true_binary_not_secret_gated(self):
        exc, _temp = self._finalize(
            "blob.bin", "application/octet-stream",
            b"\x89PNG\r\n\x1a\n\x00\xff\xfe" + bytes(range(256)))
        if exc is not None:
            self.assertNotIn("疑似含有密钥", str(exc))

    def test_placeholder_text_not_secret_gated(self):
        exc, _temp = self._finalize(
            "notes.env", "application/octet-stream",
            b"api_key = <api_key>\n"
            b"access_token = ${TOKEN}\nclient_secret = xxx\n")
        if exc is not None:
            self.assertNotIn("疑似含有密钥", str(exc))

    def test_parity_embedded_secret_rejected(self):
        # wuse B-SHARED-PARITY pins: even AND odd binary prefix,
        # utf-16 secret with a pad byte (either end).
        payload = f'api_key = "{self.SECRET}"\n'
        cases = (
            ("even.bin", b"\x89PNG\x00\xff\x01" + payload.encode()),
            ("odd.bin", b"\x89PNG\x00\xff" + payload.encode()),
            ("pad-end.env", payload.encode("utf-16") + b"\x00"),
            ("pad-start.env", b"\x00" + payload.encode("utf-16")),
            ("pad32.env", payload.encode("utf-32") + b"\x00"),
        )
        for name, data in cases:
            exc, temp = self._finalize(
                name, "application/octet-stream", data)
            self.assertIsNotNone(exc, name)
            self.assertIn("疑似含有密钥", str(exc), name)
            self.assertNotIn(self.SECRET, str(exc), name)
            self.assertFalse(temp.exists(), name)

    def test_read_error_fails_closed(self):
        from app import shared_files
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        missing = Path(tmp.name) / "gone.tmp"
        with self.assertRaises(shared_files.FileLibraryError):
            shared_files.finalize_upload(
                {"tenant_id": "t-gate", "auth_kind": "tenant"},
                "notes.env", "application/octet-stream",
                missing, 10, "0" * 64)

    def test_utf16_and_binary_embedded_secret_rejected(self):
        payload = f'api_key = "{self.SECRET}"\n'
        for name, data in (
                ("notes.env", payload.encode("utf-16")),
                ("blob.bin", b"\x89PNG\x00\xff" + payload.encode())):
            exc, temp = self._finalize(
                name, "application/octet-stream", data)
            self.assertIsNotNone(exc, name)
            self.assertIn("疑似含有密钥", str(exc), name)
            self.assertNotIn(self.SECRET, str(exc), name)
            self.assertFalse(temp.exists(), name)
