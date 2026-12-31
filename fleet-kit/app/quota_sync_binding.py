# Part of quota_sync.py (compound merge/reassembly/segment binding); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _merge_compound_spanned(segments):
    """Compound subjects (api key, access token) merge into
    one spanned segment covering both parts."""
    merged = []
    i = 0
    while i < len(segments):
        if i + 1 < len(segments):
            pair = (segments[i][0].lower(),
                    segments[i + 1][0].lower())
            if pair in _COMPOUND_SUBJECTS:
                merged.append((_COMPOUND_SUBJECTS[pair],
                               segments[i][1],
                               segments[i + 1][2]))
                i += 2
                continue
        merged.append(segments[i])
        i += 1
    return merged


def _operator_between(variant, start, end):
    """Design operator inside the raw span variant[start:end]
    between a subject segment and its value segment: = (=>,
    == included), : (:= included), or a copula character
    (为/是; word copulas are segments, judged by the caller).
    Quotes/brackets/punctuation around the operator do not
    block recognition -- the span is judged as written, no
    punctuation enumeration. A whitespace-delimited dash
    placeholder slot after the operator (token = -- banana)
    occupies the value slot, so the following word is not
    the bound value (known limit, maintained)."""
    span = variant[start:end]
    op = max(span.rfind("="), span.rfind(":"),
             span.rfind("为"), span.rfind("是"))
    if op < 0:
        return False
    tail = span[op + 1:]
    if re.match(r"\s*-{2,}\s", tail):
        return False
    return True


# Segment-sequence reassembly bound (B-BIND-R35a): a
# separator-split subject (t-oken, t-o-k-e-n,
# cr3d3nt-141) is recovered by bounded DP over adjacent
# segment sequences. The concatenation cap covers the
# longest subject+filler+copula compound and is the
# only bound: judgment is windowed by segment sequence
# and concatenation, never skipped for whole-variant
# length, so a long bound value cannot launder a split
# subject at its head (B-BIND-R37c).
_REASSEMBLY_CONCAT_MAX = 32
# Gap membership is decided by Unicode general category,
# never by a character enumeration (B-BIND-R36a): the
# segmenter above cuts ASCII alphanumeric runs, so every
# character between two segments is a gap character, and
# it is a separator when its category is punctuation,
# symbol, separator, mark, or other (P/S/Z/M/C -- Pd/Pc/
# Po/Sm/Sk/Sc/So/Zs/Zl/Zp and the ASCII non-operator
# punctuation all decide the same way) -- except the
# closed value-boundary set: binding operators and ASCII
# quotes by character, brackets (Ps/Pe) and quotation
# marks (Pi/Pf) by category. Reassembly therefore cannot
# cross an operator, quote, or bracket, while a subject
# split by any other separator punctuation (t-oken,
# t;oken, t<U+2013>oken, t<U+00B7>oken) reassembles and
# is judged by the same span rule. Letters and numbers
# (L/N, e.g. a CJK character in the gap) are never
# separators: descriptive text keeps its boundary.
_VALUE_BOUNDARY_GAP_CHARS = frozenset("=:<>\"'")
_GAP_BOUNDARY_CATEGORIES = frozenset(
    ("Ps", "Pe", "Pi", "Pf"))


@lru_cache(maxsize=4096)
def _is_separator_gap_char(ch):
    if ch in _VALUE_BOUNDARY_GAP_CHARS:
        return False
    category = unicodedata.category(ch)
    return (category[0] in "PSZMC"
            and category not in _GAP_BOUNDARY_CATEGORIES)


@lru_cache(maxsize=4096)
def _reassembled_subject(concat):
    """(subject, copula) when a reassembled segment
    sequence reads as a subject alone or subject +
    filler (+ copula) under the same folding +
    closed-vocabulary segmentation as a glued run, else
    None. Benign compounds (tokenizer / secretary /
    auth0 / oauth2 spellings) never reassemble into a
    subject."""
    low = concat.lower()
    if low.startswith(_BENIGN_COMPOUNDS):
        return None
    forms = [low]
    if any(ch in "@!$|" for ch in concat):
        # A glyph kept from the gap has two readings: part
        # of the leet spelling (cr3d3nt!41, judged by the
        # folds below) or a plain separator splitting the
        # subject (t!oken, pass!word, t|oken -- the glyph
        # removed, the pieces join). Both readings are
        # judged; neither alone covers the other family.
        forms.append(
            "".join(ch for ch in low if ch not in "@!$|"))
    if _LEET_GLYPH_RE.search(concat):
        forms += [
            _leet_fold_context(concat, "i").lower(),
            _leet_fold_context(concat, "l").lower(),
            (_guided_run(concat) or "").lower(),
            _leet_fold_aggressive(
                concat, _LEET_AGGRESSIVE_I).lower(),
            _leet_fold_aggressive(
                concat, _LEET_AGGRESSIVE_L).lower(),
        ]
    for form in forms:
        if form in _STRONG_SUBJECTS or form in _WEAK_SUBJECTS:
            return (form, False)
        pieces = _vocab_split(form)
        if pieces and (pieces[0] in _STRONG_SUBJECTS
                       or pieces[0] in _WEAK_SUBJECTS):
            rest = pieces[1:]
            if all(piece in _FILLER for piece in rest):
                return (pieces[0], False)
            if rest and rest[-1] in _COPULAS and all(
                    piece in _FILLER for piece in rest[:-1]):
                return (pieces[0], True)
    return None


