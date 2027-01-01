def _fold_pipelines(raw: str) -> list:
    """Deterministic fold pipelines on placeholder-protected
    text: with and without NFKD (B3), format/combining marks
    removed, folded again and lowercased."""
    v = _fold_unicode(raw)
    # Strip TM before NFKD decomposes it into letters; (c)
    # and (r) are placeholder-protected in this path (B5/C3),
    # so only a bare TM sign reaches this strip.
    v = v.translate(str.maketrans("", "", "\u2122"))
    decomposed = unicodedata.normalize("NFKD", v)
    # The no-NFKD reading (B3) only differs when NFKD
    # actually decomposes something.
    variants = [decomposed] if decomposed == v else [decomposed, v]
    out = []
    for variant in variants:
        stripped = "".join(
            ch for ch in variant
            if unicodedata.category(ch)
            not in ("Cf", "Mn", "Me", "Mc"))
        out.append(_fold_unicode(stripped).lower())
        if stripped != variant:
            # Marks-retained reading: a variation selector
            # or combining mark tail is symbol residue on
            # the qualifier ("ChatGPT OpenAI\ufe0f"), which
            # mark stripping would erase into a bare
            # qualifier word that never strips.
            out.append(_fold_unicode(variant).lower())
    return out


def _compact_forms(product) -> set:
    """Compact forms (Dart _compactSlug口径): fold, expand
    leet readings per position, strip qualifiers, delete
    every non-[a-z0-9] -- separator insertion anywhere
    (C.ursor, C ursor), Hangul/braille fillers, Mc marks and
    legacy-row NULs all vanish (#304 F-A/F-D/F-E/F-H).
    Candidate pipelines run with and without NFKD (B3: Dart
    deletes fraction/circled-digit insertions like C½ursor
    where NFKD expands them into digit strings that pollute
    the compact form; the union only adds readings). "6"
    yields both g and b readings."""
    if not isinstance(product, str):
        return set()
    forms = set()
    seen_protected = set()

    def add_candidate(cand):
        for base in _expand_digit_readings(cand):
            compact = _NON_ALNUM_RE.sub("", base)
            for reading in _six_readings(compact):
                forms.update(_equivalence_folds(reading))

    for raw in _multi_leet_variants(product):
        protected = _protect(raw, strip_pua=True)
        for piped in _fold_pipelines(protected):
            # Multi-character leet and leet symbols can also
            # emerge from the fold/NFKD (fullwidth forms).
            for variant in _multi_leet_variants(_unprotect(piped)):
                protected2 = _protect(variant)
                if protected2 in seen_protected:
                    continue
                seen_protected.add(protected2)
                # Qualifier-first reading (E3): bracket
                # pairing is still intact, so a matched
                # group plus a bare tail word never strips,
                # while D3 extra-closer chains do.
                for cand in _qualifier_variants(variant):
                    for expanded in _expand_placeholders(
                            _protect(cand)):
                        add_candidate(expanded)
                # Expanded reading: qualifier words carrying
                # leet symbols strip after expansion, with
                # the group-tail guard against the unmatched
                # closer a deleted "(" manufactures (E3).
                for expanded in _expand_placeholders(protected2):
                    for cand in _qualifier_variants(
                            expanded, guard_group_tail=True):
                        add_candidate(cand)
    return {f for f in forms if f}


def _six_readings(compact: str) -> set:
    """Every per-position g/b reading of "6" (#304 residual
    F-G3: 6rok 6ot needs g then b in one label). More than
    eight sixes only needs the two uniform readings here:
    the candidate path routes labels with >8 digits to the
    DP matcher below, which has no cap (C1/C4)."""
    positions = [i for i, ch in enumerate(compact) if ch == "6"]
    if not positions:
        return {compact}
    if len(positions) > 8:
        return {compact.replace("6", "g"), compact.replace("6", "b")}
    readings = {compact}
    for i in positions:
        readings = {r[:i] + c + r[i + 1:]
                    for r in readings for c in "gb"}
    return readings


