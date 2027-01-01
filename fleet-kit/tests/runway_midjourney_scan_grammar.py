# --- Single normalisation grammar (B-ROOT-R48) --------------
# One definition, every entry point shares it: binding,
# comment, STR-04, CLI, query and fragment. WRAP layer
# stripping is symmetric for label and value, glue/space/
# separator/slash runs fold, and placeholder judgement is
# a single entry (_clean_value) checked before stripping;
# call sites must not pre-strip.
_WRAP_OPEN = "([{\"'`"
_WRAP_CLOSE = ")]}>\"'`"
_GLUE_RE = re.compile(r"[_\-./ \t]+")
# B-SEP-R52: operator-run grammar, single definition,
# linear scanner (_bound_span). A maximal non-alnum run
# (wrap chars and whitespace may interleave between
# operators) containing a strong char is a separator.
# Strong is one classification (_is_strong_char): ASCII
# operators :=|;~<>&!^*%@#? plus Unicode symbol
# categories Sm/Sc/Sk/So, ARROW-name and COLON-name
# forms -- no codepoint enumeration. Weak-only runs
# (+-/ glue, bare bullet/middot/guillemet) never bind;
# Pd dash runs bind weak (see _bound_span). ^*% are in
# the strong set (comment aligned with code).
# Space tier: only entries whose syntax is space-separated
# (Bearer/Basic, CLI) opt in via _bound_value(allow_space);
# prose space-only separation stays a known limitation.
# Precedence: strong, is, weak dash, space -- maximal
# strong run first, never the space tier.
_PLACEHOLDER_PREFIX_RE = re.compile(
    r"(\$\{[A-Z_][A-Z0-9_]{0,63}\}"
    r"|\{\{[A-Z_][A-Z0-9_]{0,63}\}\}"
    r"|\$[A-Z_][A-Z0-9_]{0,63}"
    r"|<(?=[^<>]*[A-Za-z0-9_])[^\s<>=:;|&!^*%@#?~][^<>]{0,119}>"
    r"|redacted|placeholder)")


def _placeholder_suffix(token, end):
    """Remainder after a placeholder match: glued
    suffix token (smuggled value) or None when only
    further placeholders / wrap / sentence punctuation
    follow (B-BIND-R52, B-FB-R53). Raw remainder is
    consumed left to right; a second placeholder is
    matched before any wrap stripping, so its closing
    brace is never eaten first."""
    rest = token[end:]
    if not rest or rest[0].isspace():
        return None
    s = rest.split()[0]
    while s:
        m = _PLACEHOLDER_PREFIX_RE.match(s)
        if m:
            s = s[m.end():]
            continue
        if not s.strip(_WRAP_CLOSE + ".,;:!?"):
            return None
        if s[0] in _WRAP_CLOSE:
            s = s[1:]
            continue
        return s.rstrip(".,;:!?")
    return None


def _clean_value(raw):
    """Single placeholder-first value entry (B-FB-R48).

    A placeholder form (${NAME}/$NAME/<...>/redacted)
    followed only by wrap/sentence punctuation is the
    placeholder itself, never pre-stripped into a broken
    shape; a glued suffix after the placeholder is the
    judged value (B-BIND-R52); other values shed
    symmetric wrap layers and tail punctuation."""
    token = str(raw).strip()
    for _ in range(4):
        m = _PLACEHOLDER_PREFIX_RE.match(token)
        if m:
            suffix = _placeholder_suffix(token, m.end())
            if suffix is None:
                return m.group(1)
            if suffix != token:
                token = suffix
                continue
        # Balanced outer pair peels one layer only, so
        # [<redacted>${API_KEY}] keeps its inner closing
        # brace (B-FB-R53); unbalanced residue falls to
        # the generic strip and stays judged.
        pairs = {"[": "]", "(": ")", "{": "}",
                 '"': '"', "'": "'", "`": "`"}
        if len(token) >= 2 and token[0] in pairs \
                and token[-1] == pairs[token[0]] \
                and _PLACEHOLDER_PREFIX_RE.match(token[1:]):
            token = token[1:-1]
            continue
        stripped = token.strip(_WRAP_OPEN + _WRAP_CLOSE)
        stripped = stripped.rstrip(".,;:!?")
        stripped = stripped.strip(_WRAP_OPEN + _WRAP_CLOSE)
        if stripped == token:
            break
        token = stripped
    return token.rstrip(".,;:!?")


def _strip_token(token):
    return _clean_value(token)


def _value_shape(token, strict=False):
    """M4/M4' unified value-shape predicate.

    Design order (B-FB-R47): placeholder grammar (N1.4,
    incl. ${NAME}) is checked before any stripping, tail
    sentence punctuation is stripped, and the symbol
    branch counts internal symbols only -- edge symbols
    (required-, -abcdefgh, abcdefghijkl_) are not value
    shape. Long single-case alpha counts only in pure
    form (token == core). strict=True is the weak-
    separator/glued tier: no long-alpha branch."""
    if _is_placeholder(_clean_value(token)):
        return False
    token = _clean_value(token)
    if _is_placeholder(token) or len(token) < 4:
        return False
    core = token.strip("._~+/=-")
    if len(core) < 4:
        return False
    has_digit = any(c.isdigit() for c in core)
    has_symbol = any(c in "._~+/=-" for c in core)
    has_upper = any(c.isupper() for c in core)
    has_lower = any(c.islower() for c in core)
    if has_digit or has_symbol or (has_upper and has_lower):
        return True
    if strict:
        return False
    if token == core and token.isalpha() and len(token) >= 12 \
            and (token.islower() or token.isupper()):
        return True
    return False


