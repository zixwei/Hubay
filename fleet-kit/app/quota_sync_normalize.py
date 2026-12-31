# Part of quota_sync.py (confusables/leet folding/guided runs); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
# One normalization layer before any matching: NFKD (fullwidth
# and ligatures fold to ASCII), format/combining characters
# stripped (zero-width space/joiner, BOM, soft hyphen, bidi and
# tag characters, variation selectors, combining marks), and
# Cyrillic/Greek lookalikes folded to Latin. Leet spellings fold
# in a second variant (p4ssw0rd, t0ken, p@ssword). Matching only;
# stored values are never rewritten.
_CONFUSABLES = str.maketrans({
    # Cyrillic lookalikes
    "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "К": "K",
    "М": "M", "О": "O", "Р": "P", "Т": "T", "Х": "X", "Ѕ": "S",
    "І": "I", "Ј": "J", "а": "a", "с": "c", "е": "e", "о": "o",
    "р": "p", "х": "x", "у": "y", "к": "k", "м": "m", "н": "h",
    "ѕ": "s", "і": "i", "ј": "j", "т": "t", "в": "b", "п": "n",
    "У": "Y", "Я": "R", "З": "3",
    # Greek lookalikes
    "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I", "Κ": "K",
    "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X",
    "Ζ": "Z", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ο": "o",
    "ρ": "p", "τ": "t", "χ": "x", "ν": "v", "β": "b", "γ": "r",
    "μ": "u", "υ": "u", "ω": "w", "σ": "o", "π": "n", "θ": "o",
    "Υ": "Y", "Ω": "W", "Σ": "E", "Π": "N", "Θ": "O",
    "ɑ": "a", "ɵ": "o", "ө": "o", "Ө": "O", "ɸ": "o", "０": "0", "ɡ": "g", "ɪ": "I", "ʟ": "L", "ʀ": "R",
    # Latin t-stroke/hook/retroflex lookalikes (B4-R31) + kin
    "ŧ": "t", "Ŧ": "T", "ƭ": "t", "Ƭ": "T", "ʈ": "t", "ß": "ss",
    "ƫ": "t", "ʇ": "t", "ø": "o", "Ø": "O", "ł": "l",
    "đ": "d", "ħ": "h", "ı": "i", "ŋ": "n", "ƒ": "f",
    "ʏ": "Y", "ʙ": "B", "ʜ": "H", "ɴ": "N", "ᴏ": "O",
    "ᴘ": "P", "ᴛ": "T", "ᴠ": "V", "ᴡ": "W", "ᴢ": "Z",
    "ᴄ": "C", "ᴅ": "D", "ᴇ": "E", "ꜰ": "F", "ɢ": "G",
    "ᴋ": "K", "ᴍ": "M", "ꜱ": "S",
    # Armenian lookalikes
    "ա": "a", "ե": "e", "ի": "i", "կ": "k", "մ": "m",
    "ն": "n", "ո": "o", "պ": "p", "ս": "u", "տ": "t",
    "ր": "r", "ց": "g", "ւ": "w", "փ": "p", "ք": "q",
    "օ": "o", "ֆ": "f", "հ": "h", "ձ": "j", "ղ": "n",
    "ճ": "j", "յ": "j", "շ": "2", "չ": "9", "ջ": "9",
    "ռ": "n", "վ": "v", "խ": "x", "ծ": "o", "կ": "k",
    "Ա": "A", "Բ": "B", "Ե": "E", "Ի": "I", "Կ": "K",
    "Մ": "M", "Ն": "N", "Ո": "O", "Պ": "P", "Ս": "U",
    "Տ": "T", "Ր": "R", "Օ": "O", "Ֆ": "F", "Հ": "H",
    # Cherokee lookalikes (TR39 skeleton subset)
    "Ꭺ": "A", "Ꮪ": "S", "Ꭰ": "D", "Ꭲ": "I", "Ꮐ": "L",
    "Ꮑ": "N", "Ꮒ": "H", "Ꮓ": "Z", "Ꮔ": "O", "Ꮕ": "V",
    "Ꮖ": "G", "Ꮗ": "S", "Ꮘ": "D", "Ꮙ": "V", "Ꮚ": "U",
    "Ꮛ": "P", "Ꮜ": "U", "Ꮝ": "S", "Ꮞ": "S", "Ꮟ": "I",
    "Ꮠ": "S", "Ꮡ": "S", "Ꮢ": "S", "Ꮣ": "S", "Ꮤ": "W",
    "Ꮥ": "S", "Ꮦ": "T", "Ꮧ": "D", "Ꮨ": "T", "Ꮩ": "D",
    "Ꮫ": "S", "Ꮬ": "D", "Ꮭ": "L", "Ꮮ": "L", "Ꮯ": "C",
    "Ꮰ": "G", "Ꮱ": "Q", "Ꮲ": "P", "Ꮳ": "G", "Ꮴ": "S",
    "Ꮵ": "S", "Ꮶ": "S", "Ꮷ": "S", "Ꮸ": "S", "Ꮹ": "W",
    "Ꮺ": "W", "Ꮻ": "W", "Ꮼ": "W", "Ꮽ": "W", "Ꮾ": "W",
    "Ꮿ": "Y", "Ᏸ": "Y", "Ᏹ": "Y", "Ᏺ": "Y", "Ᏻ": "Y",
    "Ᏼ": "Y", "Ᏽ": "Y", "᏶": "Y", "᏷": "Y", "ᏸ": "Y",
    "ᏹ": "Y", "ᏺ": "Y", "ᏻ": "Y", "ᏼ": "Y", "ᏽ": "Y",
    "᏾": "Y", "᏿": "Y", "Ꭼ": "E", "Ꭽ": "H", "Ꭾ": "H",
    "Ꭿ": "H", "Ꮀ": "H", "Ꮁ": "H", "Ꮂ": "H", "Ꮃ": "W",
    "Ꮄ": "W", "Ꮅ": "W", "Ꮆ": "W", "Ꮇ": "W", "Ꮈ": "W",
    "Ꮉ": "W", "Ꮊ": "W", "Ꮋ": "W", "Ꮌ": "W", "Ꮍ": "W",
    "Ꮎ": "W", "Ꮏ": "W", "Ꮐ": "L", "Ꮑ": "N",
})
# Leet glyph closed set (B-BIND-R34c audit, B-BIND-R35b
# ruling): deterministic digits 0/3/4/5/6/7/8/9 and
# symbols @/$ (6->b / 9->g are standard mappings, word-
# initial included: 6earer / si9nin9 fold to subjects);
# ambiguous glyphs 1/!/| each fold to i or l
# (c1ientsecret / credentia!s / va|uetoken only fold to a
# subject under ->l, p1n / p!n / p|n only under ->i, so
# both mappings generate variants and coexist, and the
# guided fold chooses per position). Folding serves
# subject recognition only: digit-segment exemptions are
# judged on the original spelling (key123456 / sha256 /
# ipv6 / win1999 keep their readings -- the guided parse
# keeps a tail digit segment whole and no fold of those
# spellings reaches a subject). 2 is not a leet glyph --
# it is a boundary digit (pass2 / oauth2 readings
# unchanged); every other symbol is a separator.
_LEET_DETERMINISTIC = {"0": "o", "3": "e", "4": "a", "5": "s",
                       "6": "b", "7": "t", "8": "b", "9": "g",
                       "@": "a", "$": "s"}