# Keys themselves are aliases too ("grok-bot" normalizes to
# "grok bot"); every alias above is stored pre-normalized and
# re-normalized here so the table cannot drift from _normalize.
_ALIAS_TO_KEY = {
    _normalize(alias): key
    for key, (_label, aliases, _wake) in NATIVE_PRODUCTS.items()
    for alias in aliases | {key}
}
_COMPACT_TO_KEY = {}
for _key, (_label, _aliases, _wake) in NATIVE_PRODUCTS.items():
    for _alias in _aliases | {_key}:
        for _form in _compact_forms(_alias):
            # E1 qualifier stripping can derive a shorter
            # product's form from a longer alias
            # ("grok-bot" -> "grok"); the exact alias form
            # already registered wins, never overwritten.
            _COMPACT_TO_KEY.setdefault(_form, _key)


# --- C1/C4: targeted DP matcher for large expansions ---
# Enumerating per-position readings is exact for small labels
# but capped beyond 8 symbols/digits (C1 bypasses needing two
# deviations past the cap) and exponential when both counts
# are high (C4: 8 symbols x 8 digits took ~11s on a 40-char
# label). For those labels, match against the finite alias
# set directly: DP over (position, alias-trie node,
# equivalence buffer, digit-run context), where every
# per-position reading is a transition instead of an
# enumerated combination. No cap, polynomial in label length
# (states are bounded by trie nodes x buffer x run context),
# and the same readings/qualifier/digit-run semantics as the
# enumeration path. Small labels keep the enumeration path
# that the B1-B6 matrices already proved.
_ALIAS_TRIE_CHILDREN = [{}]
_ALIAS_TRIE_TERMINAL = [None]
for _form in _COMPACT_TO_KEY:
    _node = 0
    for _ch in _form:
        _next = _ALIAS_TRIE_CHILDREN[_node].get(_ch)
        if _next is None:
            _next = len(_ALIAS_TRIE_CHILDREN)
            _ALIAS_TRIE_CHILDREN[_node][_ch] = _next
            _ALIAS_TRIE_CHILDREN.append({})
            _ALIAS_TRIE_TERMINAL.append(None)
        _node = _next
    _ALIAS_TRIE_TERMINAL[_node] = _form


def _trie_output(node: int, chars: str):
    for ch in chars:
        node = _ALIAS_TRIE_CHILDREN[node].get(ch)
        if node is None:
            return None
    return node


def _dp_feed(node: int, pending, emitted: str) -> set:
    """Feed one compact character through the equivalence
    transducer (both fold orders, C2) into the alias trie.
    pending holds a c/r that may still form cl/c1/ci/rn with
    the next emitted character; separators and deletions
    emit nothing and leave pending untouched, matching
    compact-form adjacency."""
    if pending == "c":
        if emitted == "l":
            out = _trie_output(node, "d")
            return {(out, None)} if out is not None else set()
        if emitted in "1i":
            results = set()
            out = _trie_output(node, "d")  # c1/ci -> d order
            if out is not None:
                results.add((out, None))
            out = _trie_output(node, "ci")  # plain fold order
            if out is not None:
                results.add((out, None))
            return results
        node = _trie_output(node, "c")
        if node is None:
            return set()
        pending = None
    elif pending == "r":
        if emitted == "n":
            out = _trie_output(node, "m")
            return {(out, None)} if out is not None else set()
        node = _trie_output(node, "r")
        if node is None:
            return set()
        pending = None
    if emitted in "cr":
        return {(node, emitted)}
    mapped = {"l": "i", "1": "i", "0": "o"}.get(emitted, emitted)
    out = _trie_output(node, mapped)
    return {(out, None)} if out is not None else set()


def _dp_flush(node: int, pending):
    if pending is None:
        return node
    return _trie_output(node, pending)


