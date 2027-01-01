class _FakeResp:
    def __init__(self, body, headers=None, status=200):
        self._body = body
        self.headers = headers or {}
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _opener_seq(mod, monkeypatch, outcomes):
    """outcomes: list of _FakeResp or Exception, consumed per open()."""
    calls = {"n": 0}

    class _Opener:
        def open(self, req, timeout=None):
            calls["n"] += 1
            out = outcomes[min(calls["n"] - 1, len(outcomes) - 1)]
            if isinstance(out, Exception):
                raise out
            return out

    monkeypatch.setattr(mod.urllib.request, "build_opener",
                        lambda *a, **kw: _Opener())
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    mod.HUB_URL = "https://hub.example"
    mod.AGENT_KEY = "k"
    return calls


def test_request_corrupt_gzip_retries_then_succeeds(monkeypatch):
    import gzip as _gzip
    mod = _load()
    good = _gzip.compress(b'{"ok": true}')
    bad = good[:len(good) // 2]  # 截断 gzip: decompress 抛 EOFError
    calls = _opener_seq(mod, monkeypatch, [
        _FakeResp(bad, {"Content-Encoding": "gzip"}),
        _FakeResp(good, {"Content-Encoding": "gzip"}),
    ])
    status, data = mod.request("GET", "/tasks")
    assert (status, data) == (200, {"ok": True})
    assert calls["n"] == 2


def test_request_truncated_json_retries_then_gives_up(monkeypatch):
    mod = _load()
    calls = _opener_seq(mod, monkeypatch, [_FakeResp(b'{"ok": tr')])
    status, data = mod.request("GET", "/tasks")
    assert status == 0 and "detail" in data
    assert calls["n"] == 6  # 有界重试 (1+5), 不崩不无限


def test_request_truncated_json_post_no_retry_no_crash(monkeypatch):
    mod = _load()
    calls = _opener_seq(mod, monkeypatch, [_FakeResp(b'{"ok": tr')])
    status, data = mod.request("POST", "/tasks", {"x": 1})
    assert status == 0 and "detail" in data
    assert calls["n"] == 1


def test_request_http_error_body_truncated_no_crash(monkeypatch):
    import http.client
    import io
    mod = _load()
    exc = mod.urllib.error.HTTPError(
        "https://hub.example/tasks", 502, "Bad Gateway", {},
        io.BytesIO(b'{"detail": "x"}'))

    def boom(*a, **kw):
        raise http.client.IncompleteRead(b'{"detail"', 10)

    exc.read = boom
    calls = _opener_seq(mod, monkeypatch, [exc])
    status, data = mod.request("GET", "/tasks")
    assert status == 502 and "detail" in data
    assert calls["n"] == 1


def test_request_deflate_corrupt_gzip_zlib_error_retries(monkeypatch):
    import gzip as _gzip
    import zlib as _zlib
    mod = _load()
    good = _gzip.compress(b'{"ok": true, "pad": "' + b'x'*500 + b'"}')
    # 在 deflate 区找一个翻转后抛 zlib.error 的字节 (非截断/非 CRC)
    bad = None
    for i in range(10, len(good) - 8):
        cand = bytearray(good)
        cand[i] ^= 0xFF
        try:
            _gzip.decompress(bytes(cand))
        except _zlib.error:
            bad = bytes(cand)
            break
        except Exception:
            continue
    assert bad is not None
    calls = _opener_seq(mod, monkeypatch, [
        _FakeResp(bad, {"Content-Encoding": "gzip"}),
        _FakeResp(good, {"Content-Encoding": "gzip"}),
    ])
    status, data = mod.request("GET", "/tasks")
    assert status == 200 and data["ok"] is True
    assert calls["n"] == 2


def test_request_bytes_download_read_ssl_eof_retries(monkeypatch):
    import ssl
    mod = _load()

    class _BoomResp(_FakeResp):
        def read(self):
            raise ssl.SSLEOFError("EOF occurred in violation of protocol")

    calls = _opener_seq(mod, monkeypatch, [
        _BoomResp(b""), _FakeResp(b"file-bytes")])
    status, headers, body = mod.request_bytes("GET", "/files/f-1/download")
    assert (status, body) == (200, b"file-bytes")
    assert calls["n"] == 2


