# Part of quota_sync.py (entropy/account_ref/vocab/segment values); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _entropy(text):
    if not text:
        return 0.0
    counts = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(text)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _vowel_ratio(text):
    letters = [c for c in text.lower() if c.isalpha()]
    if not letters:
        return 0.0
    return sum(c in "aeiou" for c in letters) / len(letters)


# account_ref format allowlist (design v2.6.1 section 2 + N1).
# ASCII semantics pinned: fullmatch with \Z anchor (never $,
# which would admit a trailing newline), re.ASCII.
_ACCOUNT_SLUG_RE = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*\Z", re.ASCII)
_ACCOUNT_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
    r"-[0-9a-f]{12}\Z", re.ASCII)
_RESERVED_PREFIXES = ("sk-", "rk-")


def _account_ref_reserved_prefix(value):
    """N1 closed strong-form prefix refusal: literal lowercase
    sk-/rk- prefix with total length >= 24. Structural, not
    word-shape; sk-01 and other short slugs pass."""
    return (value.startswith(_RESERVED_PREFIXES)
            and len(value) >= 24)


def _account_ref_shape_ok(value):
    """Slug 1-32 or canonical lowercase UUID shape only
    (version/variant bits unchecked), before the N1 reserved
    prefix refusal. The write path reports the format reason
    for shape failures first (M-TEXT-R30)."""
    if not isinstance(value, str) or not value:
        return False
    if len(value) <= 32 and _ACCOUNT_SLUG_RE.fullmatch(value):
        return True
    return bool(_ACCOUNT_UUID_RE.fullmatch(value))


def _account_ref_format_ok(value):
    """Shape plus not N1-reserved. Shared by write and read
    paths; read path checks the stored value as-is, no strip
    (design section 1, ruling 5)."""
    return (_account_ref_shape_ok(value)
            and not _account_ref_reserved_prefix(value))


_COPULAS = ("is", "are", "equals", "was", "为", "是")
# Closed vocabulary for glued case-run segmentation
# (B-BIND-R32): subjects + filler + word copulas. A letter
# run is split only when it decomposes completely into
# vocabulary words; anything else stays one segment.
_SEGMENT_VOCAB = frozenset(
    _STRONG_SUBJECTS + _WEAK_SUBJECTS + tuple(_FILLER)
    + tuple(word for word in _COPULAS if word.isascii()))
_SEGMENT_VOCAB_MAX = max(len(word) for word in _SEGMENT_VOCAB)


@lru_cache(maxsize=4096)
def _vocab_split(low):
    """Complete closed-vocabulary decomposition of a
    lowercase ASCII letter run, or None. Each step takes
    the longest vocabulary word that still lets the rest
    decompose completely, so a whole compound subject
    prefix wins (accesstokenvalue -> accesstoken|value,
    passkeyvalue -> passkey|value). A run that is itself
    a subject/filler/copula, starts with a benign
    compound, contains a digit, or cannot decompose
    completely (tokenizer, monkey, secretary, tokens)
    is never split. Bounded word length keeps the scan
    linear in the run length."""
    if (not low.isascii() or not low.isalpha()
            or low in _STRONG_SUBJECTS
            or low in _WEAK_SUBJECTS
            or low in _FILLER or low in _COPULAS
            or low.startswith(_BENIGN_COMPOUNDS)):
        return None
    n = len(low)
    feasible = [False] * (n + 1)
    feasible[n] = True
    choice = [0] * n
    for i in range(n - 1, -1, -1):
        for length in range(min(_SEGMENT_VOCAB_MAX, n - i),
                            1, -1):
            if (low[i:i + length] in _SEGMENT_VOCAB
                    and feasible[i + length]):
                feasible[i] = True
                choice[i] = length
                break
    if not feasible[0] or choice[0] == n:
        return None
    pieces = []
    i = 0
    while i < n:
        pieces.append(low[i:i + choice[i]])
        i += choice[i]
    return tuple(pieces)


def _bound_token(raw):
    """The bound token in raw, or '' if there is no token (empty
    or pure punctuation/symbol placeholder carries no value)."""
    tok = raw.strip(".,;:!?\"'()[]{}<>")
    if not any(c.isalnum() for c in tok):
        return ""
    return tok


def _structural_value(tok):
    """N3 structural value shape for adjacency/segment binding:
    ASCII digit, symbol segment, alphanumeric mix, or strong
    shape. A pure-letter token -- initial-capital, all-caps,
    CJK/Cyrillic/fullwidth included -- is never a value shape."""
    tok = _bound_token(tok)
    if not tok or tok.isalpha():
        return False
    if any("0" <= c <= "9" for c in tok):
        return True
    if any(not c.isalnum() for c in tok):
        return True
    return any(pattern.search(tok)
               for pattern in _SECRET_VALUE_PATTERNS)