def _dp_close_run_valid(context, right_alpha: bool,
                        suffix_alpha: bool = False) -> bool:
    """Digit-run deletion rule at run close, same as
    _expand_digit_readings._allowed: internal runs (letters
    both sides) delete freely; F3 shield runs (glued to a
    word, another word beyond the separator) delete; other
    boundary runs delete at most one digit and never their
    only digit. Context is "start"/"alpha"/"non"/
    "word_non" (word then separator)/"shield_non" (shield
    digit deleted, awaiting the following word -- a
    terminal match there needs a letter in the suffix, so
    "Codex0 @@@" stays legitimate), or a digit-run tuple
    (left context kind, run length, deletions)."""
    if context == "shield_non":
        return right_alpha or suffix_alpha
    if not isinstance(context, tuple):
        return True
    left_kind, run_len, deletions = context
    if deletions == 0:
        return True
    if left_kind == "alpha" and (right_alpha
                                 or suffix_alpha):
        return True
    if left_kind in ("word_non", "shield_non") \
            and (right_alpha or suffix_alpha):
        return True
    return deletions <= 1 and not (run_len == 1 and deletions)


def _dp_digit_context(context, deleted: bool):
    if isinstance(context, tuple):
        left_kind, run_len, deletions = context
        return (left_kind, min(2, run_len + 1),
                min(2, deletions + (1 if deleted else 0)))
    left_kind = context if context in (
        "alpha", "word_non", "shield_non") else "other"
    return (left_kind, 1, 1 if deleted else 0)


def _dp_suffix_strippable(suffix: str) -> bool:
    """True when the remaining label can be qualifier-
    stripped away under some reading of its leet symbols,
    reusing the exact qualifier closure on a dummy prefix
    so bracket/quote/extra-closer semantics cannot drift
    from enumeration. Placeholder readings in the suffix
    are independent of the matched prefix: try kept,
    deleted and mapped readings (Codex'\u20acCli strips only
    once \u20ac deletes or maps), plus the multi-character
    leet reading of the suffix."""
    if not suffix:
        return True
    # E2: no bracket/quote pre-filter -- a bare qualifier
    # word plus symbol residue (" AIBeta @@@") strips in
    # enumeration, so the DP suffix check must run the
    # same closure on it instead of returning False.
    bases = {suffix, _MULTI_LEET_RE.sub(
        lambda m: _MULTI_LEET_LETTER[m.lastgroup], suffix)}
    for base in bases:
        # kept / deleted / mapped / mapped-with-fold-reading
        # (D1: euro sign as c in a qualifier word).
        variants = [base, "", "", ""]
        for ch in base:
            if ch in _LEET_SYMBOL_READINGS:
                variants[2] += _LEET_SYMBOL_READINGS[ch]
                extra = _LEET_SYMBOL_EXTRA_READINGS.get(ch, ())
                variants[3] += extra[0] if extra else \
                    _LEET_SYMBOL_READINGS[ch]
            elif unicodedata.category(ch) in ("Ps", "Pi"):
                variants[2] += "c"
                variants[3] += "c"
            else:
                variants[1] += ch
                variants[2] += ch
                variants[3] += ch
        for variant in variants:
            # Residue only after the dummy prefix: an
            # uppercase bare word (" CLI") is not residue
            # (the old [^a-z0-9] class matched uppercase).
            if any(re.fullmatch(r"x(?:[^\w]|_)*", stripped)
                   for stripped
                   in _qualifier_variants("x" + variant)):
                return True
    return False


_DIGIT_EMIT = {"9": "g", "3": "e", "4": "a", "5": "s",
               "7": "t", "8": "b", "0": "0", "1": "1",
               "2": "2"}


