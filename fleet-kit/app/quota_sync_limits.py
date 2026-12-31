# Part of quota_sync.py (constants/provider-unit gate/secret shapes/time/amount); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
SOURCES = ("official_api", "official_dashboard_export",
           "authorized_connector", "manual_verified")
MAX_ROWS = 200
MAX_AMOUNT = 10 ** 15
MAX_TEXT = 128
# Split stop-loss (2026-12-20): provider/unit positive charset
# allowlist. Display labels only -- never a path, key, or
# command -- so "." / "/" carry no traversal meaning here.
_PROVIDER_UNIT_MAX = {"provider": 64, "unit": 32}
_PROVIDER_UNIT_RE = re.compile(r"^[A-Za-z0-9 ._()/\-]+$")


def _provider_unit_format_ok(name, value):
    """Positive charset gate for provider/unit: ASCII letters,
    digits, space, . _ - / ( ) only, provider <= 64 / unit
    <= 32 chars, empty legal. Leading/trailing space is
    non-conforming (the write path strips, so a stored padded
    value never came through it). Every operator (= : fullwidth
    forms), leet glyph (@ $ ! |), quote, and non-ASCII character
    is outside the set by construction."""
    if not isinstance(value, str):
        return False
    if value == "":
        return True
    return (len(value) <= _PROVIDER_UNIT_MAX[name]
            and value == value.strip()
            and _PROVIDER_UNIT_RE.match(value) is not None)
FUTURE_SKEW = timedelta(minutes=5)
# Matched against separator-normalized keys (lowercase, all
# non-alphanumerics stripped), so api_key / api-key / x-api-key
# spellings all collapse to a form containing "apikey". Bare "auth"
# and "pass" are deliberately not substring hints (they would
# false-positive "author" / "passage" / "compass"); auth/pass
# spellings are covered by the explicit compound hints below plus
# the segment rule in _secret_shaped_key, which catches the short
# aliases key/auth/pass/pswd/cred/pw as whole key segments (with
# any trailing digits stripped: pass2, auth2, key2) without
# rejecting "monkey", "keyboard", "credit", or "author".
_SECRET_HINTS = ("token", "secret", "password", "passwd",
                 "passphrase", "passcode", "passkey", "pwd",
                 "pswd", "pword", "cookie", "apikey", "credential",
                 "bearer", "privatekey", "session", "accesskey",
                 "secretkey", "signingkey", "encryptionkey",
                 "masterkey", "sessionkey", "userkey", "accountkey",
                 "clientkey", "serverkey", "servicekey", "sshkey",
                 "pgpkey", "gpgkey", "rsakey", "oauth",
                 "authorization", "authentication", "authenticator",
                 "authkey", "userpass", "loginpass", "dbpass",
                 "adminpass", "rootpass", "accountpass", "mailpass",
                 "webpass", "sitepass", "ftppass", "sshpass",
                 "wifipass", "usercred", "logincred", "accountcred")
_SECRET_KEY_SEGMENTS = {"key", "keys", "auth", "pass", "pswd",
                        "cred", "creds", "pw", "pin", "otp",
                        "passcode"}
# AWS access key id prefix family (AKIA long-term, ASIA session,
# plus the ABIA/ACCA/AGPA/AIDA/AIPA/ANPA/ANVA/APKA/AROA/ASCA
# resource prefixes). Letters may be split by a single separator
# and the 16-char suffix may be contiguous or grouped 4x4 / 8+8,
# so inner-space / A-K-I-A spellings match too, while descriptive
# multi-word refs (ASIA-PACIFIC-REGION-...) do not.
_AWS_PREFIXES = ("ABIA", "ACCA", "AGPA", "AIDA", "AIPA", "AKIA",
                 "ANPA", "ANVA", "APKA", "AROA", "ASCA", "ASIA")
