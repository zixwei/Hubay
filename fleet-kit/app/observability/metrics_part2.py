ALERTS = AlertDedup()

# --- structured log sanitize: same caliber as client #419 ---
# Pipeline, not per-variant patches (B2): multi-layer unescape to a
# stable detection form, then whole-header opaque redaction,
# sensitive-key whole-value redaction (JSON / escaped JSON / camel /
# underscore / hyphen / compound keys), bare schemes, URL userinfo,
# JWT and long-opaque fallbacks. Baseline words (design, author,
# keyboard, signal) are not redacted: no bare "auth"/"sig" stem
# matches inside a longer word.
_HEADER_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|authentication|"
    r"www-authenticate|cookie|set-cookie|cookie2|set-cookie2|"
    r"x-agent-key|x-api-key|api-key|agent-key)"
    r"(\s*[:=]\s*|\s+)[^\r\n]*")
# B2 root fix at the key-normalization layer (same normalization
# as envelope secret scan): split the key on camel/underscore/
# hyphen/dot into parts once; sensitive when any part is a stem
# or a consecutive-part join is a compound. Camel compounds
# (myToken, authToken, tokenValue, csrfToken, sessionId) redact;
# single-part baselines (design, author, keyboard, signal,
# tokenizer, secretary) do not.
_SENSITIVE_PARTS = frozenset({
    "token", "secret", "password", "passwd", "pwd", "credential",
    "credentials", "session", "csrf", "xsrf", "totp", "hmac",
    "nonce", "signature", "assertion", "jwt", "bearer",
    "tokens", "secrets", "passwords", "cookies",
    "authorization", "cookie",
})
_SENSITIVE_COMPOUNDS = frozenset({
    "apikey", "accesskey", "privatekey", "secretkey",
    "signingkey", "encryptionkey", "clientsecret", "accesstoken",
    "refreshtoken", "sessiontoken", "sessionid", "sshkey",
    "masterkey", "bearertoken", "tokenvalue", "secretvalue",
    "passwordhash", "authorizationheader", "agentkey",
    "connectcode", "connectkey", "authcode",
})
# Exact joined names that are credentials in a query/log line
# (Caddy access-log lesson: ?key=... leaked verbatim). Exact
# match only: status_code/error_code/keyboard/monkey stay clean.
_SENSITIVE_EXACT = frozenset({"key", "code"})
_KV_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"([\"']?[A-Za-z_][A-Za-z0-9_.-]*[\"']?)"
    r"(\s*[:=]\s*)"
    # B2(c): a quoted value followed by :/= quoted pairs is one
    # chained value, never a value plus an unscanned remainder
    # (msg="token":"<v>", token="design":"<v>"). The rescan in
    # _redact_kv judges each chained key; non-sensitive chains
    # reconstruct verbatim.
    r"((?:\{[^{}]*\}|\[[^\[\]]*\]|\"[^\"]*\"|'[^']*'"
    r"|[^\s,;}\]]+)"
    # B2(d): the chained remainder after any first value form
    # is part of the same value, whatever atom follows each
    # separator (quoted/object/array/unquoted, repeated
    # separators, whitespace-quoted remainder). The chain
    # stops at comma/semicolon, so normal JSON/query pairs
    # are never swallowed; every iteration consumes a
    # separator or a quoted atom, never empty.
    r"(?:(?:\s*[:=])+\s*"
    r"(?:\{[^{}]*\}|\[[^\[\]]*\]|\"[^\"]*\"|'[^']*'"
    r"|[^\s,;}\]]+)"
    r"|\s+(?:\"[^\"]*\"|'[^']*')"
    r"|\s*[}\]]+(?=(?:\s*[:=])+\s*\S))*)")
# B2(c) sensitive-first quoted-pair scan: a quoted sensitive key
# pair is judged before any generic outer match can consume the
# quoted key as its value (msg="token":"<v>"). Non-sensitive
# quoted pairs advance one character so a sensitive pair nested
# inside/after them is still found (msg="a":"token":"<v>").
_QUOTED_KV_RE = re.compile(
    r"([\"'])([^\"'\r\n]{1,80}?)\1"
    r"(\s*[:=]\s*)"
    r"(\{[^{}]*\}|\[[^\[\]]*\]|\"[^\"]*\"|'[^']*'"
    r"|[^\s,;}\]]+)")
