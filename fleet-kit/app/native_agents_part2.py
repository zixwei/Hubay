def _strip_trailing_quote_qualifier(value: str):
    """Qualifier word plus a lone trailing quote with no
    opening quote (C5: ChatGPT OpenAI"), stripped together
    like the B2 extra-closer qualifier. Alphabetic
    qualifier only, so version suffixes never strip."""
    v = value.strip()
    if not v or v[-1] not in "\"'":
        return None
    match = _TRAILING_QUOTE_QUALIFIER_RE.match(v)
    if not match:
        return None
    qualifier = match.group(2)
    # F1: a digit-leet qualifier word (0penAI) strips like
    # its alphabetic form; a pure digit tail (ChatGPT 4")
    # has no letter and never strips.
    if not any(ch.isalpha() for ch in qualifier):
        return None
    return match.group(1).strip() or None


_EXTRA_CLOSER_QUALIFIER_RE = re.compile(
    r"^(.+?)[\s\-_/.]+([^\s()\[\]{}]+)[)\]}]+$")
# A qualifier word may carry digit leet (F1: 0penAI, Op3nAI,
# xA1) but must contain a letter, so pure digit/version
# tails never qualify as qualifier words.
_QUALIFIER_WORD = r"[^\W_]*[^\W\d_][^\W_]*"
_TRAILING_ALPHA_WORD_RE = re.compile(
    r"^(.+?)[\s\-_/.]+(" + _QUALIFIER_WORD + r")$",
    re.UNICODE)


def _strip_extra_closer_qualifier(value: str):
    """Qualifier word plus unmatched closer (B2: "ChatGPT
    OpenAI)", "Grok xAI]"): strip word and closer together.
    Alphabetic qualifier only, so version suffixes ("ChatGPT
    4)") never strip. The only-delete-closer reading is kept
    alongside, and longest-alias match keeps "Grok Bot)" on
    grok-bot."""
    v = value.strip()
    if not v or v[-1] not in ")]}" and unicodedata.category(
            v[-1]) not in ("Pe", "Pf"):
        return None
    v = v.translate(_BRACKET_TRANSLATE)
    match = _EXTRA_CLOSER_QUALIFIER_RE.match(v)
    if not match:
        return None
    qualifier = match.group(2)
    if not any(ch.isalpha() for ch in qualifier):
        return None
    return match.group(1).strip() or None


_TRAILING_RESIDUE_RE = re.compile(r"(?:[^\w]|_)+$")
# F2: the qualifier may be a multiword phrase ("@Open AI",
# "@AI Editor"), not only a single word.
_SYMBOL_QUALIFIER_RE = re.compile(
    r"^(.+?)((?:[^\w]|_)+)(" + _QUALIFIER_WORD
    + r"(?:[\s\-_/.]+" + _QUALIFIER_WORD
    + r")*)(?:(?:[^\w]|_)+)?$",
    re.UNICODE)
_TRAILING_DIGIT_TAIL_RE = re.compile(
    r"^(.+?)([\s\-_/.]*)(\d+)$")


def _has_unmatched_closer(value: str) -> bool:
    """True when some closer has no opener before it
    ("ChatGPT OpenAI) (xAI", D3). Bracket/quote-bracket
    characters unify to ( / ) first."""
    depth = 0
    for ch in value.translate(_BRACKET_TRANSLATE):
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return True
            depth -= 1
    return False


def _strip_symbol_qualifier(value: str,
                            guard_group_tail: bool = False):
    """Qualifier word with symbol residue on its left
    (E1: "ChatGPT @OpenAI", "ChatGPT@OpenAI"). A plain
    space separator is a bare qualifier word and never
    strips here ("ChatGPT extra" stays legitimate), and
    a possessive "'s" never strips ("Cursor's")."""
    v = value.strip()
    match = _SYMBOL_QUALIFIER_RE.match(v)
    if not match:
        return None
    prefix, separator, qualifier = match.groups()
    prefix = prefix.strip()
    if not prefix or not prefix[-1].isalnum():
        return None
    if not any(not ch.isspace() for ch in separator):
        return None
    if (qualifier.split()[0].lower() == "s"
            and "'" in separator):
        return None
    # E3: a closer/quote in the separator that closes a
    # group opened in the prefix is a group tail, not a
    # symbol qualifier ("ChatGPT (OpenAI) extra"); in the
    # placeholder-expanded reading the opener may already
    # be deleted, so guard_group_tail rejects any closer
    # separator there (the qualifier-first reading still
    # strips genuine "ChatGPT )OpenAI").
    if any(ch in ")]}" or unicodedata.category(ch)
           in ("Pe", "Pf") for ch in separator):
        translated = prefix.translate(_BRACKET_TRANSLATE)
        if translated.count("(") > translated.count(")"):
            return None
        if guard_group_tail:
            return None
    for quote in "\"'":
        if quote in separator and prefix.count(quote) % 2:
            return None
    return prefix