_LEET_AMBIGUOUS = frozenset("1!|")
_LEET_GLYPHS = frozenset(_LEET_DETERMINISTIC) | _LEET_AMBIGUOUS
_LEET_GLYPH_RE = re.compile(r"[013456789@!$|]")


# Deletion table for Cf/Mn/Me below U+3000 (r30
# B-PERF-R29): the per-char category join was the
# non-ASCII fold cost; translate is C-speed and exact
# for every codepoint the table covers.
_STRIP_TABLE = {
    cp: None for cp in range(0x3000)
    if unicodedata.category(chr(cp)) in ("Cf", "Mn", "Me")}


def _normalize(text):
    text = str(text)
    if text.isascii():
        # NFKD is identity on ASCII, no ASCII char is in
        # Cf/Mn/Me, and every confusable key is non-ASCII:
        # the full pipeline is a no-op (r28 B-PERF).
        return text
    decomposed = unicodedata.normalize("NFKD", text)
    if max(decomposed, default="") < "\u3000":
        # Bounded non-ASCII path: every Cf/Mn/Me char
        # present is in the deletion table.
        return decomposed.translate(
            _STRIP_TABLE).translate(_CONFUSABLES)
    stripped = "".join(
        ch for ch in decomposed
        if unicodedata.category(ch) not in ("Cf", "Mn", "Me"))
    return stripped.translate(_CONFUSABLES)