# B2(d): chained remainder after a sensitive quoted pair
# (msg="token":"a":"<v>"): redacting only the first quoted
# value left the remainder unscanned. The sensitive branch
# consumes the whole chain -- repeated :/= separators plus
# quoted/object/array/unquoted atoms, whitespace-quoted
# atoms, and stray closers of a nested object/array value
# when a separator chain follows them. Consumption happens
# only on the sensitive branch, so non-sensitive chains keep
# the advance-one scan (no quadratic rescan of a long chain)
# and comma/semicolon-separated pairs are never swallowed.
_CHAIN_RE = re.compile(
    r"(?:(?:\s*[:=])+\s*"
    r"(?:\{[^{}]*\}|\[[^\[\]]*\]|\"[^\"]*\"|'[^']*'"
    r"|[^\s,;}\]]+)"
    r"|\s+(?:\"[^\"]*\"|'[^']*')"
    r"|\s*[}\]]+(?=(?:\s*[:=])+\s*\S))")


def _key_parts(key):
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", spaced)
    return [part for part in
            re.split(r"[^A-Za-z0-9]+", spaced.lower()) if part]


def _is_sensitive_key(key):
    parts = _key_parts(key.strip("\"'"))
    if any(part in _SENSITIVE_PARTS for part in parts):
        return True
    # B2(a) root fix at the normalization layer: the joined key
    # itself is a candidate, so a single lowercase concatenated
    # part (apikey=, accesstoken=) hits the compound set exactly
    # like its camel/underscore spellings. Explicit compounds
    # also match as a substring of the joined key (apikeyid,
    # useraccesstoken); stems never substring-match, so the
    # baselines tokenizer/secretary/monkey/keyboard stay verbatim.
    joined = "".join(parts)
    if joined in _SENSITIVE_EXACT:
        return True
    if joined in _SENSITIVE_COMPOUNDS:
        return True
    joins = {"".join(parts[i:j])
             for i in range(len(parts))
             for j in range(i + 1, len(parts) + 1)}
    if joins & _SENSITIVE_COMPOUNDS:
        return True
    return any(compound in joined
               for compound in _SENSITIVE_COMPOUNDS)


def _redact_kv(match, _depth=0):
    if _is_sensitive_key(match.group(1)):
        return match.group(1) + match.group(2) + "[redacted]"
    # B2(b) root fix, one pipeline: a non-sensitive outer pair
    # must not swallow a nested sensitive pair in its value
    # (msg=token=..., url=...?token=..., a=1&token=...,
    # {"msg": "token=..."}). Rescan the value with bounded
    # recursion; each level scans a strictly shorter string.
    if _depth >= 8:
        # Fail closed at the rescan cap: an unscanned deep
        # remainder is redacted, never returned verbatim.
        return match.group(1) + match.group(2) + "[redacted]"
    value = match.group(3)
    rescanned = _KV_RE.sub(
        lambda inner: _redact_kv(inner, _depth + 1), value)
    return match.group(1) + match.group(2) + rescanned


_BARE_SCHEME_RE = re.compile(
    r"(?i)\b(Bearer|Basic|Digest|Negotiate|NTLM|Token|ApiKey)"
    r"\s+[A-Za-z0-9._~+/=-]{8,}")
_URL_USERINFO_RE = re.compile(r"(://)[^/@\s:]+:[^/@\s]+@")
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)")
_CONNECT_STRING_RE = re.compile(
    r"octopus-connect:v\d+:[A-Za-z0-9._~+/=-]+")
_LONG_OPAQUE_RE = re.compile(
    r"\b(?=[A-Za-z0-9._~+/=-]{32,}\b)"
    r"(?=[A-Za-z0-9._~+/=-]*[A-Za-z])"
    r"(?=[A-Za-z0-9._~+/=-]*[0-9])[A-Za-z0-9._~+/=-]{32,}\b")