def _trailing_gap_glyphs(variant, start, end):
    """Leet glyphs (@!$|) in the gap after a reassembled
    sequence's last segment, up to the deciding segment
    or the end of the variant, stopping at the first
    value boundary (operator / quote / bracket category
    / copula character) or descriptive letter/number:
    a glyph there can be the subject's last spelled
    letter (cr-3d3n7!4! = banana, the final ! is the
    l of credential), exactly as a glyph between two
    segments is kept in the concatenation. A glyph
    after the operator belongs to the value side and
    is never collected. Bounded: at most eight glyphs
    are returned, judged as prefixes by the caller."""
    glyphs = []
    for ch in variant[start:end]:
        if ch in "@!$|":
            glyphs.append(ch)
            if len(glyphs) >= 8:
                break
        elif ch in _VALUE_BOUNDARY_GAP_CHARS or ch in "为是" \
                or not _is_separator_gap_char(ch):
            break
    return "".join(glyphs)


@lru_cache(maxsize=4096)
def _subject_start_possible(seg):
    """Prefix pruning (M-PERF-R37): a reassembled
    subject's first segment must spell a subject prefix
    under the same glyph readings the folds use (each
    character folds to the subject letter at its
    position, or the segment runs past the subject
    into filler). Starts that cannot begin any subject
    are skipped without extending the window."""
    low = seg.lower()
    for subject in _STRONG_SUBJECTS + _WEAK_SUBJECTS:
        if all(subject[pos] in _glyph_letters(low[pos])
               for pos in range(min(len(low),
                                    len(subject)))):
            return True
    return False


@lru_cache(maxsize=4096)
def _concat_prefix_possible(concat):
    """Extension pruning (M-PERF-R37): a concatenation
    can still reassemble only while it parses, under
    per-character glyph folding or glyph removal, as a
    subject followed by filler words and an optional
    copula, the last piece possibly partial
    (tokenval, tokeni, credentia). Every reassembled
    hit form is such a parse, so an infeasible
    concatenation and every extension of it are
    skipped; benign compounds fall out of the grammar
    (tokeniz, secretary, auth0 are infeasible)."""
    subjects = _STRONG_SUBJECTS + _WEAK_SUBJECTS
    # State: (index, phase, word, offset); phase 0 is
    # the subject, 1 filler/copula, 2 after a copula.
    stack = [(0, 0, None, 0)]
    seen = set()
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        index, phase, word, offset = state
        if index == len(concat):
            return True
        ch = concat[index]
        if ch in "@!$|":
            # Glyph-removal reading.
            stack.append((index + 1, phase, word, offset))
        if word is None:
            if phase == 0:
                words = subjects
            elif phase == 1:
                words = tuple(_FILLER) + _COPULAS[:4]
            else:
                words = ()
            for candidate in words:
                stack.append((index, phase, candidate, 0))
            continue
        if word[offset] in _glyph_letters(ch):
            if offset + 1 == len(word):
                next_phase = 1 if phase == 0 else (
                    2 if word in _COPULAS else 1)
                stack.append(
                    (index + 1, next_phase, None, 0))
            else:
                stack.append(
                    (index + 1, phase, word, offset + 1))
    return False


def _tail_operator_value(variant, seg_end):
    """A bound token in the tail after the last segment:
    an operator (= / : / copula character) with an
    alphanumeric token after it and no ASCII segment
    left to decide (t-oken = copula-char-as-value,
    se-cret copula copula). The dash placeholder slot
    keeps its recorded limit (t-oken = -- copula
    passes); an operator with only punctuation after
    it carries no token."""
    tail = variant[seg_end:]
    # Single-pass linear (M-PERF-R38): suffix alphanumeric
    # presence precomputed in one reverse pass, so a pure
    # operator tail is O(n), not O(n^2). Semantics unchanged:
    # an operator binds iff a non-dash-placeholder tail after
    # it carries an alphanumeric token.
    suffix_alnum = [False] * (len(tail) + 1)
    for pos in range(len(tail) - 1, -1, -1):
        suffix_alnum[pos] = (tail[pos].isalnum()
                             or suffix_alnum[pos + 1])
    for pos, ch in enumerate(tail):
        if ch not in "=:为是":
            continue
        after = tail[pos + 1:]
        if re.match(r"\s*-{2,}(\s|$)", after):
            continue
        if suffix_alnum[pos + 1]:
            return True
    return False


