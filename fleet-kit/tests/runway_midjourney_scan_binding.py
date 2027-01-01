def _pwd_path_legal(candidate, token):
    """Bare pwd is also the working-directory name: a
    digit-free alpha path value stays legal, carrier
    forms (pwdValue/PWD_VALUE) never use this."""
    seg = r"\.?[A-Za-z]+(?:[-._][A-Za-z]+)*"
    return _components(candidate) == ["pwd"] and bool(
        re.fullmatch(r"(?:/|~/)" + seg + r"(?:/" + seg
                     + r")*/?", token))


def _label_of(key):
    if str(key) in _CN_LABELS:
        return str(key)
    # Parsed channel shares the skeleton fold +
    # wildcard residual (B-ESC-R53).
    folded = _normalize(str(key))
    wild = "".join(
        "\u0001" if ord(c) > 127 and c.isalpha() and not (0x2E80 <= ord(c) <= 0x9FFF or 0xF900 <= ord(c) <= 0xFAFF) else c
        for c in str(key))
    for cand in (folded, wild):
        if _label_match(_components(cand), _LABELS):
            return "".join(_components(cand))
    return None


_LABEL_COMPONENTS = {
    "apikey": ("api", "key"), "secretkey": ("secret", "key"),
    "accesstoken": ("access", "token"),
    "authtoken": ("auth", "token"),
    "bearertoken": ("bearer", "token"),
    "refreshtoken": ("refresh", "token"),
    "idtoken": ("id", "token"),
    "sessiontoken": ("session", "token"),
    "privatekey": ("private", "key"),
    "clientsecret": ("client", "secret"),
    "apisecret": ("api", "secret"),
    "sharedsecret": ("shared", "secret"),
    "signingkey": ("signing", "key"),
    "encryptionkey": ("encryption", "key"),
    "accesskey": ("access", "key"),
    "secretaccesskey": ("secret", "access", "key"),
    "sessionkey": ("session", "key"),
    "masterkey": ("master", "key"),
    "setcookie": ("set", "cookie"),
}

# B-LBL-R51: label scan boundary single definition --
# ident start set [A-Za-z0-9_] (so _pwd/9pwd bind),
# previous char must not be alnum/underscore, same at
# binding/CLI/query/fragment/comment entries.
_IDENT_RE = re.compile(
    r"[A-Za-z0-9_\u0001][A-Za-z0-9\u0001]*"
    r"(?:[_\-./ \t]+[A-Za-z0-9\u0001]+){0,6}")
_VALUE_RE = re.compile(r"[^\s,;|]+")


_WEAK_CANONICAL = set(".,/'\"\u2022\u00b7\u00bb\u00ab"
                      "\u2026\u3001\u3002")
_NAME_PROTO = (("COLON", ":"), ("ARROW", ">"),
               ("EXCLAMATION", "!"), ("CLICK", "|"),
               ("TILDE", "~"), ("VERTICAL LINE", "|"),
               ("TRIANGULAR BULLET", ">"))


@functools.lru_cache(maxsize=4096)
def _skeleton_char(ch):
    """Confusable skeleton prototype of one separator
    candidate (B-SEP-R53, same single point as the
    label fold): NFKC fold, Unicode-name prototype
    (COLON/ARROW/CLICK/...), and Po-category
    punctuation outside the canonical weak set folds
    to the colon prototype. Canonical weak punctuation
    (bullet/middot/guillemet/comma/period) stays weak;
    its non-canonical Po homoglyphs are strong."""
    folded = unicodedata.normalize("NFKC", ch)
    if len(folded) == 1 and folded != ch:
        return folded
    name = unicodedata.name(ch, "")
    for kw, proto in _NAME_PROTO:
        if kw in name:
            return proto
    if ord(ch) > 127 \
            and unicodedata.category(ch) == "Po" \
            and ch not in _WEAK_CANONICAL:
        return ":"
    return ch