def _is_digit_shield(value: str, left: int, right: int) -> bool:
    """F3: digit run value[left:right+1] glued to a word on
    one side with another word beyond a separator on the
    other ("Codex0 CLI", "Chat0 GPT", "Codex 0CLI",
    "OpenAI 0\u20achatGPT"). It only blocks the product
    token from cutting out. A digit tail with no following
    word ("Cursor7@", "ChatGPT 777777777"), a trailing
    residue symbol alone ("ChatGPT 4@"), or a digit token
    between separators ("Codex 0 CLI") is version-like."""
    def immediate(idx, step):
        if not 0 <= idx < len(value):
            return False
        if value[idx].isalpha():
            return True
        if value[idx] not in _LEET_SYMBOL_READINGS:
            return False
        far = idx + step
        while 0 <= far < len(value) \
                and not value[far].isalnum():
            far += step
        return (0 <= far < len(value)
                and value[far].isalpha())

    def word_beyond(start, step):
        idx = start
        skipped = False
        while 0 <= idx < len(value) \
                and not value[idx].isalnum():
            skipped = True
            idx += step
        return (skipped and 0 <= idx < len(value)
                and value[idx].isalpha())

    return ((immediate(left - 1, -1)
             and word_beyond(right + 1, 1))
            or (immediate(right + 1, 1)
                and word_beyond(left - 1, -1)))


def _shield_digit_deletions(value: str) -> list:
    """Candidates with one F3 shield digit run deleted, so
    qualifier stripping sees the form the digit shielded
    ("ChatGPT0 (OpenAI)" -> "ChatGPT (OpenAI)",
    "ChatGPT 0@OpenAI" -> "ChatGPT @OpenAI"). The closure
    iterates for multiple runs."""
    out = []
    for match in re.finditer(r"\d+", value):
        if _is_digit_shield(value, match.start(),
                            match.end() - 1):
            out.append(value[:match.start()]
                       + value[match.end():])
    return out