def _segment_value(seg):
    """Value shape as an identifier segment after a subject
    segment: digit-bearing segments bind (token-12345678,
    token-abc123); pure-letter segments are descriptive
    (secret-window, token-bucket) and pass."""
    return _structural_value(seg)


def _spanned_segments(variant, camel):
    """Segments with original spans: (text, start, end).
    Each alphanumeric run is first split at digit<->letter
    boundaries (B-BIND-R33a: 1token -> 1|token,
    sha256token -> sha|256|token, token123 -> token|123),
    so a subject behind a digit prefix is a whole segment
    and the span rule decides it unchanged. Two merges
    preserve established readings: auth+0 / oauth+2 merge
    back into the benign auth0/oauth2 segment (only that
    one digit is consumed -- oauth2token -> oauth2|token
    still binds on token), and a weak subject plus its
    trailing digit piece merge into one segment, keeping
    the recorded weak glued-digit limit (key123456,
    key2=banana pass; a strong subject plus digit stays
    split and the digit segment decides, token123 /
    token1value refuse). A letter piece that decomposes
    completely into the closed subject/filler/copula
    vocabulary is split at those word boundaries whatever
    its case pattern (TOKENVALUE -> TOKEN|VALUE,
    tokenvalue -> token|value, codetext -> code|text;
    B-BIND-R32); the pieces keep their original spans, so
    the span rule below is unchanged. Otherwise camel=True
    splits case boundaries (tokenValue -> token|Value,
    APIKey -> API|Key) before filler skipping, with each
    piece again offered to the vocabulary split
    (authstringText -> auth|string|Text); camel=False
    splits on separators and digit boundaries only, so a
    mixed-case value token stays whole for the value-shape
    judgment. The raw span between two segments is
    variant[end:start] of the neighbours -- separator
    originals are preserved, never discarded
    (B-BIND-R31)."""
    segments = []

    def append_piece(text, start):
        pieces = _vocab_split(text.lower())
        if pieces is None:
            segments.append((text, start, start + len(text)))
            return
        offset = start
        for piece in pieces:
            segments.append(
                (variant[offset:offset + len(piece)],
                 offset, offset + len(piece)))
            offset += len(piece)

    def append_letter_piece(text, start):
        if _vocab_split(text.lower()) is not None:
            append_piece(text, start)
            return
        if not camel:
            segments.append((text, start, start + len(text)))
            return
        starts = [0]
        for i in range(1, len(text)):
            prev, cur = text[i - 1], text[i]
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if ((prev.islower() or prev.isdigit())
                    and cur.isupper()) or (
                    prev.isupper() and cur.isupper()
                    and nxt.islower()):
                starts.append(i)
        starts.append(len(text))
        for a, b in zip(starts, starts[1:]):
            append_piece(text[a:b], start + a)

    for m in re.finditer(r"[A-Za-z0-9]+", str(variant)):
        run, base = m.group(), m.start()
        # Alternating letter/digit pieces with offsets.
        pieces = []
        i = 0
        while i < len(run):
            j = i + 1
            digit = run[i].isdigit()
            while j < len(run) and run[j].isdigit() == digit:
                j += 1
            pieces.append([run[i:j], base + i])
            i = j
        # Benign auth0/oauth2 and weak-subject digit-suffix
        # merges (see docstring).
        merged = []
        i = 0
        while i < len(pieces):
            text, start = pieces[i]
            low = text.lower()
            if i + 1 < len(pieces) and pieces[i + 1][0].isdigit() \
                    and ((low == "auth"
                          and pieces[i + 1][0] == "0")
                         or (low == "oauth"
                             and pieces[i + 1][0] == "2")
                         or low in _WEAK_SUBJECTS):
                merged.append([text + pieces[i + 1][0], start])
                i += 2
            else:
                merged.append(pieces[i])
                i += 1
        for text, start in merged:
            if text.isdigit() or not text.isalpha():
                # Digit piece, or a merged subject+digit
                # segment judged whole downstream.
                segments.append(
                    (text, start, start + len(text)))
            else:
                append_letter_piece(text, start)
    # A weak subject segment arising from camel/vocabulary
    # splitting plus an adjacent digit segment is the same
    # weak glued-digit form as the run-level merge above
    # (StrongPass1 -> Strong|Pass1, valuekey1 ->
    # value|key1): merge so the recorded limit is judged
    # one way however the segment arose.
    out = []
    i = 0
    while i < len(segments):
        text, start, end = segments[i]
        if (text.lower() in _WEAK_SUBJECTS
                and i + 1 < len(segments)
                and segments[i + 1][0].isdigit()
                and segments[i + 1][1] == end):
            out.append((text + segments[i + 1][0],
                        start, segments[i + 1][2]))
            i += 2
        else:
            out.append(segments[i])
            i += 1
    return out