def _redact_quoted_pairs(text):
    out = []
    pos = 0
    while True:
        match = _QUOTED_KV_RE.search(text, pos)
        if match is None:
            out.append(text[pos:])
            return "".join(out)
        if _is_sensitive_key(match.group(2)):
            out.append(text[pos:match.start()])
            out.append(match.group(1) + match.group(2)
                       + match.group(1) + match.group(3)
                       + "[redacted]")
            # B2(d): consume the chained remainder whole;
            # it is part of the sensitive value, never an
            # unscanned tail.
            pos = match.end()
            while True:
                chain = _CHAIN_RE.match(text, pos)
                if chain is None or chain.end() == pos:
                    break
                pos = chain.end()
        else:
            # Advance one character, not past the pair: the
            # quoted key/value may contain or precede a nested
            # sensitive pair that a whole-pair skip would hide.
            out.append(text[pos:match.start() + 1])
            pos = match.start() + 1


_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\ufeff]")
_UNICODE_ESCAPE_RE = re.compile(r"\\u([0-9a-fA-F]{4})")
_HEX_ESCAPE_RE = re.compile(r"\\x([0-9a-fA-F]{2})")
_PERCENT_RE = re.compile(r"%([0-9a-fA-F]{2})")


def _percent_decode_printable(match):
    code = int(match.group(1), 16)
    # B2(c): percent-encoded structural delimiters decode in the
    # same unescape layer as %22/%3A/%3D already did, so a query
    # pair cannot stay glued to %3F/%26/%23/%2F and dodge the KV
    # lookbehind. Printable ASCII only: control bytes (e.g. %0A)
    # are never minted into the log line.
    return chr(code) if 0x20 <= code <= 0x7E else match.group(0)


def _unescape_layers(text):
    out = _ZERO_WIDTH_RE.sub("", text)
    for _ in range(4):
        before = out
        out = _UNICODE_ESCAPE_RE.sub(
            lambda m: chr(int(m.group(1), 16)), out)
        out = _HEX_ESCAPE_RE.sub(
            lambda m: chr(int(m.group(1), 16)), out)
        out = _PERCENT_RE.sub(_percent_decode_printable, out)
        out = (out.replace('\\"', '"').replace("\\'", "'")
               .replace("\\/", "/")
               .replace("&quot;", '"').replace("&#34;", '"')
               .replace("&#x22;", '"').replace("&apos;", "'"))
        if out == before:
            break
    return out


def sanitize_log_text(text):
    """Whole-header opaque + sensitive-key whole-value redaction,
    #419 caliber. Never returns secret originals; any input type."""
    out = _unescape_layers(str(text if text is not None else ""))
    out = _PEM_RE.sub("[redacted]", out)
    out = _CONNECT_STRING_RE.sub("[redacted]", out)
    out = _HEADER_RE.sub(
        lambda m: m.group(1) + m.group(2) + "[redacted]", out)
    out = _redact_quoted_pairs(out)
    out = _KV_RE.sub(_redact_kv, out)
    out = _BARE_SCHEME_RE.sub(lambda m: m.group(1) + " [redacted]", out)
    out = _URL_USERINFO_RE.sub(r"\1[redacted]@", out)
    out = _JWT_RE.sub("[redacted]", out)
    out = _LONG_OPAQUE_RE.sub("[redacted]", out)
    # Final layer: the standalone secret scanner (app.secret_scan),
    # wired in by the 2026-12-27 backend audit fix. Catches shapes
    # the KV rules miss (vendor token prefixes, private-key blocks,
    # camelCase assignments); same [redacted] caliber, no originals.
    from app.secret_scan import redact_text
    out = redact_text(out)
    return out[:4000]


# --- request context (design 3.2/3.3 phase 2) ---
# Formatter fields existed but nothing populated them. Middleware
# sets contextvars at the HTTP boundary; formatter reads them when
# the record carries no explicit extra. traceparent is validated
# (W3C: version-traceid-spanid-flags, lowercase hex); invalid or
# all-zero ids are dropped, never echoed or logged as-is.
_REQUEST_ID = contextvars.ContextVar("hub_request_id", default=None)
_TRACE_ID = contextvars.ContextVar("hub_trace_id", default=None)
_TRACEPARENT = contextvars.ContextVar("hub_traceparent", default=None)
_CORRELATION_ID = contextvars.ContextVar(
    "hub_correlation_id", default=None)
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# #yahj8m impl C: correlation_id is the fleet attempt identity
# task_id#attempt (protocol correlation_id()), same shape as
# ATTEMPT_ID_PATTERN in main.py. Anything else is dropped, never
# echoed or logged (a free-form header must not mint log fields
# or smuggle a credential-shaped value into the log line).
_CORRELATION_ID_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}#[0-9]{1,6}$")
_ATTEMPT_PATH_RE = re.compile(r"^/fleet/attempts/([^/]+)(?:/|$)")


