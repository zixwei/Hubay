# --- provider config / transport ------------------------------------

def provider_config(provider):
    if provider not in PROVIDERS:
        raise OAuthError("oauth_provider_unknown", 404)
    prefix = f"OCTOPUS_OAUTH_{provider.upper()}_"
    cfg = dict(_DEFAULTS[provider])
    cfg["client_id"] = os.environ.get(prefix + "CLIENT_ID", "")
    cfg["client_secret"] = os.environ.get(prefix + "CLIENT_SECRET", "")
    cfg["redirect_uri"] = os.environ.get(prefix + "REDIRECT_URI", "")
    if provider in GOOGLE_FAMILY and provider != "google":
        # Shared Hub client fallback (C1: secret only in Hub env);
        # redirect stays per logical provider, never inherited.
        cfg["client_id"] = cfg["client_id"] or os.environ.get(
            "OCTOPUS_OAUTH_GOOGLE_CLIENT_ID", "")
        cfg["client_secret"] = cfg["client_secret"] or os.environ.get(
            "OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET", "")
    # B-C4/C6 r2: auth/token/revoke URLs are pinned in code
    # too; env can never redirect the secret-bearing exchange
    # to another host. Scope likewise pinned: an env override
    # must never widen a logical provider into a scope union.
    for field in ("auth_url", "token_url", "revoke_url", "scope"):
        cfg[field] = _DEFAULTS[provider][field]
    # B-C7 r3: a recorded rollback is real state consumed
    # here, not an audit-only success. Inside the window the
    # active secret becomes the old Hub-env secret (hash must
    # match the switch row); if that env value is missing or
    # mismatched the config is flagged and _exchange refuses
    # explicitly instead of silently using the new secret.
    cfg["secret_rolled_back"] = False
    cfg["secret_rollback_unconfigured"] = False
    row = _switch_row(provider)
    if row is not None and row[3] is not None \
            and rollback_allowed(row[0]):
        cfg["secret_rolled_back"] = True
        old_secret = _old_secret_env(provider)
        if old_secret and _hash(old_secret) == row[1]:
            cfg["client_secret"] = old_secret
        else:
            cfg["secret_rollback_unconfigured"] = True
    return cfg


def _old_secret_env(provider):
    """Pinned old-secret env name (B-C7): per-provider
    OCTOPUS_OAUTH_<P>_CLIENT_SECRET_OLD, with the shared
    Google client fallback for the logical providers."""
    old_secret = os.environ.get(
        f"OCTOPUS_OAUTH_{provider.upper()}_CLIENT_SECRET_OLD", "")
    if not old_secret and provider in GOOGLE_FAMILY \
            and provider != "google":
        old_secret = os.environ.get(
            "OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET_OLD", "")
    return old_secret


def provider_status(provider):
    """C5 unconfigured state: client greys the button with this
    wording instead of offering a click that errors."""
    cfg = provider_config(provider)
    configured = bool(cfg["client_id"] and cfg["client_secret"]
                      and cfg["redirect_uri"])
    return {"provider": provider, "configured": configured,
            "message": "" if configured else
            f"未配置: 管理员尚未配置 {provider} OAuth, 暂不可连接"}


