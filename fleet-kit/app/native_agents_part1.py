
# key -> (display label, accepted self-reported product aliases,
#         hub_can_wake: an official Hub-triggered execution path
#         exists; False means the product session must call in --
#         Hub task assignment alone executes nothing, and the UI and
#         docs must say so instead of implying a dispatchable member)
NATIVE_PRODUCTS = {
    "chatgpt": (
        "ChatGPT",
        {"chatgpt", "openai chatgpt", "chat gpt", "chatgpt api",
         "chatgptapi", "openaichatgpt"},
        False,  # plugin/MCP in the user's session; no wake API
    ),
    "codex": (
        "Codex",
        {"codex", "openai codex", "codex cli", "codex api",
         "codexcli", "codexapi", "openaicodex"},
        True,  # official SDK/app-server runner (explicit opt-in)
    ),
    "grok": (
        "Grok",
        {"grok", "xai grok", "grok api", "grokapi", "xaigrok"},
        True,  # xAI Responses remote-MCP runner (explicit opt-in);
        # an API runner, not the Grok product session -- docs say so
    ),
    "grok-bot": (
        "Grok Bot",
        {"grok bot", "grokbot", "xai grok bot", "grok bot api",
         "grokbotapi", "xaigrokbot"},
        False,  # custom MCP connector only; no public wake API found
    ),
    "cursor": (
        "Cursor",
        {"cursor", "cursor ai", "cursor editor", "cursor api",
         "cursorai", "cursorapi", "cursoreditor"},
        True,  # Cloud Agents API runner (explicit opt-in)
    ),
}


# Visual-respelling fold, mirrored from the desktop connect-code
# guard (flutter connectable_agents.dart _foldUnicode/_compactSlug/
# _equivalenceFold + unicode_fold.dart closure table, #292/#297).
# Hand enumeration diverged from that table (#304 wuse FAIL F-B:
# 12460/25767 single-substitution bypasses), so the table is
# generated into app/unicode_fold.py by scripts/gen_unicode_fold.py
# and a consistency test pins the two together.


def _fold_unicode_once(raw: str) -> str:
    out = []
    for ch in raw:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            out.append(" ")
        else:
            out.append(UNICODE_FOLD_MAP.get(code, ch))
    return "".join(out)


def _fold_unicode(raw: str) -> str:
    if not _FOLDABLE_RE.search(raw):
        return raw
    current = raw
    for _ in range(4):
        nxt = _fold_unicode_once(current)
        if nxt == current:
            break
        current = nxt
    return current


# Leet symbols/digits the fold table leaves alone or folds
# elsewhere (#304 F-G, residual F-G2/F-G3, B1/B5/B6). A leet
# symbol has three readings, chosen per position independently
# (B1: C+od€x needs "+" deleted and "€" mapped in one label;
# ((ursor needs one "(" deleted and the other mapped):
# mapped to its letter, deleted as an inserted separator, or
# kept as itself (qualifier bracket / quote semantics).
# Symbols the fold table itself rewrites (euro/section/cent
# signs, sharp s, bars) are placeholder-protected before the
# fold pipeline so their leet reading survives (Cod€x,
# Curßor, ©ur$0r); symbols emerging from the fold/NFKD
# (fullwidth forms) are protected after it. "6" reads as both
# g and b per position (F-G3, _six_readings).
_LEET_SYMBOL_READINGS = {
    "@": "a", "$": "s", "+": "t", "\u20ac": "e", "!": "i",
    "(": "c", "\u00a7": "s", "<": "k", "\u00a2": "c",
    # B5 generic-leet siblings.
    "{": "c", "[": "c", "\u00a9": "c", "\u00b0": "o",
    "\u2218": "o", "\u2020": "t", "#": "h", "^": "a",
    "\u00df": "s", "\u00a3": "e", "\u01c3": "i",
    "\u2757": "i", "\u2039": "k", "\u00ab": "k",
    # Vertical bars read as "l" (I/l/1 equivalence) or as
    # separators ("grok|bot"), per position like the rest.
    "|": "l", "\u00a6": "l", "\uff5c": "l", "\u2758": "l",
    "\u2759": "l", "\u275a": "l",
    # C3 siblings of the B5/B6 table: multiplication/ballot
    # crosses read as x, heavy exclamation as i, ruble as p,
    # registered sign as r (or deleted/kept, like (c) above;
    # placeholder protection keeps it from the (r)/TM strip
    # in the fold pipeline).
    "\u2715": "x", "\u2716": "x", "\u2717": "x",
    "\u2718": "x", "\u2755": "i", "\u20bd": "p",
    "\u00ae": "r",
}
_LEET_DIGITS = str.maketrans({"9": "g", "3": "e", "4": "a",
                              "5": "s", "7": "t", "8": "b"})
