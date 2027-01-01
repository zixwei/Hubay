# --- key material ---------------------------------------------------

def _master_keys():
    raw = os.environ.get("OCTOPUS_OAUTH_MASTER_KEYS", "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            keys = {}
            for version, encoded in parsed.items():
                key = base64.urlsafe_b64decode(
                    encoded + "=" * (-len(encoded) % 4))
                if len(key) != 32:
                    raise ValueError("key length")
                keys[int(version)] = key
            if not keys:
                raise ValueError("empty")
            return keys
        except Exception:
            raise OAuthError("oauth_key_config_invalid", 503)
    # Fallback only when the env is absent entirely: the vault
    # master key as version 1. A present-but-unknown version never
    # falls back (see _decrypt).
    from app import secret_vault
    return {1: secret_vault.current_master_key()}


def _current_key_version(keys=None):
    keys = keys or _master_keys()
    return max(keys)


def _encrypt(tenant, provider, account, payload, version=None):
    keys = _master_keys()
    version = version or _current_key_version(keys)
    if version not in keys:
        raise OAuthError("oauth_reauth_required", 409)
    nonce = secrets.token_bytes(12)
    aad = f"{tenant}|{provider}|{account}".encode()
    ct = AESGCM(keys[version]).encrypt(
        nonce, json.dumps(payload).encode(), aad)
    # base64 TEXT at rest: the storage pool coerces BLOB reads to
    # tolerant text, so binary envelopes must not ride BLOB columns.
    return base64.urlsafe_b64encode(nonce + ct).decode(), version


def _decrypt(tenant, provider, account, envelope, version):
    keys = _master_keys()
    if version not in keys:
        raise OAuthError("oauth_reauth_required", 409)
    aad = f"{tenant}|{provider}|{account}".encode()
    try:
        raw = base64.urlsafe_b64decode(
            envelope + "=" * (-len(envelope) % 4))
        plain = AESGCM(keys[version]).decrypt(raw[:12], raw[12:], aad)
    except InvalidTag:
        raise OAuthError("oauth_reauth_required", 409)
    return json.loads(plain.decode())


