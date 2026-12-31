# Part of quota_sync.py (prose binding/strong shapes/secret-shaped value); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _join_compound_subjects(text):
    text = re.sub(r"(?i)\bpass[^A-Za-z0-9]+(word|phrase|code|key)\b",
                  r"pass\1", text)
    text = re.sub(r"(?i)\b(api|private|access|secret|auth|master"
                  r"|signing|encryption|session)[^A-Za-z0-9]+key\b",
                  r"\1key", text)
    text = re.sub(r"(?i)\b(access|refresh|auth|id)"
                  r"[^A-Za-z0-9]+token\b", r"\1token", text)
    text = re.sub(r"(?i)\bclient[^A-Za-z0-9]+secret\b",
                  "clientsecret", text)
    text = re.sub(r"(?i)\bsession[^A-Za-z0-9]+cookie\b",
                  "cookie", text)
    text = re.sub(r"(?i)\bbearer[^A-Za-z0-9]+tokens?\b",
                  "bearer", text)
    return text


@lru_cache(maxsize=512)
def _prose_binding_hit(variant):
    """Prose binding (N2/N3). Explicit binding -- assignment
    (=, =>), quoted JSON colon, bare colon, or a copula
    (is/are/equals/was/为/是) -- refuses any non-empty token,
    redacted-placeholder spellings included (api_key=<redacted>
    refuses); an empty or pure-punctuation slot has no token
    and does not trigger. Adjacency (space/dash/pipe, optionally
    through one filler word) refuses only a structural value
    shape; pure-letter descriptive tokens pass (token banana,
    Secret Manager, token + CJK descriptive). The subject must
    be a whole token: tokenizer/monkey/author never trigger."""
    text = _join_compound_subjects(variant)
    # Explicit: subject [=|=>|:|copula] token, optionally with
    # filler words before the operator/copula separated by
    # any non-alphanumeric run (whitespace, hyphen,
    # underscore, dot, slash, parenthesis) and repeatable
    # (token_value=X, token string value = X, secret code is
    # X; B-BIND-R30), optionally a separator before the
    # operator (token-=X), optionally quoted on either side
    # ({"password": "X"}, {"token_value": "X"}).
    for m in re.finditer(
            r"(?i)(?<![A-Za-z0-9])(" + _SUBJECT_ALT + r")"
            r"(?![A-Za-z0-9])"
            r"(?:[^A-Za-z0-9]+(?:value|code|string|text)"
            r"(?![A-Za-z0-9]))*"
            r"[\s_.\-/]*[\"')\]]?\s*"
            r"(?:=>|=|:|is\b|are\b|equals\b|was\b|为|是)"
            r"\s*[\"']?([^\s\"']+)", text):
        if _bound_token(m.group(2)):
            return True
    # Adjacency: subject [space|dash|pipe] [filler] token.
    for m in re.finditer(
            r"(?i)(?<![A-Za-z0-9])(" + _SUBJECT_ALT + r")"
            r"(?![A-Za-z0-9])"
            r"(?:\s*[-—|]\s+|\s+)"
            r"(?:(?:value|code|string|text)(?:\s+|\s*[-—|]\s+))*"
            r"[\"']?([^\s\"']+)", text):
        if _structural_value(m.group(2)):
            return True
    return False

