"""Google + ChatGPT login identity (docs/login-identity-design.md C1-C8).

Plane 1 only: proves who the operator is. Never reads/writes
oauth_bindings (plane 2) or agent keys (plane 3). id/access/refresh
tokens are verified then discarded, never persisted. Unknown
(iss, client, sub) lands pending with no tenant/role; only an
approved binding mints a Hub session. Provider client registration
is out of band: unconfigured providers refuse start with 503
login_provider_unconfigured and no transaction is created.
"""
import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from app import storage as db
from app.outbound import check_outbound_url, open_no_redirect

MAX_CLOCK_SKEW_SECONDS = 60
STATE_TTL_SECONDS = 600
EXCHANGE_TTL_SECONDS = 60
SCOPES = frozenset({"openid", "email", "profile"})
COOKIE_NAME = "__Host-hubay_login_txn"

# Independent identity clients (C5): google_identity is NOT the
# #465 connector client; chatgpt is its own provider. Env prefix
# OCTOPUS_LOGIN_<PROVIDER>_{CLIENT_ID,CLIENT_SECRET,REDIRECT_URI}.
PROVIDERS = {
    "google_identity": {
        "issuer": "https://accounts.google.com",
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "jwks_url": "https://www.googleapis.com/oauth2/v3/certs",
        "env": "GOOGLE_IDENTITY",
    },
    "chatgpt": {
        "issuer": "https://auth.openai.com",
        "auth_url": "https://auth.openai.com/api/accounts/authorize",
        "token_url": "https://auth.openai.com/api/accounts/oauth/token",
        "jwks_url": "https://auth.openai.com/.well-known/jwks.json",
        "env": "CHATGPT",
    },
}
_AUTH_METHODS = ("client_secret_basic", "client_secret_post", "none")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS login_identity_bindings (
    account_ref_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    tenant_id TEXT,
    role TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    display_name TEXT NOT NULL DEFAULT '',
    email_masked TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (account_ref_hash, tenant_id)
);
CREATE TABLE IF NOT EXISTS identity_login_txns (
    state_hash TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    intent TEXT NOT NULL,
    tenant_id TEXT,
    desktop_pubkey_hash TEXT NOT NULL,
    cookie_hash TEXT NOT NULL,
    nonce TEXT NOT NULL,
    verifier_enc TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    expires_at REAL NOT NULL,
    consumed_at REAL
);
CREATE TABLE IF NOT EXISTS identity_exchange_codes (
    code_hash TEXT PRIMARY KEY,
    account_ref_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    intent TEXT NOT NULL,
    desktop_pubkey_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    consumed_at REAL
);
CREATE TABLE IF NOT EXISTS identity_legacy_tombstones (
    legacy_hash TEXT PRIMARY KEY,
    account_ref_hash TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


class LoginError(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code, self.status = code, status


def _hash(v):
    return hashlib.sha256(v.encode()).hexdigest()


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _txn_cipher():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = _b64d(os.environ["OCTOPUS_LOGIN_TXN_KEY"])
    if len(raw) != 32:
        raise LoginError("login_provider_unconfigured", 503)
    return AESGCM(raw)


def _enc_verifier(verifier, state_hash):
    nonce = secrets.token_bytes(12)
    ct = _txn_cipher().encrypt(nonce, verifier.encode(),
                               state_hash.encode())
    return _b64url(nonce + ct)


def _dec_verifier(enc, state_hash):
    raw = _b64d(enc)
    return _txn_cipher().decrypt(raw[:12], raw[12:],
                                 state_hash.encode()).decode()


def account_ref_hash(iss, client_id, sub):
    """C3 canonical form, length-prefixed, never bare concat."""
    h = hashlib.sha256(b"hubay-login-v1")
    for part in (iss, client_id, sub):
        raw = part.encode()
        h.update(b"\x00" + str(len(raw)).encode() + b":" + raw)
    return h.hexdigest()


def ensure_schema(conn):
    conn.executescript(_SCHEMA)


def provider_config(provider):
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise LoginError("login_provider_unknown", 404)
    p = f"OCTOPUS_LOGIN_{spec['env']}_"
    cfg = dict(spec)
    cfg.update(
        client_id=os.environ.get(p + "CLIENT_ID", ""),
        client_secret=os.environ.get(p + "CLIENT_SECRET", ""),
        redirect_uri=os.environ.get(p + "REDIRECT_URI", ""),
        auth_method=os.environ.get(
            p + "TOKEN_ENDPOINT_AUTH_METHOD", "client_secret_basic"),
    )
    if cfg["auth_method"] not in _AUTH_METHODS:
        raise LoginError("login_provider_unconfigured", 503)
    if not os.environ.get("OCTOPUS_LOGIN_TXN_KEY"):
        raise LoginError("login_provider_unconfigured", 503)
    if not cfg["client_id"] or not cfg["redirect_uri"]:
        raise LoginError("login_provider_unconfigured", 503)
    if cfg["auth_method"] != "none" and not cfg["client_secret"]:
        raise LoginError("login_provider_unconfigured", 503)
    # C6: exact stable HTTPS callback; sslip/IP never registered.
    u = urllib.parse.urlparse(cfg["redirect_uri"])
    if u.scheme != "https" or not u.hostname or \
            u.hostname.endswith(".sslip.io"):
        raise LoginError("login_provider_unconfigured", 503)
    return cfg


def provider_status(provider):
    try:
        provider_config(provider)
        return {"provider": provider, "configured": True}
    except LoginError:
        return {"provider": provider, "configured": False}


def _desktop_key(pubkey_b64):
    try:
        raw = _b64d(pubkey_b64)
        key = ed25519.Ed25519PublicKey.from_public_bytes(raw)
    except Exception:
        raise LoginError("login_desktop_proof_invalid", 400)
    return key, hashlib.sha256(raw).hexdigest()


def _verify_desktop(pubkey_b64, challenge, signature_b64):
    key, fp = _desktop_key(pubkey_b64)
    try:
        key.verify(_b64d(signature_b64), challenge.encode())
    except (InvalidSignature, Exception):
        raise LoginError("login_desktop_proof_invalid", 403)
    return fp


def start(provider, intent, desktop_pubkey, challenge, signature,
          tenant_id=None, session_tenant=None, now=None):
    """C2: intent pinned; link needs live session; desktop proof
    required. Returns (authorize_url, txn_cookie). Unconfigured
    provider refuses before any row/cookie exists (C6)."""
    cfg = provider_config(provider)
    if intent not in ("login", "link"):
        raise LoginError("login_intent_invalid")
    if intent == "link" and not session_tenant:
        raise LoginError("login_link_requires_session", 403)
    fp = _verify_desktop(desktop_pubkey, challenge, signature)
    now = time.time() if now is None else now
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    cookie = secrets.token_urlsafe(32)
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute(
            "INSERT INTO identity_login_txns VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
            (_hash(state), provider, intent,
             session_tenant if intent == "link" else tenant_id, fp,
             _hash(cookie), nonce,
             _enc_verifier(verifier, _hash(state)),
             cfg["redirect_uri"], now + STATE_TTL_SECONDS))
    q = urllib.parse.urlencode({
        "response_type": "code", "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "scope": " ".join(sorted(SCOPES)), "state": state,
        "nonce": nonce,
        "code_challenge": _b64url(hashlib.sha256(
            verifier.encode()).digest()),
        "code_challenge_method": "S256"})
    return f"{cfg['auth_url']}?{q}", cookie


# --- id_token verification (C3) -------------------------------------
_jwks_cache = {}


def _fetch_jwks(url):
    check_outbound_url(url, purpose="login_idp")
    import urllib.request
    with open_no_redirect(urllib.request.Request(url), timeout=10) as resp:
        return json.loads(resp.read().decode())


def _rsa_key(jwk):
    n = int.from_bytes(_b64d(jwk["n"]), "big")
    e = int.from_bytes(_b64d(jwk["e"]), "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


def verify_id_token(token, cfg, nonce, now=None, jwks=None):
    now = time.time() if now is None else now
    try:
        head_b, pay_b, sig_b = token.split(".")
        header = json.loads(_b64d(head_b))
        claims = json.loads(_b64d(pay_b))
        sig = _b64d(sig_b)
    except Exception:
        raise LoginError("id_token_malformed", 401)
    if header.get("alg") != "RS256":  # reject none/HS* confusion
        raise LoginError("id_token_alg_refused", 401)
    kid = header.get("kid")
    keys = (jwks or _jwks_cache.get(cfg["jwks_url"]) or {}).get("keys", [])
    jwk = next((k for k in keys if k.get("kid") == kid), None)
    if jwk is None and jwks is None:  # one refresh, then fail closed
        try:
            fresh = _fetch_jwks(cfg["jwks_url"])
        except Exception:
            raise LoginError("jwks_unavailable", 401)
        _jwks_cache[cfg["jwks_url"]] = fresh
        jwk = next((k for k in fresh.get("keys", [])
                    if k.get("kid") == kid), None)
    if jwk is None:
        raise LoginError("jwks_unknown_kid", 401)
    try:
        _rsa_key(jwk).verify(
            sig, f"{head_b}.{pay_b}".encode(),
            padding.PKCS1v15(), hashes.SHA256())
    except Exception:
        raise LoginError("id_token_bad_signature", 401)
    if claims.get("iss") != cfg["issuer"]:
        raise LoginError("id_token_iss_mismatch", 401)
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if cfg["client_id"] not in auds:
        raise LoginError("id_token_aud_mismatch", 401)
    azp = claims.get("azp")
    if (len(auds) > 1 and azp != cfg["client_id"]) or \
            (azp is not None and azp != cfg["client_id"]):
        raise LoginError("id_token_azp_mismatch", 401)
    if not nonce or claims.get("nonce") != nonce:
        raise LoginError("id_token_nonce_mismatch", 401)
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise LoginError("id_token_sub_missing", 401)
    if not (claims.get("exp", 0) > now - MAX_CLOCK_SKEW_SECONDS):
        raise LoginError("id_token_expired", 401)
    if claims.get("iat", 0) > now + MAX_CLOCK_SKEW_SECONDS:
        raise LoginError("id_token_iat_future", 401)
    if claims.get("nbf") is not None and \
            claims["nbf"] > now + MAX_CLOCK_SKEW_SECONDS:
        raise LoginError("id_token_nbf_future", 401)
    return claims


def _mask_email(email, verified):
    if not email or not verified:
        return ""
    local, _, domain = email.partition("@")
    return (local[:1] + "***@" + domain) if domain else ""


def _exchange_code_at_idp(cfg, code, verifier, transport=None):
    form = {"grant_type": "authorization_code", "code": code,
            "redirect_uri": cfg["redirect_uri"],
            "code_verifier": verifier}
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if cfg["auth_method"] == "client_secret_basic":
        cred = base64.b64encode(
            f"{cfg['client_id']}:{cfg['client_secret']}".encode())
        headers["Authorization"] = "Basic " + cred.decode()
    elif cfg["auth_method"] == "client_secret_post":
        form.update(client_id=cfg["client_id"],
                    client_secret=cfg["client_secret"])
    else:
        form["client_id"] = cfg["client_id"]
    if transport is not None:
        status, body = transport(cfg["token_url"], headers, form)
    else:
        check_outbound_url(cfg["token_url"], purpose="login_idp")
        import urllib.request
        req = urllib.request.Request(
            cfg["token_url"],
            data=urllib.parse.urlencode(form).encode(),
            method="POST", headers=headers)
        with open_no_redirect(req, timeout=10) as resp:
            status, body = resp.status, json.loads(resp.read().decode())
    if status != 200 or not body.get("id_token"):
        raise LoginError("login_token_exchange_failed", 401)
    granted = set((body.get("scope") or "").split())
    if granted and not granted <= SCOPES:
        raise LoginError("login_granted_scope_superset", 401)
    return body["id_token"]  # access/refresh discarded, never stored


def callback(provider, code, state, cookie,
             transport=None, jwks=None, now=None):
    """C2/C3/C4: cookie-bound, one-time state, verify id_token,
    upsert identity (unknown -> pending, no tenant/role), mint
    one-time exchange code bound to initiating desktop."""
    cfg = provider_config(provider)
    now = time.time() if now is None else now
    if not cookie:
        raise LoginError("login_callback_without_cookie", 403)
    with db.connect() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "UPDATE identity_login_txns SET consumed_at=? WHERE "
            "state_hash=? AND provider=? AND cookie_hash=? AND "
            "redirect_uri=? AND consumed_at IS NULL AND expires_at>?",
            (now, _hash(state), provider, _hash(cookie),
             cfg["redirect_uri"], now))
        if cur.rowcount != 1:
            raise LoginError("login_state_refused", 403)
        row = conn.execute(
            "SELECT intent, tenant_id, desktop_pubkey_hash, nonce, "
            "verifier_enc FROM identity_login_txns WHERE state_hash=?",
            (_hash(state),)).fetchone()
    intent, tenant_id, fp, nonce, verifier_enc = row
    verifier = _dec_verifier(verifier_enc, _hash(state))
    id_token = _exchange_code_at_idp(cfg, code, verifier, transport)
    claims = verify_id_token(id_token, cfg, nonce, now=now, jwks=jwks)
    ref = account_ref_hash(cfg["issuer"], cfg["client_id"],
                           claims["sub"])
    exchange = secrets.token_urlsafe(32)
    with db.connect() as conn:
        ensure_schema(conn)
        _upsert_identity(conn, ref, provider, intent, tenant_id,
                         claims, now)
        conn.execute(
            "INSERT INTO identity_exchange_codes VALUES (?,?,?,?,?,?,NULL)",
            (_hash(exchange), ref, provider, intent, fp,
             now + EXCHANGE_TTL_SECONDS))
    return {"exchange_code": exchange, "provider": provider,
            "intent": intent, "account_ref_prefix": ref[:12]}


def _upsert_identity(conn, ref, provider, intent, tenant_id, claims, now):
    # Legacy SHA-256(sub) rekey (C5): only when no conflict row.
    legacy = hashlib.sha256(claims["sub"].encode()).hexdigest()
    legacy_row = conn.execute(
        "SELECT tenant_id, role, status FROM login_identity_bindings "
        "WHERE account_ref_hash=?", (legacy,)).fetchone()
    existing = conn.execute(
        "SELECT tenant_id, status FROM login_identity_bindings "
        "WHERE account_ref_hash=?", (ref,)).fetchall()
    if legacy_row and not existing:
        conn.execute(
            "UPDATE login_identity_bindings SET account_ref_hash=?, "
            "updated_at=? WHERE account_ref_hash=?", (ref, now, legacy))
        conn.execute(
            "INSERT OR IGNORE INTO identity_legacy_tombstones "
            "VALUES (?,?,?)", (legacy, ref, now))
        return
    if existing:
        conn.execute(
            "UPDATE login_identity_bindings SET updated_at=? "
            "WHERE account_ref_hash=?", (now, ref))
        return
    # Unknown sub: pending, no tenant/role (C4). Link intent binds
    # to the session tenant but still pending owner approval.
    conn.execute(
        "INSERT INTO login_identity_bindings VALUES (?,?,?,?,?,?,?,?,?)",
        (ref, provider, tenant_id if intent == "link" else None,
         None, "pending", (claims.get("name") or "")[:128],
         _mask_email(claims.get("email"),
                     claims.get("email_verified") is True),
         now, now))


def exchange(exchange_code, desktop_pubkey, challenge, signature,
             now=None):
    """C2: one-time, desktop-bound; approved binding -> Hub
    session token (header/cookie by caller, never URL), pending
    -> no session."""
    fp = _verify_desktop(desktop_pubkey, challenge, signature)
    now = time.time() if now is None else now
    with db.connect() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "UPDATE identity_exchange_codes SET consumed_at=? WHERE "
            "code_hash=? AND desktop_pubkey_hash=? AND "
            "consumed_at IS NULL AND expires_at>?",
            (now, _hash(exchange_code), fp, now))
        if cur.rowcount != 1:
            raise LoginError("login_exchange_refused", 403)
        ref, provider = conn.execute(
            "SELECT account_ref_hash, provider FROM "
            "identity_exchange_codes WHERE code_hash=?",
            (_hash(exchange_code),)).fetchone()
        row = conn.execute(
            "SELECT tenant_id, role, status FROM login_identity_bindings "
            "WHERE account_ref_hash=? AND status='approved' "
            "AND tenant_id IS NOT NULL", (ref,)).fetchone()
    if row is None:
        return {"status": "pending", "provider": provider,
                "session_token": None}
    from app import browser_sessions
    token, csrf, _ = browser_sessions.create_session(
        row[0], role=row[1] or "tenant_admin")
    return {"status": "approved", "provider": provider,
            "tenant_id": row[0], "role": row[1],
            "session_token": token, "csrf_token": csrf}


def approve(ref, tenant_id, role="tenant_admin", now=None):
    """Owner approval path (C4a); caller must hold owner session."""
    now = time.time() if now is None else now
    with db.connect() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "UPDATE login_identity_bindings SET tenant_id=?, role=?, "
            "status='approved', updated_at=? WHERE "
            "account_ref_hash=? AND status='pending'",
            (tenant_id, role, now, ref))
        if cur.rowcount != 1:
            raise LoginError("identity_not_pending", 409)
    return {"approved": True}


def unlink(ref, tenant_id, now=None):
    """C4: back to pending + revoke that tenant's sessions."""
    now = time.time() if now is None else now
    with db.connect() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            "UPDATE login_identity_bindings SET tenant_id=NULL, role=NULL, "
            "status='pending', updated_at=? WHERE "
            "account_ref_hash=? AND tenant_id=?", (now, ref, tenant_id))
        if cur.rowcount != 1:
            raise LoginError("identity_not_found", 404)
    from app import browser_sessions
    browser_sessions.revoke_all(tenant_id, reason="identity_unlink")
    return {"unlinked": True}