def _qualifier_variants(value: str,
                        guard_group_tail: bool = False) -> set:
    """Closure of qualifier-stripping readings: bracket/quote
    groups, extra-closer qualifier words (then further
    alphabetic qualifier words, "ChatGPT Open AI)"), each
    alongside the unstripped reading.

    D2: trailing quote/closer residue strips as a run
    (ChatGPT OpenAI"", ChatGPT (OpenAI)", ChatGPT
    (official))))'), then the qualifier word under it
    strips via the extra-closer flag; possessives never
    end in a quote run, so "Cursor's Editor" is untouched.
    D3: an unmatched closer anywhere sets the extra-closer
    flag, so a bracket-group strip that silently eats the
    closer ("ChatGPT OpenAI) (xAI" -> "ChatGPT OpenAI")
    still lets the qualifier word strip after it. The DP
    suffix check reuses this closure, so both paths share
    the semantics. E1: trailing residue is any non-
    alphanumeric run (ChatGPT OpenAI@ / OpenAI. / OpenAI!),
    and a qualifier word tolerates symbol residue on its
    left too (ChatGPT @OpenAI); digit tails never strip
    (ChatGPT 4@ / Cursor7@ stay legitimate). E3: with
    guard_group_tail (the placeholder-expanded reading,
    where deleting "(" manufactures an unmatched closer),
    a bare word after a closer never strips, so
    "ChatGPT (OpenAI) extra" stays legitimate; the
    qualifier-first reading keeps D3 chains."""
    if all(c.isalnum() for c in value):
        return {value}
    seen = {(value, False)}
    queue = [(value, False)]
    while queue:
        current, extra_closer = queue.pop()
        if not extra_closer and _has_unmatched_closer(current):
            extra_closer = True
            if (current, True) not in seen:
                seen.add((current, True))
                queue.append((current, True))
        candidates = [(_strip_qualifiers(current), extra_closer)]
        candidates += [
            (candidate, extra_closer)
            for candidate in _strip_quote_qualifiers(current)
        ]
        stripped = _strip_extra_closer_qualifier(current)
        if stripped is not None:
            candidates.append((stripped, True))
        stripped = _strip_trailing_quote_qualifier(current)
        if stripped is not None:
            candidates.append((stripped, True))
        stripped = _strip_symbol_qualifier(
            current, guard_group_tail=guard_group_tail)
        if stripped is not None:
            candidates.append((stripped, True))
        if _DIGIT_RE.search(current):
            candidates += [
                (candidate, extra_closer)
                for candidate
                in _shield_digit_deletions(current)
            ]
        residue = _TRAILING_RESIDUE_RE.sub(
            "", current.translate(_BRACKET_TRANSLATE)).strip()
        if residue and residue != current.strip():
            candidates.append((residue, True))
        # F3 composite: a digit tail after qualifier
        # evidence (group/quote/symbol qualifier or an
        # unmatched closer) is a shield, not a version
        # suffix -- "ChatGPT OpenAI) (xAI) 777777777" and
        # "ChatGPT @OpenAI 777" strip the digits, then the
        # qualifier. A bare digit tail ("ChatGPT 777",
        # "Cursor AI 777") has no qualifier evidence in
        # its prefix and stays version-like.
        digit_tail = (
            _TRAILING_DIGIT_TAIL_RE.match(current.strip())
            if current.strip()[-1:].isdigit() else None)
        if digit_tail:
            prefix = digit_tail.group(1).strip()
            # A digit glued to a bare word ("Cursor7" after
            # residue stripping) is a version suffix, and
            # the extra-closer flag alone (set by residue
            # stripping, "ChatGPT 4@") is not qualifier
            # evidence: the prefix itself must carry a
            # symbol, and the digits must be separated
            # from it or glued to that symbol.
            if (prefix and re.search(r"[^\w\s]", prefix)
                    and (digit_tail.group(2)
                         or not prefix[-1].isalnum())):
                candidates.append((prefix, extra_closer))
        if extra_closer:
            match = _TRAILING_ALPHA_WORD_RE.match(current.strip())
            if match:
                prefix = match.group(1).strip()
                if not (guard_group_tail and prefix
                        and (prefix[-1] in ")]}"
                             or unicodedata.category(prefix[-1])
                             in ("Pe", "Pf"))):
                    candidates.append((prefix, True))
        for candidate, flag in candidates:
            if (candidate and len(candidate) < len(current)
                    and (candidate, flag) not in seen):
                seen.add((candidate, flag))
                queue.append((candidate, flag))
    return {candidate for candidate, _flag in seen}