@functools.lru_cache(maxsize=4096)
def _is_strong_char(ch):
    """Single strong-separator classification
    (B-SEP-R52b): ASCII operators, Unicode symbol
    categories, arrow-name and colon-name forms.
    Sm confusables (identical-to, colon-equals, ratio,
    divides) and Dingbats/supplemental arrows classify
    by category/name, never by codepoint list."""
    sk = _skeleton_char(ch)
    if sk != ch:
        return sk in ":=|;~<>&!^*%@#?"
    if ch in ":=|;~<>&!^*%@#?":
        return True
    if ch in "+\u2212":
        # Weak glue tier (known limitation), although
        # Unicode classifies both as Sm.
        return False
    if unicodedata.category(ch) in ("Sm", "Sc", "Sk", "So"):
        return True
    name = unicodedata.name(ch, "")
    return "ARROW" in name or "COLON" in name


def _placeholder_at(text, i):
    """Placeholder match starting exactly at i, or None.
    Angle form must close; brace/dollar forms are the
    env-name grammar. Linear: bounded inner length."""
    if i >= len(text) or text[i] not in "<{$":
        return None
    return _PLACEHOLDER_PREFIX_RE.match(text, i)


def _bound_span(rest, allow_space=False, terminators=None):
    """Shared separator grammar, single entry for every
    bound-value surface (binding, STR-04, CLI, query,
    fragment, comment, SSHPASS). Linear manual scan
    (B-PERF-R52): one pass over the maximal non-alnum
    run, whitespace interleaved between operators is
    part of the run (B-SEP-R52a), the run's first
    character has no enumeration gate (B-SEP-R52b),
    and a placeholder opening stops the run so the
    operator cannot eat it (B-FB-R52). Precedence:
    strong, is, weak dash, space (opt-in). Returns
    (value, strict, value_start, value_end) or None."""
    n = len(rest)
    i = 0
    has_strong = False
    has_operator = False
    dash_count = 0
    dash_non_ascii = False
    dash_space_adjacent = False
    saw_space = False
    run_start = 0
    while i < n:
        ch = rest[i]
        if _placeholder_at(rest, i):
            break
        if _is_strong_char(ch):
            # Skeleton-strong first (B-SEP-R53): letter-
            # class strong forms (Lm/Lo) never reach the
            # alnum break; wrap-strong (backtick, Sk)
            # is not shadowed by the wrap branch.
            if ch == ">" or ch not in _WRAP_OPEN + _WRAP_CLOSE:
                has_operator = True
                has_strong = True
                i += 1
                continue
            # Glued wrap-strong binds; wrap before space
            # or an operator is mere interleave.
            if i + 1 < n and (rest[i + 1].isalnum()
                              or rest[i + 1] in "_\u0001"
                              or _placeholder_at(rest, i + 1)
                              or rest[i + 1] in _WRAP_OPEN):
                has_operator = True
                has_strong = True
            i += 1
            continue
        if ch == "_":
            # Weak glue follows (B-SEP-R53): underscore
            # run joins the separator run only when an
            # operator / placeholder follows it.
            j = i
            while j < n and (rest[j] == "_"
                             or rest[j].isspace()
                             or rest[j] in _WRAP_OPEN
                             + _WRAP_CLOSE):
                if _placeholder_at(rest, j):
                    break
                j += 1
            if j < n and (_is_strong_char(rest[j])
                          or _placeholder_at(rest, j)):
                has_operator = True
                i = j
                continue
            break
        if ch.isalnum() or ch == "\u0001":
            break
        if ch.isspace():
            j = i
            while j < n and rest[j].isspace():
                j += 1
            if dash_count and j < n and not (
                    rest[j].isalnum() or rest[j] == "_"):
                dash_space_adjacent = True
            if j < n and (not rest[j].isalnum()
                          or _is_strong_char(rest[j])) \
                    and not _placeholder_at(rest, j):
                # Space-interleaved operator pair: the
                # run continues past the whitespace.
                # Skeleton-strong first (B-SEP-R54): a
                # strong Lm/Lo prototype (colon/arrow/
                # click name) after whitespace is an
                # operator, not a word start, even
                # though it is alphanumeric by class.
                saw_space = True
                i = j
                continue
            saw_space = True
            i = j
            break
        if ch in _WRAP_OPEN or ch in _WRAP_CLOSE:
            # Wrap interleave; a placeholder opening was
            # already stopped above. Glued wrap directly
            # before a value token binds as separator
            # (password[hunter2x]); wrap before space /
            # operator is interleave (password: [ req ]).
            if i + 1 < n and (rest[i + 1].isalnum()
                              or rest[i + 1] in "_\u0001"
                              or _placeholder_at(rest, i + 1)):
                has_operator = True
                has_strong = True
            i += 1
            continue
        is_dash = unicodedata.category(ch) == "Pd" \
            or ch == "\u2212"
        if is_dash:
            nxt = rest[i + 1] if i + 1 < n else ""
            if ch in "-\u2212" and not dash_count \
                    and not saw_space and not has_strong \
                    and ((nxt.isalnum()
                          and not _is_strong_char(nxt))
                         or nxt == "_"):
                break  # glued single hyphen: known limit
            has_operator = True
            dash_count += 1
            if ch not in "-\u2212":
                dash_non_ascii = True
            if saw_space or (i > run_start
                             and rest[i - 1].isspace()):
                dash_space_adjacent = True
            i += 1
            continue
        if not _is_strong_char(ch):
            # Weak glue (+-/.,) and descriptive symbols
            # join the run only when an operator follows
            # (bullet-equals, slash-equals); directly
            # before a value they are the value prefix
            # (pwd=/home/user keeps its leading slash).
            j = i + 1
            while j < n and rest[j].isspace():
                j += 1
            follows = j < n and (
                _is_strong_char(rest[j])
                or not (rest[j].isalnum()
                        or rest[j] == "_"))
            if not follows and unicodedata.category(ch) \
                    not in ("Cf", "Cc"):
                break
            has_operator = True
            i += 1
            continue
        has_operator = True
        has_strong = True
        i += 1
    # is-tier: word separator after optional wrap/space.
    if not has_strong and not dash_count:
        m = re.match(
            r"[\]\)\}>\"'`]*\s+(?:is)\s+"
            r"|[\]\)\}>\"'`]*\s*(?:\u4e3a|\u662f)\s*",
            rest, re.I)
        if m:
            inner = _bound_span(
                rest[m.end():], allow_space, terminators)
            if inner:
                return (inner[0], inner[1],
                        m.end() + inner[2],
                        m.end() + inner[3])
            vm = re.match(r"[^\s,;|]+", rest[m.end():])
            if vm:
                return (vm.group(0), False, m.end(),
                        m.end() + vm.end())
            return None
    dash_binds = bool(dash_count) and (
        dash_non_ascii or dash_count >= 2
        or dash_space_adjacent or saw_space and dash_count)
    # saw_space alone with a glued single hyphen is the
    # space-adjacent case ("password -hunter2x" /
    # "password- hunter2x"); a lone glued hyphen with
    # no space anywhere stays a known limitation.
    if not has_strong and not dash_binds:
        if allow_space and saw_space and not has_operator:
            pass  # space tier below
        elif allow_space and saw_space and dash_count:
            pass
        else:
            return None
    strict = not has_strong
    # Value: placeholder first on the raw remainder.
    pm = _placeholder_at(rest, i)
    if pm:
        suffix = _placeholder_suffix(rest, pm.end())
        if suffix is None:
            return (pm.group(1), strict, pm.start(1),
                    pm.end(1))
        start = rest.find(suffix, pm.end())
        if start < 0:
            start = pm.end()
        return (suffix, strict, start, start + len(suffix))
    # Wrap-open value ([ tok ] / ( tok )): the run scan
    # already consumed wrap and interleaved space; a
    # further wrap/space prefix here is symmetric strip.
    start = i
    while start < n and (rest[start].isspace()
                         or rest[start] in _WRAP_OPEN):
        if _placeholder_at(rest, start):
            break
        start += 1
    pm = _placeholder_at(rest, start)
    if pm:
        suffix = _placeholder_suffix(rest, pm.end())
        if suffix is None:
            return (pm.group(1), strict, pm.start(1),
                    pm.end(1))
        sstart = rest.find(suffix, pm.end())
        return (suffix, strict,
                sstart if sstart >= 0 else pm.end(),
                (sstart if sstart >= 0 else pm.end())
                + len(suffix))
    value_re = _VALUE_RE if terminators is None else re.compile(
        r"[^\s" + re.escape(terminators) + r"]+")
    vm = value_re.match(rest[start:])
    if not vm:
        return None
    return (vm.group(0), strict, start, start + vm.end())


def _bound_value(rest, allow_space=False, terminators=None):
    span = _bound_span(rest, allow_space, terminators)
    return (span[0], span[1]) if span else None