_AWS_KEY_ID_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(r"[-_.\s]?".join(prefix) for prefix in _AWS_PREFIXES)
    + r")[-_.\s]?(?:[0-9A-Z]{16}"
      r"|(?:[0-9A-Z]{4}[-_.\s]){3}[0-9A-Z]{4}"
      r"|[0-9A-Z]{8}[-_.\s][0-9A-Z]{8})(?![A-Za-z0-9])")
# Strong secret shapes refused in provider/unit (design v2.6.1
# section 3). Extra-field values are not scanned (section 4);
# the same list drives read-path redaction of provider/unit, so
# a shape refused on write is never echoed from a direct-DB row.
_SECRET_VALUE_PATTERNS = (
    # Bearer <value> is screened by the subject-binding layer,
    # not a blanket pattern: "bearer token required" is a legit
    # note, "bearer abc12345" binds a value-shaped token.
    re.compile(r"(?i)-----begin [a-z ]*private key-----"),
    re.compile(r"\b(?:sk|rk|pk)[-_](?:live|test|proj)?[-_]?[A-Za-z0-9]{8,}"),
    re.compile(r"\bsk-(?:ant|proj)-[A-Za-z0-9_-]{8,}"),
    # R50 threshold decision: a PAT prefix itself is the shape,
    # any non-empty body rejects (ghp_abcd included), case-folded.
    re.compile(r"(?i)\bgh[pousr]_[A-Za-z0-9]+"),
    re.compile(r"(?i)\bgithub_pat_[A-Za-z0-9_]+"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    _AWS_KEY_ID_RE,
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bgl(?:pat|rt|so|cbt)[-_][A-Za-z0-9_-]{8,}"),  # GitLab
    re.compile(r"\bnpm[-_][A-Za-z0-9]{8,}"),
    re.compile(r"\bpypi[-_][A-Za-z0-9_-]{8,}"),
    re.compile(r"\bdo(?:p[-_]v1|o[-_]v1)[-_][A-Za-z0-9]{8,}"),  # DigitalOcean
    re.compile(r"\bdopt_[A-Za-z0-9]{8,}"),
    re.compile(r"\bhf[-_][A-Za-z0-9]{8,}"),  # Hugging Face
    re.compile(r"\bwhsec[-_][A-Za-z0-9]{8,}"),  # Stripe webhook secret
    re.compile(r"\bya29\.[A-Za-z0-9_-]{8,}"),  # Google OAuth token
    re.compile(r"\bSG\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"AWS4-HMAC"),
    # URL-embedded password: https://user:hunter2@example.com/x
    re.compile(r"://[^/@\s]*:[^/@\s]+@"),
    # Credential userinfo without a scheme: user:hunter2@host,
    # admin:hunter2@db.internal, user=hunter2@host.
    re.compile(r"(?<![A-Za-z0-9_.-])[^/@\s:=]{1,64}[:=][^/@\s]{1,128}@"
               r"[A-Za-z0-9.-]+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
               r"\.[A-Za-z0-9_-]{4,}"),  # JWT shape
)
_UUID_RE = re.compile(
    r"(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MAX_SCAN_DEPTH = 32


def _now():
    return datetime.now(timezone.utc)


def _ttl():
    """Snapshot TTL; env value clamped to 1..720 hours."""
    try:
        hours = float(os.environ.get("OCTOPUS_QUOTA_TTL_HOURS", "") or 24)
    except (ValueError, OverflowError):
        hours = 24.0
    if not math.isfinite(hours):
        hours = 24.0
    return timedelta(hours=max(1.0, min(720.0, hours)))


def _parse_ts(value):
    """Parse an ISO timestamp; naive/date-only means UTC (see module
    docstring). Returns an aware datetime or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _fmt_ts(dt):
    """Fixed-width UTC form: lexicographic order == instant order."""
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _amount_ok(value):
    # Bound before isfinite: isfinite(10**400) raises OverflowError.
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0 <= value <= MAX_AMOUNT
            and math.isfinite(value))