# Fold-vs-leet conflicts (#304 D1): symbols whose Dart
# closure fold differs from the leet letter lose the fold
# reading once placeholder-protected -- "€" folds to "c"
# but leets to "e", so "€.ursor" / "€0dex" bypassed while
# Dart recognized them. Extra readings restore the fold
# reading per position. Full scan of the table: only "€"
# (c vs e) and "ß" (ss vs s, no alias conflict) differ;
# a test pins that set so a future table change cannot
# silently reopen this.
_LEET_SYMBOL_EXTRA_READINGS = {"\u20ac": ("c",)}
_PLACEHOLDER_OF = {
    ch: chr(0xE000 + i)
    for i, ch in enumerate(_LEET_SYMBOL_READINGS)
}
_PLACEHOLDER_READINGS = {
    placeholder: (ch, letter,
                  _LEET_SYMBOL_EXTRA_READINGS.get(ch, ()))
    for ch, letter in _LEET_SYMBOL_READINGS.items()
    for placeholder in [_PLACEHOLDER_OF[ch]]
}
_PROTECT_TRANSLATE = {ord(ch): ph for ch, ph in _PLACEHOLDER_OF.items()}
_UNPROTECT_TRANSLATE = {ord(ph): ch for ch, ph in _PLACEHOLDER_OF.items()}
_PUA_RE = re.compile("[\ue000-\ue0ff]")

# Every Unicode open/close bracket and quote bracket reads as
# "(" / ")" for qualifier stripping (B4: ChatGPT 《OpenAI》,
# ChatGPT ⟦OpenAI⟧; B6 quote groups “OpenAI” / «OpenAI»).
# All Ps/Pe/Pi/Pf codepoints are in the BMP.
_BRACKET_TRANSLATE = {
    code: "(" if unicodedata.category(chr(code)) in ("Ps", "Pi") else ")"
    for code in range(0x10000)
    if unicodedata.category(chr(code)) in ("Ps", "Pi", "Pe", "Pf")
}

# One-pass protect: leet symbols to placeholders, remaining
# open brackets to the "(" placeholder, close brackets to ")".
_PROTECT_ALL_TRANSLATE = dict(_BRACKET_TRANSLATE)
for _code, _target in list(_PROTECT_ALL_TRANSLATE.items()):
    if _target == "(":
        _PROTECT_ALL_TRANSLATE[_code] = _PLACEHOLDER_OF["("]
