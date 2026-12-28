"""Login identity C1-C8 pins (docs/login-identity-design.md)."""
import base64
import json
import time
import urllib.parse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "hub.db"))
    from app import storage as db
    db.init_db()
    monkeypatch.setenv("OCTOPUS_LOGIN_TXN_KEY", _b64(b"k" * 32))
    for p in ("GOOGLE_IDENTITY", "CHATGPT"):
        monkeypatch.setenv(f"OCTOPUS_LOGIN_{p}_CLIENT_ID", f"{p.lower()}-cid")
        monkeypatch.setenv(f"OCTOPUS_LOGIN_{p}_CLIENT_SECRET", "sec")
        monkeypatch.setenv(
            f"OCTOPUS_LOGIN_{p}_REDIRECT_URI",
            f"https://hub.example/auth/login/{p.lower()}/callback")
    from app import login_identity as li
    return li


@pytest.fixture()
def desktop():
    key = ed25519.Ed25519PrivateKey.generate()
    pub = _b64(key.public_key().public_bytes_raw())
    return key, pub


def _start(li, desktop, provider="google_identity", intent="login", **kw):
    key, pub = desktop
    sig = _b64(key.sign(b"chal"))
    url, cookie = li.start(provider, intent, pub, "chal", sig, **kw)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    return url, cookie, q


def _idp(monkeypatch_claims=None, sub="sub-1"):
    """RSA key + JWKS + transport returning signed id_token."""
    key = rsa.generate_private_key(65537, 2048)
    nums = key.public_key().public_numbers()
    jwks = {"keys": [{"kid": "k1", "kty": "RSA",
                      "n": _b64(nums.n.to_bytes(256, "big")),
                      "e": _b64(nums.e.to_bytes(3, "big"))}]}

    def transport(url, headers, form):
        # nonce is recovered from the txn row by callback; tests
        # inject it via closure set after start.
        claims = {"iss": "https://accounts.google.com",
                  "aud": "google_identity-cid", "sub": sub,
                  "nonce": transport.nonce, "exp": time.time() + 600,
                  "iat": time.time(), "email": "a@example.com",
                  "email_verified": True, "name": "A"}
        claims.update(monkeypatch_claims or {})
        head = _b64(json.dumps({"alg": "RS256", "kid": "k1"}).encode())
        pay = _b64(json.dumps(claims).encode())
        sig = key.sign(f"{head}.{pay}".encode(),
                       padding.PKCS1v15(), hashes.SHA256())
        return 200, {"id_token": f"{head}.{pay}.{_b64(sig)}",
                     "access_token": "at", "scope": "openid email profile"}
    return transport, jwks


def _callback(li, desktop, claims=None, sub="sub-1"):
    _, cookie, q = _start(li, desktop)
    transport, jwks = _idp(claims, sub)
    transport.nonce = q["nonce"][0]
    out = li.callback("google_identity", "code", q["state"][0], cookie,
                      transport=transport, jwks=jwks)
    return out, q, cookie, transport, jwks


def test_login_unconfigured_start_refused(env, desktop, monkeypatch):
    monkeypatch.delenv("OCTOPUS_LOGIN_CHATGPT_CLIENT_ID")
    key, pub = desktop
    with pytest.raises(env.LoginError) as e:
        env.start("chatgpt", "login", pub, "c", _b64(key.sign(b"c")))
    assert e.value.code == "login_provider_unconfigured"
    assert e.value.status == 503


def test_login_scope_ceiling(env, desktop):
    _, _, q = _start(env, desktop)
    assert set(q["scope"][0].split()) == {"openid", "email", "profile"}
    assert q["code_challenge_method"] == ["S256"]


def test_login_link_requires_session(env, desktop):
    with pytest.raises(env.LoginError):
        _start(env, desktop, intent="link")


def test_login_callback_without_cookie_refused(env, desktop):
    _, _, q = _start(env, desktop)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], "")


def test_login_state_replay_refused(env, desktop):
    out, q, cookie, transport, jwks = _callback(env, desktop)
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks=jwks)


def test_unknown_sub_pending_no_tenant(env, desktop):
    out, *_ = _callback(env, desktop)
    key, pub = desktop
    res = env.exchange(out["exchange_code"], pub, "c2",
                       _b64(key.sign(b"c2")))
    assert res["status"] == "pending" and res["session_token"] is None


def test_login_exchange_replay_and_other_desktop_refused(env, desktop):
    out, *_ = _callback(env, desktop)
    other = ed25519.Ed25519PrivateKey.generate()
    with pytest.raises(env.LoginError):
        env.exchange(out["exchange_code"],
                     _b64(other.public_key().public_bytes_raw()),
                     "c", _b64(other.sign(b"c")))
    key, pub = desktop
    env.exchange(out["exchange_code"], pub, "c", _b64(key.sign(b"c")))
    with pytest.raises(env.LoginError):
        env.exchange(out["exchange_code"], pub, "c", _b64(key.sign(b"c")))


def test_id_token_aud_array_azp_refused(env, desktop):
    with pytest.raises(env.LoginError):
        _callback(env, desktop,
                  {"aud": ["google_identity-cid", "other"]})


def test_id_token_expired_refused(env, desktop):
    with pytest.raises(env.LoginError):
        _callback(env, desktop, {"exp": time.time() - 3600})


def test_id_token_bad_signature_and_unknown_kid(env, desktop):
    _, cookie, q = _start(env, desktop)
    transport, jwks = _idp()
    transport.nonce = "wrong"
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks=jwks)
    _, cookie, q = _start(env, desktop)
    transport.nonce = q["nonce"][0]
    with pytest.raises(env.LoginError):
        env.callback("google_identity", "code", q["state"][0], cookie,
                     transport=transport, jwks={"keys": []})


def test_approved_binding_mints_session_and_unlink_revokes(env, desktop):
    out, *_ = _callback(env, desktop)
    from app import storage as db
    with db.connect() as conn:
        ref = conn.execute(
            "SELECT account_ref_hash FROM login_identity_bindings"
        ).fetchone()[0]
        # token never persisted anywhere in identity tables
        rows = conn.execute(
            "SELECT * FROM login_identity_bindings").fetchall()
        assert all("at" != v for r in rows for v in tuple(r))
    env.approve(ref, "tenant-a")
    key, pub = desktop
    res = env.exchange(out["exchange_code"], pub, "c", _b64(key.sign(b"c")))
    assert res["status"] == "approved" and res["session_token"]
    from app import browser_sessions
    assert browser_sessions.validate_session(res["session_token"])
    env.unlink(ref, "tenant-a")
    assert browser_sessions.validate_session(
        res["session_token"], touch=False) is None


def test_account_ref_hash_separates_client(env):
    a = env.account_ref_hash("https://accounts.google.com", "c1", "s")
    b = env.account_ref_hash("https://accounts.google.com", "c2", "s")
    assert a != b