def _dp_alias_forms(product: str) -> set:
    """Alias compact forms reachable from product under the
    full per-position reading semantics, with no expansion
    cap. Context tracks the pre-digit-expansion character
    class (start/alpha/non-alpha, or an open digit run) so
    placeholder deletions merging digit runs and kept
    symbols splitting them behave as in enumeration."""
    matched = set()
    protected = _protect(product, strip_pua=True)
    for piped in _fold_pipelines(protected):
        value = _unprotect(piped)
        n = len(value)
        states_by_pos = [set() for _ in range(n + 1)]
        states_by_pos[0].add((0, None, "start"))
        suffix_cache = {}
        for i in range(n + 1):
            states = states_by_pos[i]
            if not states:
                continue
            for node, pending, context in states:
                if not _dp_close_run_valid(
                        context, False,
                        suffix_alpha=any(
                            ch.isalpha()
                            for ch in value[i:])):
                    continue
                flushed = _dp_flush(node, pending)
                if flushed is None:
                    continue
                form = _ALIAS_TRIE_TERMINAL[flushed]
                if form is None:
                    continue
                if i == n:
                    matched.add(form)
                else:
                    strippable = suffix_cache.get(i)
                    if strippable is None:
                        strippable = _dp_suffix_strippable(value[i:])
                        suffix_cache[i] = strippable
                    if strippable:
                        matched.add(form)
            if i == n:
                break
            ch = value[i]
            # Actions: (advance, emitted compact chars,
            # context kind). Multi-character leet is one
            # action alongside the single-character readings
            # of its first character (subset choice, B6/C3).
            actions = []
            multi = _MULTI_LEET_RE.match(value, i)
            if multi is not None:
                actions.append(
                    (multi.end() - i,
                     _MULTI_LEET_LETTER[multi.lastgroup], "alpha"))
            if ch in _LEET_SYMBOL_READINGS:
                actions.append(
                    (1, _LEET_SYMBOL_READINGS[ch], "alpha"))
                # D1 fold reading (euro sign as c), same as
                # the enumeration placeholder expansion.
                for extra in _LEET_SYMBOL_EXTRA_READINGS.get(
                        ch, ()):
                    actions.append((1, extra, "alpha"))
                actions.append((1, "", "same"))   # deleted
                # Kept: separator, but an alphabetic symbol
                # (sharp s) still flanks a digit run as a
                # letter in the pre-expansion string.
                actions.append(
                    (1, "", "alpha" if ch.isalpha() else "non"))
            elif unicodedata.category(ch) in ("Ps", "Pi"):
                actions.append((1, "c", "alpha"))  # bracket as c
                actions.append((1, "", "same"))
                actions.append((1, "", "non"))
            elif ch.isdigit():
                if ch == "6":
                    actions.append((1, "g", "digit"))
                    actions.append((1, "b", "digit"))
                elif ch in _DIGIT_EMIT:
                    actions.append((1, _DIGIT_EMIT[ch], "digit"))
                else:
                    # Non-ASCII digits emit nothing an alias
                    # can match (compact deletes them); the
                    # kept reading still opens a digit run.
                    actions.append((1, "", "digit"))
                actions.append((1, "", "digit_delete"))
            elif ch.isalpha():
                actions.append(
                    (1, ch if "a" <= ch <= "z" else "", "alpha"))
            else:
                actions.append((1, "", "non"))
            for node, pending, context in states:
                for advance, emitted, kind in actions:
                    if kind == "same":
                        next_context = context
                    elif kind == "digit":
                        next_context = _dp_digit_context(
                            context, False)
                    elif kind == "digit_delete":
                        next_context = _dp_digit_context(
                            context, True)
                    elif kind == "alpha":
                        if not _dp_close_run_valid(context, True):
                            continue
                        next_context = "alpha"
                    else:  # "non"
                        if context == "alpha":
                            next_context = "word_non"
                        elif context in ("word_non",
                                         "shield_non"):
                            next_context = context
                        elif isinstance(context, tuple):
                            left_kind, _run, deletions = context
                            if left_kind == "alpha" \
                                    and deletions:
                                # F3 shield deleted; the
                                # following word must still
                                # arrive (terminal guard).
                                next_context = "shield_non"
                            elif not _dp_close_run_valid(
                                    context, False):
                                continue
                            elif left_kind in (
                                    "alpha", "word_non",
                                    "shield_non"):
                                next_context = "word_non"
                            else:
                                next_context = "non"
                        else:
                            next_context = "non"
                    if emitted:
                        fed = _dp_feed(node, pending, emitted)
                    else:
                        fed = {(node, pending)}
                    target = states_by_pos[i + advance]
                    for next_node, next_pending in fed:
                        target.add(
                            (next_node, next_pending, next_context))
    return matched


