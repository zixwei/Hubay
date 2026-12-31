# Part of quota_sync.py (screen variants/segments/secret-shaped key/subjects); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _screen_variants(value):
    """Normalized forms screened: plain, leet, aggressive leet for
    the value and every bounded decoding of it (percent-decoding
    repeated until stable, \\uXXXX escapes, and mixes), so
    p%61ssword / p%2561ssword / \\u0070assword reach every
    matcher (B4-R8). Six variants per seed (B-BIND-R34a/b/c):
    plain, context-i, context-l, context-guided (per-run
    vocabulary DP, ambiguous positions choose i/l
    independently), aggressive-i, aggressive-l; each entry
    is (variant, is_plain_seed) so strong-shape matching
    stays on plain/decoded seeds only. A seed without a
    leet glyph folds to itself on every route and yields
    only the plain entry."""
    seeds = [_normalize(value)]
    # Decode to a true fixed point, no level cap (B4-R28): every
    # decoding step strictly shrinks the encoding (%XX 3->1,
    # %uXXXX 6->1, \uXXXX 6->1, &#NNN; >=5->1), so iterating
    # while the string changes terminates; legitimate text
    # stabilizes in 1-2 rounds. HTML numeric entities decode in
    # the same canonicalizer (B4-R32), &amp; included so
    # double-encoded entities reach the numeric form.
    def _entity_boundary_parse(text, strategy):
        """Ambiguous entity grammar (B4-R42): screen every parse
        of the same canonicalizer, not one regex variant. The
        spec parse of &#x70assword greedily eats following hex
        letters (0x70a...), hiding &#x70 + assword; &#X104;
        is decimal-after-X to the attacker and hex to the spec.
        Strategies: short-hex (&#xHH bounded by a hex letter),
        x-decimal (&#[xX]DDD, semicolon optional), bounded
        decimal (&#DDD bounded by a following digit)."""
        def _chr(v):
            return chr(v) if 32 <= v < 127 else None
        if strategy == "short-hex":
            return re.sub(
                r"&#[xX]0*([0-9a-fA-F]{2});?(?=[0-9a-zA-Z&;])",
                lambda m: _chr(int(m.group(1), 16)) or m.group(),
                text)
        if strategy == "x-decimal":
            return re.sub(
                r"&#[xX]0*(\d{2,3});?",
                lambda m: _chr(int(m.group(1))) or m.group(),
                text)
        if strategy == "bounded-decimal":
            return re.sub(
                r"&#0*(\d{2,3})(?=\d)",
                lambda m: _chr(int(m.group(1))) or m.group(),
                text)
        return text

    def decode_fixed_point(text, strategy=None):
        while True:
            decoded = text
            if "%" in decoded:
                decoded = re.sub(
                    r"%[uU]([0-9a-fA-F]{4})",
                    lambda m: chr(int(m.group(1), 16)), decoded)
                # Deep percent chains collapse in one pass
                # (%252525...61 -> a) so layer count is not a
                # boundary and oversized chains stay linear.
                decoded = re.sub(
                    r"%(?:25)+([0-9a-fA-F]{2})",
                    lambda m: chr(int(m.group(1), 16)), decoded)
                decoded = unquote(decoded)
            if "\\u" in decoded or "\\U" in decoded \
                    or "\\x" in decoded:
                # Collapse escaped-backslash chains (\\\\u0070)
                # so the escape itself decodes in the same fixed
                # point; \xHH and \u{...} are the same family.
                decoded = re.sub(
                    r"\\+(?=[uU](?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]+\})"
                    r"|x[0-9a-fA-F]{2})",
                    r"\\", decoded)
                decoded = re.sub(
                    r"\\[uU]\{([0-9a-fA-F]+)\}",
                    lambda m: chr(int(m.group(1), 16))
                    if int(m.group(1), 16) <= 0x10FFFF
                    else m.group(), decoded)
                decoded = re.sub(
                    r"\\U([0-9a-fA-F]{8})",
                    lambda m: chr(int(m.group(1), 16))
                    if int(m.group(1), 16) <= 0x10FFFF
                    else m.group(), decoded)
                decoded = re.sub(
                    r"\\u([0-9a-fA-F]{4})",
                    lambda m: chr(int(m.group(1), 16)), decoded)
                decoded = re.sub(
                    r"\\x([0-9a-fA-F]{2})",
                    lambda m: chr(int(m.group(1), 16)), decoded)
            if strategy and "&" in decoded:
                # Ambiguous parse AFTER percent/escape decoding
                # (B4-R46): %26%23x70... only becomes &#x70...
                # mid-pipeline, so the short-hex parse must run
                # on the decoded form every round, not only on
                # the raw seed.
                decoded = _entity_boundary_parse(decoded, strategy)
            if "&" in decoded:
                # Spec-complete entity decoding (B4-R38):
                # html.unescape handles &#X70; (uppercase X),
                # &#x70;, &#112;, named entities and
                # &amp;-double-encoding (next round).
                decoded = html.unescape(decoded)
            decoded = _normalize(decoded)
            if decoded == text:
                return text
            text = decoded

    # One pipeline, every ambiguous parse as a seed (deduped;
    # values without entities generate no extra seeds).
    # Every ambiguous parse is a seed unconditionally (B4-R46):
    # the entity may only appear after percent/escape decoding
    # (%26%23x70..., \\u0026#x70...), so gating strategies on
    # "&" in the raw seed loses exactly those chains. Seeds are
    # deduped; entity-free values generate no extra seeds.
    # Entity strategies differ only when an entity can
    # appear, which needs %, backslash or & in the
    # normalized seed (fullwidth markers fold to ASCII
    # in _normalize, so the check is post-fold); without
    # them every strategy is the same fixed point and
    # re-decoding is pure fold cost (r30 B-PERF-R29).
    strategies = [None, "short-hex", "x-decimal",
                   "bounded-decimal"] \
        if any(mark in seeds[0] for mark in "%\\&") \
        else [None]
    for strategy in strategies:
        text = decode_fixed_point(seeds[0], strategy)
        if text not in seeds:
            seeds.append(text)
    variants = []
    for seed in seeds:
        variants.append((seed, True))
        if not _LEET_GLYPH_RE.search(seed):
            continue
        variants += [
            (_leet_fold_context(seed, "i"), False),
            (_leet_fold_context(seed, "l"), False),
            (_leet_fold_guided(seed), False),
            (_leet_fold_aggressive(
                seed, _LEET_AGGRESSIVE_I), False),
            (_leet_fold_aggressive(
                seed, _LEET_AGGRESSIVE_L), False),
        ]
    return variants