def _entropy(text):
    counts = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(text)
    return -sum(
        (c / n) * math.log2(c / n) for c in counts.values()
    )


def _strong_ids(text, depth=0):
    """STR-01..09 over one text view. Returns set of IDs."""
    ids = set()
    if not isinstance(text, str) or not text:
        return ids
    # STR-01 exact-length substring branch.
    if re.search(r"AKIA[0-9A-Z]{16}", text):
        ids.add("STR-01")
    if re.search(r"AIza[0-9A-Za-z_-]{35}", text):
        ids.add("STR-01")
    # STR-01 prefix branch: token start + longest, no fallback.
    for i, ch in enumerate(text):
        if i and text[i - 1] in _TOKEN_CHARS:
            continue
        matched = [p for p in _PREFIXES if text.startswith(p, i)]
        if not matched:
            continue
        prefix = max(matched, key=len)
        j = i + len(prefix)
        start = j
        while j < len(text) and text[j] in _TOKEN_CHARS:
            j += 1
        if j - start >= 8:
            ids.add("STR-01")
            break
    # STR-02 (B-STR02-R48): eyJ-headed dotted base64url
    # with >=2 segments rejects on its own criterion (no
    # seg2/seg3 floor); generic three segments floor at
    # 8/8/8 with ={0,2} padding tolerated in every segment.
    if re.search(
        r"eyJ[A-Za-z0-9_-]*={0,2}"
        r"(?:\.[A-Za-z0-9_-]+={0,2})+", text,
    ) or re.search(
        r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}={0,2}"
        r"(?:\.[A-Za-z0-9_-]{8,}={0,2}){2,}", text,
    ):
        ids.add("STR-02")
    # STR-03 pins the uppercase PEM header; a lowercase
    # header alone is a known limit (design closed set).
    if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
        ids.add("STR-03")
    # STR-04 (B-STR04-R48): separator set is the shared
    # grammar (space/colon/equals/pipe); glued tier is
    # case-insensitive, ./_ glue joins, and the value is
    # judged by the strict value shape, never by its
    # first character class. Placeholder first.
    for m in re.finditer(
        r"(?i)(?:(?<=[a-z])|\b)(Bearer|Basic)s?\b", text
    ):
        bound = _bound_value(text[m.end():], allow_space=True)
        if not bound:
            continue
        token = _clean_value(bound[0])
        if _is_placeholder(token):
            continue
        pair = f"{m.group(1)} {token}".lower()
        if pair in ("basic authentication",
                    "basic authorization",
                    "bearer authentication",
                    "bearer authorization"):
            continue
        if _value_shape(token):
            ids.add("STR-04")
    for m in re.finditer(
        r"(?i)(?:[a-z]{0,32}?)(Bearer|Basic)([._\-]?)"
        r"([^\s,;|]+)", text
    ):
        if not m.group(2) and not m.group(3):
            continue
        glued = m.group(3)
        while glued and (_is_strong_char(glued[0])
                         or glued[0] in "+-/"):
            glued = glued[1:]
        token = _clean_value(glued)
        if _is_placeholder(token):
            continue
        if token.lower().startswith(
                ("authentication", "authorization",
                 "ally")):
            continue
        if m.group(2) and not any(
                c.isdigit() for c in token) and re.fullmatch(
                r"[A-Za-z]+(?:[_\-.][A-Za-z]+)+", token):
            continue  # bearer_token_env_var identifier name
        ident = re.match(r"[A-Za-z0-9_.\-]+", token)
        if ident and _components(
                ident.group(0)) and _components(
                ident.group(0))[-1] in _LABEL_SUFFIX_EXEMPT \
                and (m.group(2) or "=" in token):
            continue  # bearer_tokensCount metadata name
        core = token.strip("._~+/=-")
        if (_value_shape(token, strict=True)
                or (core.isalpha() and len(core) >= 12
                    and (core.islower() or core.isupper()))) and (
                any(c.isdigit() for c in core)
                or any(c in "~+/=-" for c in core)
                or len(core) >= 12):
            ids.add("STR-04")
    # STR-05 (B-STR05-R51): single authority grammar.
    # Prefix: scheme: + slash run (special scheme
    # {http,https,ws,wss,ftp} run >=0, non-special >=1)
    # or a mixed slash run >=2. Userinfo: user? then a
    # separator run (colon/backslash/slash) then pass
    # then an optional separator run then @. No
    # separator before @ (//user@host) stays legal;
    # non-special zero-slash stays a known limitation.
    if re.search(
        # Possessive slash/user/pass runs + atomic
        # separator segment (B-PERF-R54): linear on
        # long slash/alpha runs with no length cap,
        # so >16-run userinfo still blocks.
        r"(?i)(?:(?<![A-Za-z0-9+.-])"
        r"(?:https?|wss?|ftp):(?:[/\\]{2,}+|(?![/\\]))"
        r"|(?<![A-Za-z0-9+.-])[a-z][a-z0-9+.-]*:[/\\]{2,}+"
        r"|(?<![/\\])[/\\]{2,}+)"
        r"[^/\\:\s@\"']*+(?>[:/\\]*[:\\][:/\\]*)"
        r"[^/\\:\s@\"']++[:/\\]*+@",
        text,
    ) or re.search(
        # Single-slash scheme form: user must be
        # non-empty so https:\\user@host cannot split
        # its slash run into prefix + separator.
        r"(?i)(?<![A-Za-z0-9+.-])[a-z][a-z0-9+.-]*:[/\\]"
        r"(?:[^/\\:\s@\"']++[:\\]|:)"
        r"[^/\\:\s@\"']++[:/\\]*+@",
        text,
    ) or re.search(
        # Empty-user backslash separator (B-PERF-R54S):
        # the possessive prefix run above eats the whole
        # slash run, so a separator backslash inside the
        # run (https:\\\alice@host, https://\alice@host)
        # never reaches the separator segment. This
        # branch is the same parse with the prefix run
        # fixed at exactly two slash chars and an empty
        # user: the rest of the slash/colon run is the
        # separator segment and must contain a backslash
        # (slash alone is not a separator, so slash-only
        # runs stay legal). The atomic segment keeps a
        # long backslash run with no @ linear: it locks
        # to the last backslash instead of retrying every
        # split. No per-count enumeration.
        r"(?i)(?:(?<![A-Za-z0-9+.-])[a-z][a-z0-9+.-]*:"
        r"|(?<![/\\]))[/\\]{2}"
        r"(?>[:/\\]*\\[:/\\]*)"
        r"[^/\\:\s@\"']++[:/\\]*+@",
        text,
    ):
        ids.add("STR-05")
    # STR-06 (B-STR06-R48): call form plus the official
    # SSHPASS environment assignment form, case-insensitive;
    # placeholder assignment stays legal.
    if re.search(
            r"(?i)\bsshpass(?:es|s)?\s+(?:-p|--password)",
            text):
        ids.add("STR-06")
    for m in re.finditer(
            r"(?i)\bsshpass(?:es|s)?(?![A-Za-z0-9])", text):
        bound = _bound_value(text[m.end():])
        if not bound:
            continue
        token = _clean_value(bound[0])
        if not _is_placeholder(token) \
                and _value_shape(token):
            ids.add("STR-06")
    # STR-07: no URL exemption; scheme+host stripped, path
    # segments scanned separately (pinned URLs stay under
    # the entropy gate, segment-wise; B-STR07-R46).
    entropy_view = re.sub(
        r"(?i)https?://[^/\s]+", " ", text).replace("/", " ")
    for m in re.finditer(r"[A-Za-z0-9+/=_-]{32,}", entropy_view):
        token = m.group(0)
        if _HEX32_RE.fullmatch(token):
            continue  # STR-09 below, entropy never fires
        if re.fullmatch(
                r"[A-Za-z]+(?:[-_.][A-Za-z]+)+", token) and all(
                seg.islower() or seg.isupper()
                or seg.istitle()
                for seg in re.split(r"[-_.]+", token)):
            continue  # word-segment slug, B-SEG-R48
        if _entropy(token) >= 4.5:
            ids.add("STR-07")
            break
    if _HEX32_RE.search(text):
        ids.add("STR-09")
    # B-SEG-R47: segmented strong forms. Separators
    # (-/_/.) inside one token fold away (never across
    # tokens/whitespace); folded form re-runs STR-09
    # hex32 and the STR-07 entropy gate (segmented floor
    # 24 folded chars, >=3 segments for the entropy tier
    # so version/date shapes stay legal, matrix-proved).
    for m in re.finditer(
        r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[-_.]+[A-Za-z0-9]+)+", text
    ):
        segments = re.split(r"[-_.]+", m.group(0))
        folded = "".join(segments)
        if len(folded) >= 32 and _HEX32_RE.fullmatch(folded):
            ids.add("STR-09")
            continue
        # B-SEG-R48: entropy tier floors at folded >=32
        # with >=2 segments (24-31 keeps the >=3-segment
        # tier); separator runs fold. All-alpha word
        # segment slugs (lower/upper/title) are exempt
        # from the entropy tier, never from hex32.
        slug = all(
            seg.isalpha() and (seg.islower()
                               or seg.isupper()
                               or seg.istitle())
            for seg in segments)
        if not slug and not _HEX32_RE.fullmatch(folded) \
                and _entropy(folded) >= 4.5 and (
                    len(folded) >= 32
                    or (len(folded) >= 24
                        and len(segments) >= 3)):
            ids.add("STR-07")
    if depth < 2:
        ids |= _encoded_ids(text, depth)
    return ids