def _b64_decoded_text(candidate):
    """Printable base64 decoding of a candidate, or None.
    Bounded length so oversized tokens stay linear."""
    if not 16 <= len(candidate) <= 8192:
        return None
    body = candidate.rstrip("=")
    if len(body) % 4 == 1:
        return None
    try:
        raw = base64.b64decode(
            body.translate(str.maketrans("-_", "+/"))
            + "=" * (-len(body) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(raw) < 4:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(c.isprintable() or c in "\r\n\t" for c in text)
    if printable / len(text) < 0.95:
        return None
    return text


def _opaque_token(tok):
    """High-entropy opaque shape: a long token no descriptive
    reading explains. Vowel ratio separates opaque strings from
    descriptive words/compounds; base64 of descriptive prose is
    decode-inspected and exempt."""
    if len(tok) < 20:
        return False
    if re.fullmatch(r"[0-9a-fA-F]{32,}", tok) \
            and any(c.isdigit() for c in tok) \
            and len(set(tok.lower())) >= 8:
        return True  # hex digest/key shape (not aaaa... filler)
    decoded = _b64_decoded_text(tok)
    if decoded is not None and " " in decoded:
        return False  # encoded descriptive prose, inspected below
    if len(tok) < 22 or len(set(tok)) < 10:
        return False
    entropy = _entropy(tok)
    mixed = any(c.isdigit() for c in tok) or (
        any(c.isupper() for c in tok)
        and any(c.islower() for c in tok))
    if mixed and entropy >= 4.0 and len(set(tok)) >= 16:
        return True
    if len(tok) < 24:
        return False
    if mixed and entropy >= 3.9 and len(set(tok)) >= 15:
        return True
    if mixed and entropy >= 3.8 and _vowel_ratio(tok) <= 0.28:
        return True
    return entropy >= 4.0 and _vowel_ratio(tok) <= 0.4


def _strong_shape_hit(variant):
    for pattern in _SECRET_VALUE_PATTERNS:
        if pattern.search(variant):
            return True
    compact = re.sub(r"\s+", "", variant)
    if compact != variant:
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(compact):
                return True
    # Opaque tokens: judge separator-delimited parts, plus the
    # whole candidate when it carries no descriptive separators
    # (base64 +/= forms). Hyphenated descriptive refs are judged
    # segment by segment and pass.
    for candidate in re.findall(r"[A-Za-z0-9+/_=-]{16,}", variant)[:128]:
        if not re.search(r"[-_./]", candidate) \
                and _opaque_token(candidate):
            return True
        parts = re.split(r"[-_./]", candidate)
        for part in parts:
            if _opaque_token(part):
                return True
        # Random token split by -/_ separators: judge the compact
        # form unless every segment reads descriptive (vowel-rich
        # alpha or a short digit group), as in a hyphenated
        # account ref.
        if re.fullmatch(r"[A-Za-z0-9_-]{24,}", candidate) \
                and _opaque_token(re.sub(r"[-_]", "", candidate)) \
                and not all(
                    part.isdigit()
                    or (part.isalpha()
                        and _vowel_ratio(part) >= 0.25)
                    for part in parts if part):
            return True
    return False


def _base64_binding_hit(variant, depth):
    """Base64 that decodes to strong-shape or bound material.
    Base64 of descriptive prose (incl. a bare credential word
    or "secret window") passes under plan A."""
    if depth >= 3:
        return False
    for candidate in re.findall(
            r"[A-Za-z0-9+/=_-]{16,}", variant)[:64]:
        decoded = _b64_decoded_text(candidate)
        if decoded is not None and _secret_shaped_value(
                decoded, _depth=depth + 1):
            return True
    return False


def _secret_shaped_value(value, _depth=0):
    """True if a provider/unit string carries a strong
    credential shape or a subject-bound value (design v2.6.1
    section 3, N2/N3). All matching runs on normalized variants
    (NFKD, confusables, leet subject folding, percent/entity/
    escape decoding to a fixed point), so obfuscated spellings
    of the same shape/binding do not slip past; pure-letter
    descriptive text passes adjacency. Screened strings are at
    most MAX_TEXT chars on the write/read paths."""
    if not isinstance(value, str) or not value:
        return False
    if _UUID_RE.match(value.strip()):
        return False  # UUID refs are identifiers
    if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}"
            r"(?::\d{2}(?:\.\d+)?)?"
            r"(?:[Zz]|[+-]\d{2}:?\d{2})?",
            value.strip()):
        return False  # ISO timestamp identifier shape
    variants = _screen_variants(value)
    seen_variants = set()
    for variant, is_plain in variants:
        if variant in seen_variants:
            # Identical fold (no leet digits/symbols to
            # fold): every matcher already judged it.
            continue
        seen_variants.add(variant)
        if _prose_binding_hit(variant):
            return True
        if _segment_binding_hit(variant):
            return True
        # Strong shapes on plain/decoded seeds only: leet folds
        # manufacture entropy out of descriptive tokens.
        if is_plain:
            if _strong_shape_hit(variant):
                return True
            if _base64_binding_hit(variant, _depth):
                return True
    return False