_PROTECT_ALL_TRANSLATE.update(_PROTECT_TRANSLATE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")
_DIGIT_RE = re.compile(r"\d")
_FOLDABLE_RE = re.compile(r"[^\x00-\x7f\ue000-\ue0ff]")
_EQUIVALENCE_RE = re.compile(r"rn|cl|[l10]")

# Multi-character leet (B6): Code><, C()dex, C|_|rs0r,
# C|-|atGPT, Gro|<. Each occurrence independently may or may
# not take the multi-character reading.
_BAR = r"[|\u00a6\uff5c\u2758\u2759\u275a]"
_MULTI_LEET_RE = re.compile(
    r"(?P<x>[>\uff1e][<\uff1c])"
    r"|(?P<o1>[(\uff08\ufe59\[\uff3b\ufe5d{\uff5b\ufe5b]"
    r"[)\uff09\ufe5a\]\uff3d\ufe5e}\uff5d\ufe5c])"
    r"|(?P<h>" + _BAR + r"[-\uff0d]" + _BAR + r")"
    r"|(?P<u>" + _BAR + r"[_\uff3f]" + _BAR + r")"
    r"|(?P<k>" + _BAR + r"[<\uff1c])"
    # C3 bar-digit / bar-bracket leet: G|20k, Grok|3ot,
    # Co|)ex, |\u00df for b.
    r"|(?P<r>" + _BAR + r"2)"
    r"|(?P<b1>" + _BAR + r"3)"
    r"|(?P<d>" + _BAR + r"[)\uff09])"
    r"|(?P<b2>" + _BAR + r"\u00df)"
)
_MULTI_LEET_LETTER = {"x": "x", "o1": "o",
                      "h": "h", "u": "u", "k": "k", "r": "r",
                      "b1": "b", "d": "d", "b2": "b"}


def _multi_leet_variants(value: str) -> set:
    if _MULTI_LEET_RE.search(value) is None:
        return {value}
    occurrences = [
        (m.start(), m.end(),
         _MULTI_LEET_LETTER[m.lastgroup])
        for m in _MULTI_LEET_RE.finditer(value)
    ]
    if not occurrences:
        return {value}
    if len(occurrences) > 6:
        subsets = [set(), set(range(len(occurrences)))]
        subsets += [{i} for i in range(len(occurrences))]
    else:
        subsets = [
            {i for i in range(len(occurrences)) if mask >> i & 1}
            for mask in range(1 << len(occurrences))
        ]
    variants = set()
    for subset in subsets:
        out = []
        pos = 0
        for i, (start, end, letter) in enumerate(occurrences):
            out.append(value[pos:start])
            out.append(letter if i in subset else value[start:end])
            pos = end
        out.append(value[pos:])
        variants.add("".join(out))
    return variants


def _protect(value: str, strip_pua: bool = False) -> str:
    """Placeholder-protect leet symbols from the fold pipeline
    and unify bracket/quote-bracket characters to ( / )."""
    if strip_pua:
        # User PUA is a symbol separator, not nothing:
        # deleting it glues product and qualifier together
        # ("ChatGPT\ue000OpenAI@" bypass). Read it as a
        # generic leet symbol so separator/qualifier
        # semantics apply; placeholder collision is avoided
        # because replacement happens before protection.
        value = _PUA_RE.sub("@", value)
    return value.translate(_PROTECT_ALL_TRANSLATE)


def _unprotect(value: str) -> str:
    return value.translate(_UNPROTECT_TRANSLATE)


def _expand_placeholders(value: str) -> set:
    """Per-position mapped/deleted/kept readings (B1). Full
    expansion up to 8 symbols (3**8 candidates); beyond that
    the three uniform readings plus single-position deviations
    -- a label with more symbols than any alias has slots
    cannot match except through near-uniform readings."""
    positions = [i for i, ch in enumerate(value)
                 if ch in _PLACEHOLDER_READINGS]
    if not positions:
        return {value}
    # Extra (fold) readings go last so the uniform indices
    # 0/1/2 keep meaning mapped/deleted/kept (D1).
    readings = [
        (letter, "", symbol) + extra
        for symbol, letter, extra in
        (_PLACEHOLDER_READINGS[value[i]] for i in positions)
    ]
    if len(positions) <= 8:
        choices = [()]
        for options in readings:
            choices = [c + (o,) for c in choices for o in options]
    elif len(value) > 256 and len(positions) > 20:
        # Adversarial-length guard: uniform readings only.
        choices = [tuple(r[uniform] for r in readings)
                   for uniform in range(3)]
    else:
        choices = []
        for uniform in range(3):
            base = tuple(r[uniform] for r in readings)
            choices.append(base)
            for i, options in enumerate(readings):
                for option in options:
                    if option != base[i]:
                        choices.append(
                            base[:i] + (option,) + base[i + 1:])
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


def _strip_qualifiers(value: str) -> str:
    """Drop trailing parenthetical qualifiers ("ChatGPT
    (OpenAI)", "ChatGPT 《OpenAI》", "ChatGPT “OpenAI”") but
    never the whole label: "(ChatGPT)" is the label itself
    (#304 F-F). Nested, extra-closer and unclosed-tail forms
    strip too (residual F-F2, B4); the caller also keeps the
    unstripped reading, so "Grok (Bot)" still compacts to
    grokbot. Extra closers delete as a run, not one rescan
    per closer."""
    if not value.isascii() or any(c in value for c in "[]{}"):
        value = value.translate(_BRACKET_TRANSLATE)
    while True:
        v = value.strip()
        if not v:
            return value
        if v[-1] == ")":
            depth = 0
            idx = None
            for i in range(len(v) - 1, -1, -1):
                if v[i] == ")":
                    depth += 1
                elif v[i] == "(":
                    depth -= 1
                    if depth == 0:
                        idx = i
                        break
            if idx is None:
                stripped = v.rstrip(") ").strip()
                if not stripped or stripped == v:
                    return value
                value = stripped
                continue
            prefix = v[:idx].strip()
            if not prefix:
                return value
            value = prefix
            continue
        last_open = v.rfind("(")
        if last_open > 0 and ")" not in v[last_open:]:
            # Cut at the earliest opener of the trailing
            # unclosed segment in one step (repeated tail
            # stripping is O(n^2) on opener runs).
            segment = v.rfind(")") + 1
            first_open = v.find("(", segment)
            prefix = v[:first_open].strip()
            if prefix:
                value = prefix
                continue
        return value


_QUOTE_QUALIFIER_CONTENT_RE = re.compile(
    r"^[A-Za-z]+(?: [A-Za-z]+)*$")
_TRAILING_QUOTE_QUALIFIER_RE = re.compile(
    r"^(.+?)[\s\-_/.]+([^\s()\[\]{}\"']+)[\"']$")


def _strip_quote_qualifiers(value: str) -> list:
    """Trailing straight-quote qualifier group candidates
    (B6: ChatGPT "OpenAI", ChatGPT 'OpenAI', unclosed tail;
    C5: ChatGPT'OpenAI' with no space before the opening
    single quote). Both quote types yield candidates. A
    no-space single-quote group only strips when its
    content is an alphabetic qualifier word/phrase of
    length >= 2 and not a possessive ("Cursor's Editor" /
    "Cursor's" never strip)."""
    v = value.strip()
    if len(v) < 2:
        return []
    candidates = []
    for quote in "\"'":
        candidate = None
        if v[-1] == quote:
            idx = v.rfind(quote, 0, len(v) - 1)
            if idx > 0 and v[:idx].strip():
                if quote == '"' or v[idx - 1].isspace():
                    candidate = v[:idx].strip()
                else:
                    content = v[idx + 1:-1]
                    if (len(content) >= 2
                            and _QUOTE_QUALIFIER_CONTENT_RE.match(
                                content)
                            and not content.lower().startswith(
                                "s ")):
                        candidate = v[:idx].strip()
        else:
            idx = v.rfind(quote)
            if idx > 0 and v[:idx].strip():
                if quote == '"' or v[idx - 1].isspace():
                    candidate = v[:idx].strip()
                else:
                    # C5 unclosed no-space single-quote tail:
                    # ChatGPT'OpenAI strips, Cursor's
                    # (content "s") and Cursor's Editor
                    # (possessive-shaped) do not.
                    content = v[idx + 1:]
                    if len(content) >= 2 and content.isalpha():
                        candidate = v[:idx].strip()
        if candidate and candidate != v:
            candidates.append(candidate)
    return candidates