def _reassembly_hit(variant, segments):
    """Separator-split subject binding (B-BIND-R35a):
    adjacent segment sequences whose gaps are empty or
    separator-only by Unicode general category
    (_is_separator_gap_char: P/S/Z/M/C except the closed
    value-boundary set -- binding operators, quotes,
    brackets) -- so reassembly cannot cross a value
    boundary -- are concatenated
    (bounded DP: every subject-feasible start, extend
    while the concatenation fits the cap) and judged
    by _reassembled_subject. The window is the segment
    sequence and the concatenation cap only; whole
    variant length never skips judgment, so value-tail
    padding past any length keeps the head judgment
    (B-BIND-R37c). Leet glyphs in the trailing gap
    after the last segment are judged as concatenation
    prefixes on the same footing as glyphs between
    segments (B-BIND-R37a: the subject's last letter
    may sit in that gap, one glyph of a double-glyph
    tail included; benign glyph compounds keep their
    reading, tok!enizer / secre!tary pass). A sequence
    with no separator gap and no trailing glyph is one
    run and already judged by the segment rule. The
    reassembled subject span runs from the first
    segment start to the last segment end; the deciding
    segment and the explicit/adjacency judgment are
    exactly the span rule's (se-cret banana passes,
    se-cret=banana refuses, secret-window-2024 keeps
    its descriptive deciding segment). A copula
    deciding segment with an operator in its span is
    itself the bound token (B-BIND-R37b: t-oken=was
    refuses like the whole subject; operator-free
    adjacency t-oken was passes), and a copula
    character as the only tail value binds the same
    way. A weak subject reassembled against an
    adjacent digit segment keeps the weak glued-digit
    limit (ses-sion2 / au-th0 pass like session2 /
    auth0)."""
    n = len(segments)
    for i in range(n):
        if not _subject_start_possible(segments[i][0]):
            continue
        concat = ""
        separated = False
        for j in range(i, n):
            if j > i:
                gap = variant[segments[j - 1][2]:segments[j][1]]
                if not all(ch in "@!$|"
                           or _is_separator_gap_char(ch)
                           for ch in set(gap)):
                    break
                if gap:
                    separated = True
                    # A leet glyph sitting in the gap is
                    # part of the spelled subject, not a
                    # separator (cr3-d3n7!41svalu3 split
                    # at the !): keep it in the concat.
                    concat += "".join(
                        ch for ch in gap if ch in "@!$|")
            concat += segments[j][0]
            if len(concat) > _REASSEMBLY_CONCAT_MAX:
                break
            if not _concat_prefix_possible(concat):
                break
            seg_end = segments[j][2]
            gap_end = (segments[j + 1][1] if j + 1 < n
                       else len(variant))
            trailing = _trailing_gap_glyphs(
                variant, seg_end, gap_end)
            candidates = []
            if separated:
                candidates.append(concat)
            for cut in range(1, len(trailing) + 1):
                if len(concat) + cut \
                        <= _REASSEMBLY_CONCAT_MAX:
                    candidates.append(concat
                                      + trailing[:cut])
            for candidate in candidates:
                found = _reassembled_subject(candidate)
                if not found:
                    continue
                subject, copula = found
                if copula:
                    if j + 1 < n and _bound_token(
                            segments[j + 1][0]):
                        return True
                    continue
                k = j + 1
                while k < n and segments[k][0].lower() \
                        in _FILLER:
                    k += 1
                if k < n and segments[k][0].lower() \
                        in _COPULAS:
                    if k + 1 < n and _bound_token(
                            segments[k + 1][0]):
                        return True
                    # The copula word itself is the bound
                    # token when an operator precedes it
                    # (t-oken=was, t-oken value=was);
                    # the dash placeholder slot and
                    # operator-free adjacency keep their
                    # readings (_operator_between).
                    if _operator_between(
                            variant, seg_end,
                            segments[k][1]):
                        return True
                    continue
                if k >= n:
                    if k > j + 1 and _operator_between(
                            variant, seg_end,
                            segments[-1][1]):
                        return True
                    if _tail_operator_value(variant,
                                            seg_end):
                        return True
                    continue
                nxt = segments[k][0]
                if (subject in _WEAK_SUBJECTS
                        and k == j + 1 and nxt.isdigit()
                        and segments[k][1] == seg_end):
                    continue
                if _operator_between(variant, seg_end,
                                     segments[k][1]):
                    if _bound_token(nxt):
                        return True
                elif _segment_value(nxt) or (
                        nxt.isalpha() and k + 1 < n
                        and segments[k + 1][0].isdigit()
                        and segments[k + 1][1]
                        == segments[k][2]):
                    return True
    return False