def _normalize(product) -> str:
    """Spaced normalization: fold visual respellings with the Dart
    closure table, strip trailing qualifiers, treat any
    non-alphanumeric run as a separator. Exact alias match after
    this catches word-boundary respellings; _compact_key below
    catches separator insertion inside a word (#304 F-A).
    Non-strings normalize to "" instead of raising."""
    if not isinstance(product, str):
        return ""
    value = _fold_unicode(product)
    # Strip (c)/(r)/TM before NFKD decomposes TM into letters.
    value = value.translate(str.maketrans("", "", "\u00a9\u00ae\u2122"))
    value = unicodedata.normalize("NFKD", value)
    value = "".join(
        ch for ch in value
        if unicodedata.category(ch) not in ("Cf", "Mn", "Me", "Mc"))
    value = _fold_unicode(value).lower()
    value = _strip_qualifiers(value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _equivalence_fold(compact: str) -> str:
    """ASCII visual equivalence, same as Dart _equivalenceFold
    plus cl->d (#304 F-C + residual observation): rn->m,
    l/1->i, 0->o, cl->d, iterated to a fixed point. Candidate
    and aliases fold identically, so legitimate rn names
    (Ernest/Gernot) still miss every target."""
    if not _EQUIVALENCE_RE.search(compact):
        return compact
    current = compact
    for _ in range(4):
        nxt = (current.replace("rn", "m").replace("cl", "d")
               .replace("l", "i").replace("1", "i")
               .replace("0", "o"))
        if nxt == current:
            break
        current = nxt
    return current


def _equivalence_folds(compact: str) -> set:
    """Both equivalence orders (C2): the plain fold, plus
    the reading where 1/i after c first reads as l so the
    cl->d fold fires (codexc1i / CodexcIi -> codexdi, the
    fold of alias codexcli). The plain fold alone turns
    c1/ci into ci and never reaches the d reading; the
    union only adds that reading, aliases fold identically
    under both, so no alias form changes."""
    folds = {_equivalence_fold(compact)}
    if "c1" in compact or "ci" in compact:
        current = compact
        for _ in range(4):
            nxt = current.replace("c1", "d").replace("ci", "d")
            if nxt == current:
                break
            current = nxt
        folds.add(_equivalence_fold(current))
    return folds


def _expand_digit_readings(value: str) -> set:
    """Per-position digit readings (B1 digit side: C7od3x
    needs 7 deleted and 3 mapped in one label). An internal
    digit (letters both sides) maps to its leet letter or
    deletes as an inserted separator; a boundary digit maps
    or stays, never deletes, so version-like names (Cursor7,
    ChatGPT 4) remain legitimate -- except an F3 digit
    shield glued between a word and a following word
    (Codex0 CLI), which deletes. 0/1/6 keep their digit for
    the equivalence / six readings downstream."""
    if not _DIGIT_RE.search(value):
        return {value}
    positions = [i for i, ch in enumerate(value) if ch.isdigit()]
    readings = []
    run_ids = []
    internal_flags = []
    shield_flags = []
    for i in positions:
        ch = value[i]
        mapped = {"9": "g", "3": "e", "4": "a", "5": "s",
                  "7": "t", "8": "b"}.get(ch, ch)
        # Internal = the digit run sits inside a word (letters
        # flank the run), so adjacent digits can still split
        # map/delete (cod37x); a space-separated digit token
        # is boundary. A boundary run may delete at most one
        # digit and never its only digit (97rok / ChatGP77
        # split map/delete, but Cursor7 / ChatGPT 4 / Cursor77
        # version suffixes never delete away).
        left = i
        while left > 0 and value[left - 1].isdigit():
            left -= 1
        right = i
        while right < len(value) - 1 and value[right + 1].isdigit():
            right += 1
        internal = (left > 0 and value[left - 1].isalpha()
                    and right < len(value) - 1
                    and value[right + 1].isalpha())
        shield = _is_digit_shield(value, left, right)
        options = (mapped, "") if internal else (mapped, ch, "")
        readings.append(tuple(dict.fromkeys(options)))
        run_ids.append(left)
        internal_flags.append(internal)
        shield_flags.append(shield)
    if len(positions) <= 8:
        choices = [()]
        for options in readings:
            choices = [c + (o,) for c in choices for o in options]
    else:
        choices = []
        for uniform in range(2):
            base = tuple(
                r[min(uniform, len(r) - 1)] for r in readings)
            choices.append(base)
            for i, options in enumerate(readings):
                for option in options:
                    if option != base[i]:
                        choices.append(
                            base[:i] + (option,) + base[i + 1:])
    def _allowed(choice):
        deletions = {}
        run_sizes = {}
        for run_id, internal, shield, option in zip(
                run_ids, internal_flags, shield_flags, choice):
            if internal or shield:
                continue
            run_sizes[run_id] = run_sizes.get(run_id, 0) + 1
            if option == "":
                deletions[run_id] = deletions.get(run_id, 0) + 1
        return all(
            deletions.get(run_id, 0) <= 1
            and not (size == 1 and deletions.get(run_id, 0))
            for run_id, size in run_sizes.items())
    choices = [c for c in choices if _allowed(c)]
    variants = set()
    for choice in choices:
        out = []
        pos = 0
        for i, replacement in zip(positions, choice):
            out.append(value[pos:i])
            out.append(replacement)
            pos = i + 1
        out.append(value[pos:])
        variants.add("".join(out))
    return variants


