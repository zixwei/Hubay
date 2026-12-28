"""Google + ChatGPT login identity (docs/login-identity-design.md C1-C8).

Plane 1 only: proves who the operator is. Never reads/writes
oauth_bindings (plane 2) or agent keys (plane 3). id/access/refresh
tokens are verified then discarded, never persisted. Unknown
(iss, client, sub) lands pending with no tenant/role; only an
approved binding mints a Hub session. Provider client registration
is out of band: unconfigured providers refuse start with 503
login_provider_unconfigured and no transaction is created.

Desktop proof is bound to a Hub-issued one-time challenge
(identity_desktop_challenges): start/exchange verify the desktop
signature, then atomically consume a challenge matching
purpose+provider+intent (+tenant for start, +exchange_code_hash
for exchange). Replay/expired/cross-purpose challenges refuse.
"""
import base64
import hashlib
import ipaddress
import json
import os
import secrets
import sqlite3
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
CHALLENGE_TTL_SECONDS = 120
JWKS_CACHE_TTL_SECONDS = 3600
SCOPES = frozenset({"openid", "email", "profile"})
COOKIE_NAME = "__Host-hubay_login_txn"
# Roles an owner may grant a login identity. Only tenant_admin is
# grantable until hub-wide member authorization exists: granting
# tenant_member would mint a session require_tenant_auth treats as
# admin-equivalent (B-MEMBER-ADMIN-EQUIVALENT). Anything else,
# including tenant_member, refuses, never defaults.
ROLES = frozenset({"tenant_admin"})
LEGACY_REKEY_UNTIL_ENV = "OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL"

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
    tenant_id TEXT,
    desktop_pubkey_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    consumed_at REAL
);
CREATE TABLE IF NOT EXISTS identity_desktop_challenges (
    challenge_hash TEXT PRIMARY KEY,
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    intent TEXT NOT NULL,
    tenant_id TEXT,
    exchange_code_hash TEXT,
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


def _require_str(value, code="login_field_invalid"):
    """Boundary type gate (B-NONOBJECT-500): non-str is a 400
    LoginError, never a TypeError/500 deeper in."""
    if not isinstance(value, str):
        raise LoginError(code, 400)
    return value


def _audit(action, provider, result, ref=None, tenant_id=None):
    """C7 audit: provider/result/ref-prefix only, never code,
    state, token, secret, session or exchange originals. Audit
    failure never blocks the main flow."""
    try:
        from app import observability
        prefix = ref[:12] if isinstance(ref, str) else ""
        observability.record(
            tenant_id or "sys:unauthenticated",
            f"login.{action}", prefix or str(provider),
            {"provider": provider, "result": result,
             "ref_prefix": prefix})
    except Exception:
        pass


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
    # Pre-existing exchange-code tables lack the tenant pin.
    cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(identity_exchange_codes)")}
    if "tenant_id" not in cols:
        conn.execute("ALTER TABLE identity_exchange_codes "
                     "ADD COLUMN tenant_id TEXT")


def _check_redirect_uri(provider, uri):
    """C6 exact callback: stable HTTPS host, exact path, no IP
    literal/localhost/userinfo/fragment/query/non-443 port."""
    bad = LoginError("login_provider_unconfigured", 503)
    if not isinstance(uri, str) or not uri or \
            any(c in uri for c in " \t\r\n\\"):
        raise bad
    try:
        u = urllib.parse.urlparse(uri)
        port = u.port
    except ValueError:
        raise bad
    host = u.hostname or ""
    if u.scheme != "https" or not host:
        raise bad
    if u.username or u.password or u.fragment or u.query:
        raise bad
    if port is not None and port != 443:
        raise bad
    if host == "localhost" or host.endswith(".localhost") or \
            host.endswith(".sslip.io") or host.endswith("."):
        raise bad
    try:
        ipaddress.ip_address(host)
        raise bad  # IP literal never registered
    except ValueError:
        pass
    if u.path != f"/auth/login/{provider}/callback":
        raise bad


def provider_config(provider):
    _require_str(provider)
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
    _check_redirect_uri(provider, cfg["redirect_uri"])
    return cfg


def provider_status(provider):
    try:
        provider_config(provider)
        return {"provider": provider, "configured": True}
    except LoginError:
        return {"provider": provider, "configured": False}


def _desktop_key(pubkey_b64):
    _require_str(pubkey_b64, "login_desktop_proof_invalid")
    try:
        raw = _b64d(pubkey_b64)
        if len(raw) != 32:
            raise ValueError("bad length")
        key = ed25519.Ed25519PublicKey.from_public_bytes(raw)
    except Exception:
        raise LoginError("login_desktop_proof_invalid", 400)
    return key, hashlib.sha256(raw).hexdigest()


def _verify_desktop(pubkey_b64, challenge, signature_b64):
    _require_str(challenge, "login_desktop_proof_invalid")
    _require_str(signature_b64, "login_desktop_proof_invalid")
    key, fp = _desktop_key(pubkey_b64)
    try:
        key.verify(_b64d(signature_b64), challenge.encode())
    except (InvalidSignature, Exception):
        raise LoginError("login_desktop_proof_invalid", 403)
    return fp


def issue_challenge(purpose, provider, intent, tenant_id=None,
                    exchange_code=None, now=None):
    """Hub-issued one-time desktop challenge, TTL 120s. Only the
    hash is stored; the plaintext is returned once."""
    _require_str(purpose)
    _require_str(provider)
    _require_str(intent)
    if tenant_id is not None:
        _require_str(tenant_id)
    if exchange_code is not None:
        _require_str(exchange_code)
    if purpose not in ("start", "exchange"):
        raise LoginError("login_challenge_purpose_invalid", 400)
    if provider not in PROVIDERS:
        raise LoginError("login_provider_unknown", 404)
    if intent not in ("login", "link"):
        raise LoginError("login_intent_invalid", 400)
    if purpose == "exchange" and not exchange_code:
        raise LoginError("login_challenge_exchange_code_required", 400)
    if purpose == "start" and exchange_code is not None:
        raise LoginError("login_challenge_purpose_invalid", 400)
    now = time.time() if now is None else now
    challenge = secrets.token_urlsafe(32)
    if purpose == "exchange":
        tenant_id = None  # tenant pin applies to start only
    with db.connect() as conn:
        ensure_schema(conn)
        conn.execute(
            "DELETE FROM identity_desktop_challenges "
            "WHERE expires_at<=?", (now,))
        conn.execute(
            "INSERT INTO identity_desktop_challenges VALUES "
            "(?,?,?,?,?,?,?,NULL)",
            (_hash(challenge), purpose, provider, intent, tenant_id,
             _hash(exchange_code) if exchange_code else None,
             now + CHALLENGE_TTL_SECONDS))
    return {"challenge": challenge,
            "expires_at": now + CHALLENGE_TTL_SECONDS}


def _consume_challenge(conn, challenge, purpose, provider, intent,
                       tenant_id, exchange_code, now):
    """Atomic one-time consume; tenant pinned for start,
    exchange_code_hash pinned for exchange."""
    cur = conn.execute(
        "UPDATE identity_desktop_challenges SET consumed_at=? WHERE "
        "challenge_hash=? AND purpose=? AND provider=? AND intent=? "
        "AND tenant_id IS ? AND exchange_code_hash IS ? "
        "AND consumed_at IS NULL AND expires_at>?",
        (now, _hash(challenge), purpose, provider, intent,
         tenant_id if purpose == "start" else None,
         _hash(exchange_code) if purpose == "exchange" else None,
         now))
    if cur.rowcount != 1:
        raise LoginError("login_challenge_refused", 403)


def start(provider, intent, desktop_pubkey, challenge, signature,
          tenant_id=None, session_tenant=None, now=None):
    """C2: intent pinned; link needs live session; desktop proof
    over a Hub-issued challenge required. Returns
    (authorize_url, txn_cookie). Unconfigured provider refuses
    before any row/cookie exists (C6)."""
    try:
        _require_str(intent, "login_intent_invalid")
        if tenant_id is not None:
            _require_str(tenant_id)
        if session_tenant is not None:
            _require_str(session_tenant)
        cfg = provider_config(provider)
        if intent not in ("login", "link"):
            raise LoginError("login_intent_invalid")
        if intent == "link" and not session_tenant:
            raise LoginError("login_link_requires_session", 403)
        # link pins the session tenant; login pins the body tenant
        # (nullable). The challenge must have been issued for it.
        txn_tenant = session_tenant if intent == "link" else tenant_id
        fp = _verify_desktop(desktop_pubkey, challenge, signature)
        now = time.time() if now is None else now
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        cookie = secrets.token_urlsafe(32)
        with db.connect() as conn:
            ensure_schema(conn)
            _consume_challenge(conn, challenge, "start", provider,
                               intent, txn_tenant, None, now)
            conn.execute(
                "INSERT INTO identity_login_txns VALUES "
                "(?,?,?,?,?,?,?,?,?,?,NULL)",
                (_hash(state), provider, intent, txn_tenant, fp,
                 _hash(cookie), nonce,
                 _enc_verifier(verifier, _hash(state)),
                 cfg["redirect_uri"], now + STATE_TTL_SECONDS))
    except LoginError as e:
        _audit("start", provider if isinstance(provider, str) else "",
               f"fail:{e.code}", tenant_id=session_tenant)
        raise
    q = urllib.parse.urlencode({
        "response_type": "code", "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "scope": " ".join(sorted(SCOPES)), "state": state,
        "nonce": nonce,
        "code_challenge": _b64url(hashlib.sha256(
            verifier.encode()).digest()),
        "code_challenge_method": "S256"})
    _audit("start", provider, "success", tenant_id=txn_tenant)
    return f"{cfg['auth_url']}?{q}", cookie


# --- id_token verification (C3) -------------------------------------
_jwks_cache = {}  # url -> (fetched_at, jwks)


def _fetch_jwks(url):
    check_outbound_url(url, purpose="login_idp")
    import urllib.request
    with open_no_redirect(urllib.request.Request(url), timeout=10) as resp:
        return json.loads(resp.read().decode())


def _jwk_keys(jwks):
    if not isinstance(jwks, dict) or \
            not isinstance(jwks.get("keys"), list):
        raise LoginError("jwks_unavailable", 401)
    return jwks["keys"]


def _find_jwk(keys, kid):
    return next((k for k in keys
                 if isinstance(k, dict) and k.get("kid") == kid), None)


def _rsa_key(jwk):
    if not isinstance(jwk, dict) or jwk.get("kty") != "RSA" or \
            jwk.get("use") not in ("sig", None) or \
            not isinstance(jwk.get("n"), str) or not jwk["n"] or \
            not isinstance(jwk.get("e"), str) or not jwk["e"]:
        raise LoginError("jwks_key_refused", 401)
    try:
        n = int.from_bytes(_b64d(jwk["n"]), "big")
        e = int.from_bytes(_b64d(jwk["e"]), "big")
    except Exception:
        raise LoginError("jwks_key_refused", 401)
    if n.bit_length() < 2048 or e < 3 or e % 2 == 0:
        raise LoginError("jwks_key_refused", 401)
    return rsa.RSAPublicNumbers(e, n).public_key()


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def verify_id_token(token, cfg, nonce, now=None, jwks=None):
    now = time.time() if now is None else now
    if not isinstance(token, str):
        raise LoginError("id_token_malformed", 401)
    try:
        head_b, pay_b, sig_b = token.split(".")
        header = json.loads(_b64d(head_b))
        claims = json.loads(_b64d(pay_b))
        sig = _b64d(sig_b)
    except Exception:
        raise LoginError("id_token_malformed", 401)
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise LoginError("id_token_malformed", 401)
    if header.get("alg") != "RS256":  # reject none/HS* confusion
        raise LoginError("id_token_alg_refused", 401)
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise LoginError("jwks_unknown_kid", 401)
    if jwks is not None:
        jwk = _find_jwk(_jwk_keys(jwks), kid)
    else:
        cached = _jwks_cache.get(cfg["jwks_url"])
        jwk = None
        if cached and now - cached[0] < JWKS_CACHE_TTL_SECONDS:
            try:
                jwk = _find_jwk(_jwk_keys(cached[1]), kid)
            except LoginError:
                jwk = None
        if jwk is None:  # stale/miss: one refresh, then fail closed
            try:
                fresh = _fetch_jwks(cfg["jwks_url"])
                keys = _jwk_keys(fresh)
            except LoginError:
                raise
            except Exception:
                raise LoginError("jwks_unavailable", 401)
            _jwks_cache[cfg["jwks_url"]] = (now, fresh)
            jwk = _find_jwk(keys, kid)
    if jwk is None:
        raise LoginError("jwks_unknown_kid", 401)
    try:
        _rsa_key(jwk).verify(
            sig, f"{head_b}.{pay_b}".encode(),
            padding.PKCS1v15(), hashes.SHA256())
    except LoginError:
        raise
    except Exception:
        raise LoginError("id_token_bad_signature", 401)
    if claims.get("iss") != cfg["issuer"]:
        raise LoginError("id_token_iss_mismatch", 401)
    aud = claims.get("aud")
    if isinstance(aud, str):
        auds = [aud]
    elif isinstance(aud, list) and aud and \
            all(isinstance(a, str) for a in aud):
        auds = aud
    else:
        raise LoginError("id_token_aud_mismatch", 401)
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
    if not _is_number(claims.get("exp")) or \
            not _is_number(claims.get("iat")):
        raise LoginError("id_token_time_invalid", 401)
    if claims.get("nbf") is not None and not _is_number(claims["nbf"]):
        raise LoginError("id_token_time_invalid", 401)
    if not (claims["exp"] > now - MAX_CLOCK_SKEW_SECONDS):
        raise LoginError("id_token_expired", 401)
    if claims["iat"] > now + MAX_CLOCK_SKEW_SECONDS:
        raise LoginError("id_token_iat_future", 401)
    if claims.get("nbf") is not None and \
            claims["nbf"] > now + MAX_CLOCK_SKEW_SECONDS:
        raise LoginError("id_token_nbf_future", 401)
    return claims


def _mask_email(email, verified):
    if not isinstance(email, str) or not email or verified is not True:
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
    if status != 200 or not isinstance(body, dict) or \
            not isinstance(body.get("id_token"), str) or \
            not body["id_token"]:
        raise LoginError("login_token_exchange_failed", 401)
    scope = body.get("scope")
    if scope is not None and not isinstance(scope, str):
        raise LoginError("login_granted_scope_superset", 401)
    granted = set((scope or "").split())
    if granted and not granted <= SCOPES:
        raise LoginError("login_granted_scope_superset", 401)
    return body["id_token"]  # access/refresh discarded, never stored


def callback(provider, code, state, cookie,
             transport=None, jwks=None, now=None):
    """C2/C3/C4: cookie-bound, one-time state, verify id_token,
    upsert identity (unknown -> pending, no tenant/role), mint
    one-time exchange code bound to initiating desktop + txn
    tenant pin."""
    try:
        _require_str(code)
        _require_str(state)
        _require_str(cookie, "login_callback_without_cookie")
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
        exchange_code = secrets.token_urlsafe(32)
        with db.connect() as conn:
            ensure_schema(conn)
            outcome = _upsert_identity(conn, ref, provider, intent,
                                       tenant_id, claims, now)
            conn.execute(
                "INSERT INTO identity_exchange_codes VALUES "
                "(?,?,?,?,?,?,?,NULL)",
                (_hash(exchange_code), ref, provider, intent, tenant_id,
                 fp, now + EXCHANGE_TTL_SECONDS))
    except LoginError as e:
        _audit("callback", provider if isinstance(provider, str) else "",
               f"fail:{e.code}")
        raise
    if outcome.get("rekeyed"):
        _audit("rekey", provider, "success", ref=ref,
               tenant_id=tenant_id)
    _audit("callback", provider,
           "success" if outcome.get("approved") else "pending",
           ref=ref, tenant_id=tenant_id)
    return {"exchange_code": exchange_code, "provider": provider,
            "intent": intent, "account_ref_prefix": ref[:12]}


def _legacy_rekey_open(now):
    raw = os.environ.get(LEGACY_REKEY_UNTIL_ENV, "")
    try:
        return float(raw) > now
    except (TypeError, ValueError):
        return False


def _upsert_identity(conn, ref, provider, intent, tenant_id, claims, now):
    """Returns {rekeyed, approved} for audit. Link intent upserts
    the session-tenant row (a different tenant's approved row is
    never touched; a fresh pending row is created for this
    tenant). Unknown identity lands pending."""
    name = claims.get("name")
    name = name[:128] if isinstance(name, str) else ""
    masked = _mask_email(claims.get("email"),
                         claims.get("email_verified"))
    existing = conn.execute(
        "SELECT tenant_id, status FROM login_identity_bindings "
        "WHERE account_ref_hash=?", (ref,)).fetchall()
    # Legacy SHA-256(sub) rekey (C5): google_identity only, single
    # legacy row, no new-hash conflict, no tombstone, inside the
    # env window. Multi-row/conflict/tombstone/expired window all
    # fall through to pending, never merge, never claim.
    if provider == "google_identity" and _legacy_rekey_open(now) \
            and not existing:
        legacy = hashlib.sha256(claims["sub"].encode()).hexdigest()
        tomb = conn.execute(
            "SELECT 1 FROM identity_legacy_tombstones "
            "WHERE legacy_hash=?", (legacy,)).fetchone()
        legacy_rows = [] if tomb else conn.execute(
            "SELECT tenant_id, status FROM login_identity_bindings "
            "WHERE account_ref_hash=? AND provider IN "
            "('google', 'google_identity')", (legacy,)).fetchall()
        if len(legacy_rows) == 1:
            link_tenant = tenant_id if intent == "link" else None
            conn.execute(
                "UPDATE login_identity_bindings SET "
                "account_ref_hash=?, provider=?, "
                "tenant_id=COALESCE(tenant_id, ?), updated_at=? "
                "WHERE account_ref_hash=?",
                (ref, provider, link_tenant, now, legacy))
            conn.execute(
                "INSERT INTO identity_legacy_tombstones VALUES (?,?,?)",
                (legacy, ref, now))
            legacy_tenant = legacy_rows[0][0]
            if intent == "link" and tenant_id and \
                    legacy_tenant not in (None, tenant_id):
                # Rekey preserves the legacy tenant; the link
                # tenant still gets its own pending row.
                conn.execute(
                    "INSERT INTO login_identity_bindings VALUES "
                    "(?,?,?,?,?,?,?,?,?)",
                    (ref, provider, tenant_id, None, "pending", name,
                     masked, now, now))
                return {"rekeyed": True, "approved": False}
            return {"rekeyed": True,
                    "approved": legacy_rows[0][1] == "approved"}
    if existing:
        if intent == "link" and tenant_id:
            same = [r for r in existing if r[0] == tenant_id]
            if same:
                conn.execute(
                    "UPDATE login_identity_bindings SET updated_at=? "
                    "WHERE account_ref_hash=? AND tenant_id=?",
                    (now, ref, tenant_id))
                return {"rekeyed": False,
                        "approved": same[0][1] == "approved"}
            null_pending = [r for r in existing
                            if r[0] is None and r[1] == "pending"]
            if null_pending:
                # Claim the unassigned pending row for this tenant
                # instead of forking a second pending row.
                conn.execute(
                    "UPDATE login_identity_bindings SET tenant_id=?, "
                    "provider=?, display_name=?, email_masked=?, "
                    "updated_at=? WHERE account_ref_hash=? "
                    "AND tenant_id IS NULL AND status='pending'",
                    (tenant_id, provider, name, masked, now, ref))
                return {"rekeyed": False, "approved": False}
            conn.execute(
                "INSERT INTO login_identity_bindings VALUES "
                "(?,?,?,?,?,?,?,?,?)",
                (ref, provider, tenant_id, None, "pending", name,
                 masked, now, now))
            return {"rekeyed": False, "approved": False}
        conn.execute(
            "UPDATE login_identity_bindings SET updated_at=? "
            "WHERE account_ref_hash=?", (now, ref))
        return {"rekeyed": False,
                "approved": any(r[1] == "approved" for r in existing)}
    conn.execute(
        "INSERT INTO login_identity_bindings VALUES (?,?,?,?,?,?,?,?,?)",
        (ref, provider, tenant_id if intent == "link" else None,
         None, "pending", name, masked, now, now))
    return {"rekeyed": False, "approved": False}


def exchange(exchange_code, desktop_pubkey, challenge, signature,
             now=None):
    """C2: one-time, desktop-bound, challenge-bound. Link intent
    never mints a session (status linked/pending). Login intent:
    approved binding -> Hub session; approved in multiple
    tenants without a tenant pin -> ambiguous refuse; role NULL
    or outside the allowlist refuses (never defaults admin)."""
    provider = ""
    try:
        _require_str(exchange_code)
        fp = _verify_desktop(desktop_pubkey, challenge, signature)
        now = time.time() if now is None else now
        with db.connect() as conn:
            ensure_schema(conn)
            row = conn.execute(
                "SELECT account_ref_hash, provider, intent, tenant_id, "
                "desktop_pubkey_hash, expires_at, consumed_at FROM "
                "identity_exchange_codes WHERE code_hash=?",
                (_hash(exchange_code),)).fetchone()
            if row is None or row[4] != fp or row[6] is not None \
                    or row[5] <= now:
                raise LoginError("login_exchange_refused", 403)
            ref, provider, intent, tenant_pin = row[0], row[1], row[2], row[3]
            _consume_challenge(conn, challenge, "exchange", provider,
                               intent, None, exchange_code, now)
            cur = conn.execute(
                "UPDATE identity_exchange_codes SET consumed_at=? WHERE "
                "code_hash=? AND desktop_pubkey_hash=? AND "
                "consumed_at IS NULL AND expires_at>?",
                (now, _hash(exchange_code), fp, now))
            if cur.rowcount != 1:
                raise LoginError("login_exchange_refused", 403)
            bindings = conn.execute(
                "SELECT tenant_id, role, status FROM "
                "login_identity_bindings WHERE account_ref_hash=?",
                (ref,)).fetchall()
        # Consumption committed above; decision refusals below do
        # not resurrect the exchange code or challenge.
        if intent == "link":
            mine = [b for b in bindings if b[0] == tenant_pin]
            status = "linked" if mine and mine[0][2] == "approved" \
                else "pending"
            _audit("exchange", provider, status, ref=ref,
                   tenant_id=tenant_pin)
            return {"status": status, "provider": provider,
                    "tenant_id": tenant_pin, "session_token": None}
        approved = [b for b in bindings
                    if b[2] == "approved" and b[0] is not None]
        if tenant_pin is not None:
            approved = [b for b in approved if b[0] == tenant_pin]
        elif len({b[0] for b in approved}) > 1:
            raise LoginError("login_exchange_ambiguous_tenant", 409)
        if not approved:
            _audit("exchange", provider, "pending", ref=ref,
                   tenant_id=tenant_pin)
            return {"status": "pending", "provider": provider,
                    "session_token": None}
        tenant_id, role = approved[0][0], approved[0][1]
        if role not in ROLES:
            raise LoginError("identity_role_missing", 403)
        from app import browser_sessions
        token, csrf, _ = browser_sessions.create_session(
            tenant_id, role=role)
    except LoginError as e:
        _audit("exchange", provider, f"fail:{e.code}")
        raise
    _audit("exchange", provider, "success", ref=ref, tenant_id=tenant_id)
    return {"status": "approved", "provider": provider,
            "tenant_id": tenant_id, "role": role,
            "session_token": token, "csrf_token": csrf}


def approve(ref, tenant_id, role="tenant_admin", now=None):
    """Owner approval (C4a): only a pending row that is unassigned
    or already this tenant's may be approved into the caller's
    tenant, with an allowlisted role. Cross-tenant pending rows
    are never claimable here."""
    try:
        _require_str(ref, "identity_ref_invalid")
        _require_str(tenant_id)
        _require_str(role, "identity_role_invalid")
        if not tenant_id:
            raise LoginError("identity_tenant_invalid", 400)
        if role not in ROLES:
            raise LoginError("identity_role_invalid", 400)
        now = time.time() if now is None else now
        conflict = False
        with db.connect() as conn:
            ensure_schema(conn)
            rows = conn.execute(
                "SELECT tenant_id, status, provider FROM "
                "login_identity_bindings WHERE account_ref_hash=?",
                (ref,)).fetchall()
            candidates = [r for r in rows if r[1] == "pending"
                          and (r[0] is None or r[0] == tenant_id)]
            if not candidates:
                if any(r[1] == "pending" for r in rows):
                    raise LoginError(
                        "identity_cross_tenant_refused", 403)
                raise LoginError("identity_not_pending", 409)
            # Prefer this tenant's own pending row over the
            # unassigned one.
            chosen = next((r for r in candidates if r[0] == tenant_id),
                          candidates[0])
            provider = chosen[2]
            try:
                cur = conn.execute(
                    "UPDATE login_identity_bindings SET tenant_id=?, "
                    "role=?, status='approved', updated_at=? WHERE "
                    "account_ref_hash=? AND status='pending' "
                    "AND tenant_id IS ?",
                    (tenant_id, role, now, ref, chosen[0]))
            except sqlite3.IntegrityError:
                conflict = True
                cur = None
            if conflict or cur.rowcount != 1:
                raise LoginError("identity_not_pending", 409)
            # Approving this tenant's row retires any leftover
            # unassigned pending claim for the same identity.
            conn.execute(
                "DELETE FROM login_identity_bindings WHERE "
                "account_ref_hash=? AND status='pending' "
                "AND tenant_id IS NULL", (ref,))
    except LoginError as e:
        _audit("approve", "", f"fail:{e.code}", ref=ref,
               tenant_id=tenant_id if isinstance(tenant_id, str) else None)
        raise
    _audit("approve", provider, "success", ref=ref, tenant_id=tenant_id)
    return {"approved": True, "tenant_id": tenant_id, "role": role}


def list_pending(tenant_id):
    """Owner view: pending rows unassigned or this tenant's.
    Full ref (the approve handle) + provider + masked email;
    other tenants' pending rows are invisible."""
    _require_str(tenant_id)
    with db.connect() as conn:
        ensure_schema(conn)
        rows = conn.execute(
            "SELECT account_ref_hash, provider, tenant_id, "
            "email_masked, display_name, created_at FROM "
            "login_identity_bindings WHERE status='pending' AND "
            "(tenant_id IS NULL OR tenant_id=?) ORDER BY created_at",
            (tenant_id,)).fetchall()
    return [{"account_ref_hash": r[0], "provider": r[1],
             "tenant_id": r[2], "email_masked": r[3],
             "display_name": r[4], "created_at": r[5]} for r in rows]


def unlink(ref, tenant_id, now=None):
    """C4: back to pending + revoke that tenant's sessions."""
    try:
        _require_str(ref, "identity_ref_invalid")
        _require_str(tenant_id)
        now = time.time() if now is None else now
        with db.connect() as conn:
            ensure_schema(conn)
            row = conn.execute(
                "SELECT provider FROM login_identity_bindings WHERE "
                "account_ref_hash=? AND tenant_id=?",
                (ref, tenant_id)).fetchone()
            cur = conn.execute(
                "UPDATE login_identity_bindings SET tenant_id=NULL, "
                "role=NULL, status='pending', updated_at=? WHERE "
                "account_ref_hash=? AND tenant_id=?",
                (now, ref, tenant_id))
            if cur.rowcount != 1:
                raise LoginError("identity_not_found", 404)
            provider = row[0] if row else ""
    except LoginError as e:
        _audit("unlink", "", f"fail:{e.code}", ref=ref,
               tenant_id=tenant_id if isinstance(tenant_id, str) else None)
        raise
    from app import browser_sessions
    browser_sessions.revoke_all(tenant_id, reason="identity_unlink")
    _audit("unlink", provider, "success", ref=ref, tenant_id=tenant_id)
    return {"unlinked": True}