_PROTECT_RE = re.compile(r"auth0|oauth2|\d{4}", re.I)
_DIGIT_TO_PRIV = str.maketrans(
    "0123456789",
    "".join(chr(0xE110 + i) for i in range(10)))
_PRIV_TO_DIGIT = str.maketrans(
    "".join(chr(0xE110 + i) for i in range(10)),
    "0123456789")
_DIGIT_SEGMENT_RE = re.compile(
    r"(?<=[A-Za-z]-)(?:(?:19|20)\d\d|\d{4,})\b"
    r"|\b(?:19|20)\d\d(?=-[A-Za-z])"
    r"|\b\d{4,}(?=-[A-Za-z])")
_LEET_AGGRESSIVE_I = str.maketrans(
    dict(_LEET_DETERMINISTIC, **{"1": "i", "!": "i", "|": "i"}))
_LEET_AGGRESSIVE_L = str.maketrans(
    dict(_LEET_DETERMINISTIC, **{"1": "l", "!": "l", "|": "l"}))


def _fold_protecting_identifiers(text, fold):
    """Fold leet digits without folding the identifier spellings
    auth0/oauth2 into autho/oauthz: exemptions must be evaluated
    on the same canonical form the matcher sees (B4-R41), and
    the aggressive fold must not manufacture a credential word
    out of a provider name. A later real credential occurrence
    (auth0-secret-...) is untouched and still rejects."""
    if not _PROTECT_RE.search(text):
        # No identifier spelling to protect, fold directly
        # (r28 B-PERF: a lower() copy of the whole text per
        # fold was the foldheavy regression).
        return fold(text)
    protected = re.sub(r"(?i)auth0", "\ue000", text)
    protected = re.sub(r"(?i)oauth2", "\ue001", protected)
    # Pure-digit year / plain-id segments are not leet:
    # folding window-2024 to window-2o2a would manufacture a
    # subject-adjacent digit shape out of a descriptive ref,
    # while an original leet segment (window-2o24) is not
    # pure-digit and stays unprotected.
    # Digit-wise private-use mapping, restored by one
    # translate: per-segment placeholder restore was
    # O(segments x text) on fold-heavy input (B-PERF).
    protected = _DIGIT_SEGMENT_RE.sub(
        lambda m: m.group().translate(_DIGIT_TO_PRIV),
        protected)
    return fold(protected).replace(
        "\ue000", "auth0").replace(
        "\ue001", "oauth2").translate(_PRIV_TO_DIGIT)


def _context_fold_text(t, ambiguous):
    # Letter-context fold (B-BIND-R34b): a digit run between
    # letters folds whole, digit by digit (s35510n -> session
    # under 1->i), and a symbol glyph between letters folds
    # (c!ientsecret -> clientsecret under !->l); head/tail
    # glyphs stay, so boundary digit segments keep their
    # segment boundary (73s35510nkey -> 73sessionkey,
    # s35510nkey73 -> sessionkey73) and pass2 / auth0 /
    # window2024 readings are unaffected. The boundary
    # digit 2 inside a run stays a digit; head/tail 6/9
    # fold on the guided/aggressive routes only.
    folded = re.sub(
        r"(?<=[A-Za-z])[0-9]+(?=[A-Za-z])",
        lambda m: "".join(
            _LEET_DETERMINISTIC.get(
                c, ambiguous if c == "1" else c)
            for c in m.group()), t)
    return re.sub(
        r"(?<=[A-Za-z])[@!$|](?=[A-Za-z])",
        lambda m: _LEET_DETERMINISTIC.get(m.group(), ambiguous),
        folded)


def _leet_fold_context(text, ambiguous):
    return _fold_protecting_identifiers(
        text, lambda t: _context_fold_text(t, ambiguous))


def _leet_fold_aggressive(text, table):
    # Whole-token leet: p@55w0rd -> password, p455 -> pass,
    # w0rd -> word, c!ientsecret -> clientsecret under the
    # !->l table. Glyphs fold everywhere in this variant
    # only; the plain variant keeps digit-suffix rules
    # meaningful.
    return _fold_protecting_identifiers(
        text, lambda t: t.translate(table))


# Compound-subject parts that are not subjects alone but
# complete a compound across a separator (client-secret,
# api-key): the guided fold may recover them per run.
_GUIDED_COMPOUND_PARTS = frozenset((
    "client", "api", "access", "refresh", "id", "private",
    "master", "signing", "encryption", "word", "phrase"))