def validate_correlation_id(value):
    """Return the correlation id if task#attempt shaped, else None."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    return candidate if _CORRELATION_ID_RE.match(candidate) else None


def bind_correlation_id(value):
    """Bind a validated correlation id to the log context.
    Returns the contextvars token, or None when invalid (context
    untouched). Callers inside a request need not reset: the
    middleware token reset restores the pre-request value."""
    valid = validate_correlation_id(value)
    if valid is None:
        return None
    return _CORRELATION_ID.set(valid)
_TRACEPARENT_RE = re.compile(
    r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def parse_traceparent(value):
    """Return (traceparent, trace_id) or (None, None)."""
    if not isinstance(value, str):
        return None, None
    match = _TRACEPARENT_RE.match(value.strip())
    if not match:
        return None, None
    version, trace_id, span_id, _flags = match.groups()
    if version == "ff" or trace_id == "0" * 32 \
            or span_id == "0" * 16:
        return None, None
    return value.strip(), trace_id


def current_request_context():
    return {"request_id": _REQUEST_ID.get(),
            "trace_id": _TRACE_ID.get(),
            "traceparent": _TRACEPARENT.get(),
            "correlation_id": _CORRELATION_ID.get()}


class RequestContextMiddleware:
    """X-Request-Id generate/echo + traceparent accept/echo.

    Fail-open: context plumbing never breaks a request. Client
    request ids are shape-validated (no control chars, bounded)
    before echo/log; anything else is replaced with a fresh UUID.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {}
        for raw_name, raw_value in scope.get("headers") or []:
            try:
                headers[raw_name.decode("latin-1").lower()] = \
                    raw_value.decode("latin-1")
            except Exception:
                continue
        incoming = headers.get("x-request-id", "").strip()
        request_id = incoming if _REQUEST_ID_RE.match(incoming) \
            else str(uuid.uuid4())
        traceparent, trace_id = parse_traceparent(
            headers.get("traceparent"))
        correlation_id = validate_correlation_id(
            headers.get("x-correlation-id"))
        if correlation_id is None:
            # Derive from /fleet/attempts/{attempt_id}/... so the
            # chain is populated even when the client sends no
            # header. ASGI path may carry %23 for '#'.
            match = _ATTEMPT_PATH_RE.match(scope.get("path") or "")
            if match:
                from urllib.parse import unquote
                correlation_id = validate_correlation_id(
                    unquote(match.group(1)))
        tokens = (_REQUEST_ID.set(request_id),
                  _TRACE_ID.set(trace_id),
                  _TRACEPARENT.set(traceparent),
                  _CORRELATION_ID.set(correlation_id))

        async def echo(message):
            if message["type"] == "http.response.start":
                out = [(k, v) for k, v in message.get("headers", [])
                       if k.lower() not in (b"x-request-id",
                                            b"traceparent",
                                            b"x-correlation-id")]
                out.append((b"x-request-id",
                            request_id.encode("latin-1")))
                if traceparent:
                    out.append((b"traceparent",
                                traceparent.encode("latin-1")))
                # Echo the context value at response time: a
                # handler may have bound a more specific attempt
                # (e.g. claim creating task#n) during the request.
                bound = _CORRELATION_ID.get()
                if bound:
                    out.append((b"x-correlation-id",
                                bound.encode("latin-1")))
                message = dict(message, headers=out)
            await send(message)

        try:
            await self.app(scope, receive, echo)
        finally:
            _REQUEST_ID.reset(tokens[0])
            _TRACE_ID.reset(tokens[1])
            _TRACEPARENT.reset(tokens[2])
            _CORRELATION_ID.reset(tokens[3])