def _default_transport(method, url, headers, form):
    # Provider endpoints come from the catalog/env; still revalidate
    # at call time so a poisoned endpoint cannot reach private or
    # metadata space with the client secret attached.
    check_outbound_url(url, purpose="oauth_provider")
    data = urllib.parse.urlencode(form).encode() if form else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers)
    try:
        with open_no_redirect(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except Exception:
            return exc.code, {}


# Injectable for tests; production default never logs form values.
transport = _default_transport


def _exchange(provider, cfg, form, _allow_old=True):
    if cfg.get("secret_rollback_unconfigured"):
        # Rolled back on record but the old secret is not in
        # Hub env (or does not match the switch row): refuse
        # loudly, never fall through to the new secret and
        # report a rollback that did not happen (B-C7 r3).
        raise OAuthError("oauth_secret_rollback_not_configured",
                         503)
    headers = {"Content-Type": "application/x-www-form-urlencoded",
               "Accept": "application/json"}
    if provider == "notion":
        basic = base64.b64encode(
            f"{cfg['client_id']}:{cfg['client_secret']}".encode())
        headers["Authorization"] = "Basic " + basic.decode()
        headers["Notion-Version"] = "2022-06-28"
    else:
        form = {**form, "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"]}
    try:
        status, body = transport("POST", cfg["token_url"], headers,
                                 form)
    except urllib.error.HTTPError:
        # A provider HTTP response was received; not a lost reply.
        raise OAuthError("oauth_exchange_failed", 502)
    except (urllib.error.URLError, TimeoutError, ConnectionError,
            OSError):
        # Transport failure: the provider may already have acted
        # (e.g. rotated a refresh token) and the reply was lost.
        # Callers must treat this as lost, never replay.
        raise OAuthError("oauth_exchange_lost", 502)
    if status != 200 or not isinstance(body, dict) \
            or not body.get("access_token"):
        # B-C7 dual-read: inside the 72h switch window only, a
        # failed exchange with the new secret retries once with
        # the old Hub-env secret. Outside the window the old
        # secret is dead and never retried (no rollback).
        auth_failure = status in (400, 401) and isinstance(
            body, dict) and body.get("error") in ("invalid_client", "unauthorized_client")
        if _allow_old and auth_failure:
            old_secret = _old_secret_env(provider)
            if old_secret and old_secret != cfg["client_secret"] \
                    and secret_accepted(provider, old_secret):
                retry_cfg = {**cfg, "client_secret": old_secret}
                return _exchange(provider, retry_cfg, form,
                                 _allow_old=False)
        raise OAuthError("oauth_exchange_failed", 502)
    return body


def _check_granted_scope(provider, body):
    raw_scope = body.get("scope")
    if raw_scope is not None and not isinstance(raw_scope, str):
        raise OAuthError("oauth_scope_invalid", 403)
    granted = set((raw_scope or "").split())
    # Ceiling applies to every provider, Notion included: its
    # pinned set is empty, so any granted scope exceeds it
    # (B-C4/C6 r3). A missing scope fails the required check
    # for every Google-family provider, at callback and at
    # refresh alike; Notion passes only with empty scope.
    ceiling = _PINNED_SCOPE[provider]
    if not granted.issubset(ceiling):
        raise OAuthError("oauth_scope_exceeded", 403)
    required = _REQUIRED_SCOPE[provider]
    if not required.issubset(granted):
        raise OAuthError("oauth_scope_missing", 403)


def _resolve_account(provider, body):
    """Stable account id or None; never a token hash."""
    if provider == "notion":
        for field in ("workspace_id", "bot_id"):
            value = body.get(field)
            if isinstance(value, str) and value:
                return value
        owner = body.get("owner")
        if isinstance(owner, dict):
            user = owner.get("user")
            if isinstance(user, dict) and user.get("id"):
                return str(user["id"])
        return None
    id_token = body.get("id_token")
    if isinstance(id_token, str) and id_token.count(".") == 2:
        payload = id_token.split(".")[1]
        try:
            claims = json.loads(base64.urlsafe_b64decode(
                payload + "=" * (-len(payload) % 4)).decode())
        except Exception:
            return None
        sub = claims.get("sub")
        if not sub:
            return None
        if provider != "youtube":
            return str(sub)
        # Exclusive channel identity (plan section 3): resolve the
        # channel Hub-side with the fresh access token; the token
        # itself is never returned or logged.
        try:
            status, channels = transport(
                "GET",
                "https://www.googleapis.com/youtube/v3/channels"
                "?part=id&mine=true",
                {"Authorization": "Bearer " + body["access_token"],
                 "Accept": "application/json"}, None)
        except Exception:
            return None
        items = channels.get("items") if isinstance(
            channels, dict) else None
        if status != 200 or not items or not items[0].get("id"):
            return None
        return f"youtube-channel:{items[0]['id']}"
    return None