_GUIDED_VOCAB_INDEX = None
_GUIDED_RUN_MAX = 256


def _guided_vocab_index():
    global _GUIDED_VOCAB_INDEX
    if _GUIDED_VOCAB_INDEX is None:
        index = {}
        for word in _SEGMENT_VOCAB | _GUIDED_COMPOUND_PARTS:
            index.setdefault(word[0], []).append(word)
        _GUIDED_VOCAB_INDEX = index
    return _GUIDED_VOCAB_INDEX


def _glyph_letters(ch):
    """Letters a run character can fold to (itself for a
    letter, the deterministic letter, or i/l for an
    ambiguous glyph); empty for a boundary digit/symbol
    that can only be kept."""
    if ch.isalpha():
        return (ch.lower(),)
    if ch in _LEET_DETERMINISTIC:
        return (_LEET_DETERMINISTIC[ch],)
    if ch in _LEET_AMBIGUOUS:
        return ("i", "l")
    return ()


def _guided_run(run):
    """Vocabulary-guided fold of one run (B-BIND-R34a): a
    closed-vocabulary DP parse of the whole run where each
    letter piece is a subject/filler/copula/compound-part
    word spelled with leet glyphs -- ambiguous positions
    choose i/l independently, so mixed spellings fold in
    one variant (cr3d3nt141 -> credential, p1nva1ue ->
    pinvalue, p1ncredentia! -> pincredential) -- and
    digit/symbol pieces are kept as boundary segments
    (credentia1130 -> credential130, 73sessionkey keeps
    its 73). Head/tail glyphs may fold or stay, whichever
    the parse needs (70ken -> token, credentia10 ->
    credential0). Returns None when no parse covers the
    run (descriptive runs: tokenizer, signature, banana)
    or the run exceeds the guided bound; screened strings
    are <=128 chars, so the 256 bound only skips oversized
    direct screens, which keep the single-mapping folds."""
    n = len(run)
    if n > _GUIDED_RUN_MAX or not _LEET_GLYPH_RE.search(run):
        return None
    index = _guided_vocab_index()
    # best[i] = (vocab chars, -kept chars) for run[i:], or
    # None when run[i:] cannot parse; choice[i] = (next i,
    # output piece).
    best = [None] * (n + 1)
    choice = [None] * n
    best[n] = (0, 0)
    for i in range(n - 1, -1, -1):
        ch = run[i]
        candidates = []
        if not ch.isalpha():
            # Keep one boundary digit/symbol character.
            if best[i + 1] is not None:
                candidates.append(
                    ((best[i + 1][0], best[i + 1][1] - 1),
                     i + 1, ch))
        for first in _glyph_letters(ch):
            for word in index.get(first, ()):
                end = i + len(word)
                if end > n or best[end] is None:
                    continue
                if all(word[j] in _glyph_letters(run[i + j])
                       for j in range(len(word))):
                    candidates.append(
                        ((best[end][0] + len(word),
                          best[end][1]), end, word))
        if candidates:
            score, nxt, piece = max(candidates)
            best[i] = score
            choice[i] = (nxt, piece)
    if best[0] is None or best[0][0] < 2:
        return None
    pieces = []
    i = 0
    while i < n:
        nxt, piece = choice[i]
        pieces.append((piece, i, nxt))
        i = nxt
    out = []
    for pos, (piece, start, nxt) in enumerate(pieces):
        out.append(piece)
        # A weak subject spelled with leet glyphs plus a
        # kept tail digit (s35510n9 -> session + 9) is not
        # the plain weak glued-digit alias (session2 /
        # key123456 limit): keep the digit as its own
        # deciding segment instead of letting the weak
        # merge swallow it.
        if (piece in _WEAK_SUBJECTS
                and any(c in _LEET_GLYPHS
                        for c in run[start:nxt])
                and pos + 1 < len(pieces)
                and pieces[pos + 1][0].isdigit()
                # ...except the benign identifier spellings
                # themselves leet-spelled (4uth0 / 04uth2
                # read as auth0 / oauth2 and pass like them).
                and (piece, pieces[pos + 1][0])
                not in (("auth", "0"), ("oauth", "2"))):
            out.append("-")
    return "".join(out)


def _leet_fold_guided(text):
    def fold(t):
        return re.sub(
            r"[A-Za-z0-9@!$|]+",
            lambda m: _guided_run(m.group())
            or _context_fold_text(m.group(), "i"), t)
    return _fold_protecting_identifiers(text, fold)