def _segments(text):
    """Word segments of an identifier/ref: camelCase and any
    non-alphanumeric separator split, lowercased."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text))
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    return [seg.lower() for seg in re.split(r"[^A-Za-z0-9]+", spaced)
            if seg]


def _secret_shaped_key(key):
    for variant, _is_plain in _screen_variants(key):
        compact = re.sub(r"[^a-z0-9]", "", variant.lower())
        # M1: legit field names tokenizer/secretary/auth0_note are
        # not credential fields (bare or with a descriptive suffix).
        benign = re.fullmatch(
            r"(?:tokenizer|secretary|secretariat|auth0)"
            r"(?:note|notes|id|name|count|status)?", compact)
        if benign:
            continue
        if any(hint in compact for hint in _SECRET_HINTS):
            return True
        for seg in _segments(variant):
            # Trailing digits stripped before the segment rule:
            # pass2 / auth2 / key2 are aliases, author / monkey /
            # keyboard / passage / credit are not.
            if seg.rstrip("0123456789") in _SECRET_KEY_SEGMENTS:
                return True
            if re.fullmatch(
                    r"(?:pass|pswd|cred|creds|auth|key|keys|pw|pin|otp)\d+[a-z]*",
                    seg):
                return True
    return False


# Credential subjects (closed set) for provider/unit binding
# (design v2.6.1 section 3, N2/N3): explicit assignment/copula
# binding refuses any non-empty token; adjacency/segment binding
# refuses only a structural value shape; pure-letter descriptive
# tokens pass adjacency (Secret Manager, Token Bucket, key + CJK
# descriptive). Subject must match a whole token/segment after
# normalization/leet folding -- tokenizer/monkey/author never
# trigger. Leet serves subject recognition only, never creates
# a value shape.
_STRONG_SUBJECTS = (
    "password", "passwd", "passphrase", "passcode", "passkey",
    "pwd", "pswd", "apikey", "accesstoken", "refreshtoken",
    "authtoken", "clientsecret", "privatekey", "secretkey",
    "accesskey", "masterkey", "signingkey", "encryptionkey",
    "sessionkey", "authkey", "secret", "token", "credential", "credentials",
    "cookie", "bearer", "signing")
_WEAK_SUBJECTS = ("auth", "oauth", "session", "cred", "creds",
                  "pass", "key", "keys", "pin", "otp", "pw")
_SUBJECT_ALT = "|".join(sorted(_STRONG_SUBJECTS + _WEAK_SUBJECTS,
                               key=len, reverse=True))
# Grammar glue between subject and value: "token value abc123",
# "secret code is abc123". Not descriptive vocabulary judgment:
# the bound token after the filler is still judged by shape.
_FILLER = {"value", "code", "string", "text"}
# Benign compounds whose prefix merely contains a subject word:
# tokenizer123 / secretary / secretariat are not bindings.
_BENIGN_COMPOUNDS = ("tokenizer", "secretary", "secretariat",
                     "auth0", "oauth2")
# Compound subjects written as two words/segments bind exactly
# like the one-word subject: pass word, api key, access token,
# client secret, session cookie, bearer token.
_COMPOUND_SUBJECTS = {
    ("pass", "word"): "password", ("pass", "phrase"): "passphrase",
    ("pass", "code"): "passcode", ("pass", "key"): "passkey",
    ("api", "key"): "apikey", ("private", "key"): "privatekey",
    ("secret", "key"): "secretkey", ("access", "key"): "accesskey",
    ("master", "key"): "masterkey",
    ("signing", "key"): "signingkey",
    ("encryption", "key"): "encryptionkey",
    ("session", "key"): "sessionkey",
    ("auth", "key"): "authkey",
    ("access", "token"): "accesstoken",
    ("refresh", "token"): "refreshtoken",
    ("auth", "token"): "authtoken", ("id", "token"): "authtoken",
    ("client", "secret"): "clientsecret",
    ("session", "cookie"): "cookie",
    ("bearer", "token"): "bearer", ("bearer", "tokens"): "bearer",
}




