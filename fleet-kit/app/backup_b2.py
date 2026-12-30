"""Offsite backup hook: Backblaze B2 (S3-compatible) upload + restore
spot-check for app.backup artifacts.

Credentials come from the environment only (AI_FLEET_B2_KEY_ID /
AI_FLEET_B2_APPLICATION_KEY, injected from the Hub secret vault at
deploy time); they are never logged, returned, or written to disk.
Unset = hook disabled, local backup behavior unchanged.

Upload: the verified backup file + its manifest, keys
<prefix>/<name> and <prefix>/<name>.manifest.json. Restore check:
download both into a temp dir, run backup.verify_backup and
backup.restored_temp_db (verify + copy + re-verify, temp destroyed);
the live database is never touched or overwritten.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import os
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

from app import backup as backup_mod
from app import config


class B2Error(RuntimeError):
    pass


MAX_MANIFEST_BYTES = 1 << 20
MAX_DB_BYTES = 1 << 30
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_-]{0,127}$")
_REGION_RE = re.compile(r"^[a-z]{2}-[a-z]+-\d{3}$")


def _config_valid() -> bool:
    endpoint = config.B2_ENDPOINT.rstrip("/")
    if "://" not in endpoint:
        endpoint = "https://" + endpoint
    parsed = urlparse(endpoint)
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.query or parsed.fragment
            or parsed.path not in ("", "/")):
        return False
    if not _REGION_RE.match(config.B2_REGION or ""):
        return False
    if parsed.hostname != f"s3.{config.B2_REGION}.backblazeb2.com":
        return False
    if not _BUCKET_RE.match(config.B2_BUCKET or ""):
        return False
    prefix = (config.B2_PREFIX or "").strip("/")
    if prefix and (not _PREFIX_RE.match(prefix) or ".." in prefix
                   or "//" in prefix):
        return False
    return True


def configured() -> bool:
    return bool(config.B2_KEY_ID and config.B2_APPLICATION_KEY
                and config.B2_BUCKET and config.B2_ENDPOINT
                and _config_valid())


def _sign(method, url, payload_sha, now=None):
    now = now or datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    parsed = urlparse(url)
    canonical_uri = parsed.path or "/"
    headers = {
        "host": parsed.netloc,
        "x-amz-content-sha256": payload_sha,
        "x-amz-date": amz_date,
    }
    signed = ";".join(sorted(headers))
    canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted(headers))
    canonical = "\n".join([method, canonical_uri, "", canonical_headers,
                           signed, payload_sha])
    scope = f"{date_stamp}/{config.B2_REGION}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                         hashlib.sha256(canonical.encode()).hexdigest()])

    def _h(key, msg):
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    k = _h(("AWS4" + config.B2_APPLICATION_KEY).encode(), date_stamp)
    k = _h(k, config.B2_REGION)
    k = _h(k, "s3")
    k = _h(k, "aws4_request")
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={config.B2_KEY_ID}/{scope}, "
        f"SignedHeaders={signed}, Signature={signature}")
    return headers


def _url(key):
    endpoint = config.B2_ENDPOINT.rstrip("/")
    if "://" not in endpoint:
        endpoint = "https://" + endpoint
    return f"{endpoint}/{config.B2_BUCKET}/{quote(key, safe='/')}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(method, key, data=None, transport=None, max_bytes=None):
    payload = data or b""
    payload_sha = hashlib.sha256(payload).hexdigest()
    url = _url(key)
    headers = _sign(method, url, payload_sha)
    if transport is not None:
        status, body = transport(method, url, headers, payload)
    else:
        req = urllib.request.Request(url, data=payload if method == "PUT"
                                     else None, headers=headers,
                                     method=method)
        status, body = None, b""
        for attempt in range(3):
            try:
                opener = urllib.request.build_opener(_NoRedirect)
                with opener.open(req, timeout=120) as resp:
                    status = resp.status
                    body = resp.read((max_bytes or MAX_DB_BYTES) + 1)
                    if max_bytes and len(body) > max_bytes:
                        raise B2Error("b2_object_too_large")
                break
            except urllib.error.HTTPError as exc:
                status, body = exc.code, b""
                break
            except OSError as exc:
                if attempt == 2:
                    raise B2Error(
                        f"b2_{method.lower()}_failed:{exc.__class__.__name__}")
    if status not in (200, 201, 204):
        raise B2Error(f"b2_{method.lower()}_http_{status}")
    if max_bytes and len(body) > max_bytes:
        raise B2Error("b2_object_too_large")
    return body


def upload_backup(backup_path, *, transport=None) -> dict:
    """Upload a verified local backup + manifest. Caller verifies first
    (create_backup already refuses unverified output)."""
    if not configured():
        raise B2Error("b2_not_configured")
    backup_path = Path(backup_path)
    manifest = backup_mod.manifest_path(backup_path)
    if not backup_path.exists() or not manifest.exists():
        raise B2Error("backup_or_manifest_missing")
    prefix = config.B2_PREFIX.strip("/")
    key = f"{prefix}/{backup_path.name}" if prefix else backup_path.name
    if backup_path.stat().st_size > MAX_DB_BYTES:
        raise B2Error("b2_object_too_large")
    data = backup_path.read_bytes()
    _request("PUT", key, data, transport=transport)
    _request("PUT", key + backup_mod.MANIFEST_SUFFIX,
             manifest.read_bytes(), transport=transport)
    return {"ok": True, "bucket": config.B2_BUCKET, "key": key,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def restore_check(key, *, transport=None) -> dict:
    """Download key + manifest to a temp dir and verify + restore into
    a temp DB. Never touches the live database. Key must be a plain
    backup object name under the configured prefix (no traversal)."""
    if not configured():
        raise B2Error("b2_not_configured")
    name = Path(key).name
    prefix = config.B2_PREFIX.strip("/")
    expected = f"{prefix}/{name}" if prefix else name
    if key != expected or not name.endswith(".db"):
        raise B2Error("bad_backup_key")
    with tempfile.TemporaryDirectory(prefix="hubay-b2-check-") as tmp:
        dest = Path(tmp) / name
        dest.write_bytes(_request("GET", key, transport=transport,
                                  max_bytes=MAX_DB_BYTES))
        manifest_bytes = _request(
            "GET", key + backup_mod.MANIFEST_SUFFIX,
            transport=transport, max_bytes=MAX_MANIFEST_BYTES)
        backup_mod.manifest_path(dest).write_bytes(manifest_bytes)
        try:
            parsed_manifest = json.loads(manifest_bytes)
        except ValueError:
            parsed_manifest = None
        if (not isinstance(parsed_manifest, dict)
                or not isinstance(parsed_manifest.get("audit_verify"),
                                  dict)):
            return {"ok": False, "key": key,
                    "failures": ["manifest_shape_invalid"]}
        result = backup_mod.verify_backup(dest)
        if not result["ok"]:
            return {"ok": False, "key": key,
                    "failures": result["failures"]}
        report = {}
        try:
            with backup_mod.restored_temp_db(dest, report=report):
                pass
        except RuntimeError as exc:
            return {"ok": False, "key": key, "failures": [str(exc)]}
        manifest = result["manifest"]
        return {"ok": True, "key": key, "sha256": manifest["sha256"],
                "tables": len(manifest["tables"]),
                "rows": sum(manifest["counts"].values()),
                "restore_counts_match": report.get("counts_match")}