@lru_cache(maxsize=512)
def _segment_binding_hit(variant):
    """Identifier-form binding (N2/N3, B-BIND-R31 span rule):
    a whole subject segment, filler segments skipped (camel
    splitting done first), then the deciding segment. If the
    raw span from the subject segment to the deciding
    segment contains a design operator (=/=>/:/==/:=/copula)
    and every intermediate segment is filler, the binding is
    explicit and any non-empty deciding token refuses --
    whatever punctuation surrounds the operator
    (tokenValue=banana, token,=banana, token{value}=banana,
    token == banana). A non-filler descriptive segment right
    after the subject decides instead: pure-letter passes
    however the rest reads (token count = 42,
    token_data=banana). Without an operator, adjacency
    refuses only a structural value shape (token value
    banana passes). Glued subject+filler and filler+filler
    case-runs are vocabulary-split first, so the same rule
    decides them (TOKENVALUE=banana refuses, tokenvalue
    banana passes; B-BIND-R32). Glued strong subject +
    digit-bearing remainder also binds (password123); a
    pure-letter glued remainder that does not decompose
    into the closed vocabulary passes (tokenizer=banana,
    monkey=banana)."""
    variant_low = variant.lower()
    glued_subjects = [subject for subject in _STRONG_SUBJECTS
                      if subject in variant_low]
    for segments in (
            _merge_compound_spanned(
                _spanned_segments(variant, camel=True)),
            _merge_compound_spanned(
                _spanned_segments(variant, camel=False))):
        if _reassembly_hit(variant, segments):
            return True
        for i, (seg, seg_start, seg_end) in enumerate(segments):
            low = seg.lower()
            if low.startswith(_BENIGN_COMPOUNDS):
                continue
            if low in _STRONG_SUBJECTS or low in _WEAK_SUBJECTS:
                j = i + 1
                while j < len(segments) and \
                        segments[j][0].lower() in _FILLER:
                    j += 1
                if j < len(segments) and \
                        segments[j][0].lower() in _COPULAS:
                    # Copula segment binds the next token; a
                    # trailing filler after the copula is the
                    # bound token itself (tokenValue is code).
                    k = j + 1
                    if k >= len(segments):
                        k = len(segments) - 1
                    if k > j and _bound_token(segments[k][0]):
                        return True
                    # The copula word itself is the bound
                    # token when an operator precedes it
                    # (pass;word copula-char was, the
                    # compound-merged segment form of
                    # B-BIND-R37b); operator-free
                    # adjacency passes.
                    if _operator_between(
                            variant, seg_end,
                            segments[j][1]):
                        return True
                    continue
                if j >= len(segments):
                    # Only filler after the subject: the last
                    # filler is the bound value when an
                    # operator precedes it (tokenValue=code,
                    # token: value); bare filler adjacency
                    # (token value) passes.
                    if j > i + 1 and _operator_between(
                            variant, seg_end,
                            segments[-1][1]):
                        return True
                    if _tail_operator_value(variant,
                                            seg_end):
                        return True
                    continue
                nxt = segments[j][0]
                if _operator_between(variant, seg_end,
                                  segments[j][1]):
                    if _bound_token(nxt):
                        return True
                elif _segment_value(nxt) or (
                        nxt.isalpha()
                        and j + 1 < len(segments)
                        and segments[j + 1][0].isdigit()
                        and segments[j + 1][1]
                        == segments[j][2]):
                    # A deciding letter piece glued to a
                    # digit piece is one alphanumeric value
                    # token (1key abc12345): digit-boundary
                    # splitting must not launder its
                    # structural shape into a pure-letter
                    # descriptive segment.
                    return True
                continue
            # Glued forms inside one segment: password123,
            # mysecret1234, tokenabc123. A pure-letter remainder
            # (passwordmanager, secretary) does not bind. The
            # remainder includes an adjacent digit segment:
            # digit-boundary splitting (B-BIND-R33a) must not
            # launder passwordishunter2 / tokenisabc123 into
            # a pure-letter remainder.
            tail = ""
            if (i + 1 < len(segments)
                    and segments[i + 1][0].isdigit()
                    and segments[i + 1][1] == seg_end):
                tail = segments[i + 1][0]
            for subject in glued_subjects:
                idx = low.find(subject)
                if idx < 0:
                    continue
                rest = seg[idx + len(subject):] + tail
                if rest and _segment_value(rest) and (
                        idx == 0 or any(
                            "0" <= c <= "9" for c in rest)):
                    return True
            for subject in ("pin", "otp"):
                if low.startswith(subject) \
                        and seg[len(subject):].isdigit() \
                        and len(seg) - len(subject) >= 4:
                    return True
    return False


