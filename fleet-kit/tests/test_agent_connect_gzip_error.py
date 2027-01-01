"""Regression tests for gzip-compressed HTTP error bodies in agent_connect."""
from __future__ import annotations

import gzip
import importlib.util
import io
import json
import urllib.error
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "agent_connect.py"


def _load():
    spec = importlib.util.spec_from_file_location("agent_connect", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeOpener:
    def __init__(self, exc):
        self._exc = exc

    def open(self, req, timeout=None):
        raise self._exc


def _http_error(code: int, body: bytes, content_encoding: str | None = None):
    headers = {}
    if content_encoding:
        headers["Content-Encoding"] = content_encoding
    return urllib.error.HTTPError(
        url="https://hub.example/tasks/t-1/messages",
        code=code,
        msg="Error",
        hdrs=headers,
        fp=io.BytesIO(body),
    )


def test_http_error_decompresses_gzip_json_body(monkeypatch):
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    payload = {"detail": "agent credential required"}
    gz_body = gzip.compress(json.dumps(payload).encode("utf-8"))
    monkeypatch.setattr(
        mod.urllib.request,
        "build_opener",
        lambda *a, **kw: _FakeOpener(_http_error(401, gz_body, "gzip")),
    )
    status, data = mod.request("POST", "/agents/antigravity/heartbeat", {"status": "online"})
    assert status == 401
    assert data == payload


def test_http_error_decompresses_gzip_even_without_header(monkeypatch):
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    payload = {"detail": "tenant key not permitted to send as agent 'antigravity'"}
    gz_body = gzip.compress(json.dumps(payload).encode("utf-8"))
    monkeypatch.setattr(
        mod.urllib.request,
        "build_opener",
        lambda *a, **kw: _FakeOpener(_http_error(403, gz_body, None)),
    )
    status, data = mod.request("POST", "/tasks/t-1/messages", {"text": "hi"})
    assert status == 403
    assert data == payload


def test_http_error_corrupt_gzip_returns_unreadable_detail(monkeypatch):
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    bad_gz = b"\x1f\x8b\x08\x00truncated"
    monkeypatch.setattr(
        mod.urllib.request,
        "build_opener",
        lambda *a, **kw: _FakeOpener(_http_error(502, bad_gz, "gzip")),
    )
    status, data = mod.request("POST", "/agents/antigravity/heartbeat", {"status": "online"})
    assert status == 502
    assert data == {"detail": "HTTP 502 (error body unreadable)"}


def test_http_error_plain_json_still_works(monkeypatch):
    mod = _load()
    mod.HUB_URL = "https://hub.example"
    payload = {"detail": "Not Found"}
    raw_body = json.dumps(payload).encode("utf-8")
    monkeypatch.setattr(
        mod.urllib.request,
        "build_opener",
        lambda *a, **kw: _FakeOpener(_http_error(404, raw_body, None)),
    )
    status, data = mod.request("GET", "/missing")
    assert status == 404
    assert data == payload
