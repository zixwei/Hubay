"""凭据扫描管线 (move-only 自 app/plugins.py)。"""
from __future__ import annotations

import math
import re
import shlex
from decimal import Decimal
from urllib.parse import unquote
from .core import (
    PluginError,
    _MAX_DEPTH,
)
from .labels import (
    _EXACT_LABELS,
    _contains_pem_header,
    _fold,
)
from .strong import (
    _AUTH_SCHEME,
    _HEADER,
    _JWT,
    _PAIR,
    _PREFIX_PATTERNS,
    _SK_IDENT,
    _SK_PROSE,
    _USERINFO,
    _USERINFO_REL,
    _decoded_candidates,
    _strong_value_shape,
)


# ------------------------------------------------------------------
# Exact credential labels (design N1/M1/K3): closed set, appendix A
# 2098 compact forms above. Query context adds its own closed set.
# Rejection only from format, exact label bound literal, strong form.
# ------------------------------------------------------------------
_QUERY_LABELS = frozenset({
    "sig", "xamzsignature", "xgoogsignature", "xamzsecuritytoken",
    "xamzcredential", "xgoogcredential", "code", "cfid", "cftoken",
    "key", "session", "xgoogiamusertoken",
})
_PLACEHOLDER_WORDS = frozenset({
    "redacted", "example", "placeholder", "changeme", "none", "null",
    "oauth", "api_key", "apikey",
})
_BRACKET_WORDS = frozenset({
    "redacted", "placeholder", "example", "token", "api-key", "secret",
})
_AUTH_SCHEMES = frozenset({"bearer", "basic", "digest"})
_SESSION_STEMS = (
    "persistent-cookie-mode", "cookie-based", "persistent",
    "stateless", "stateful", "cookie", "token", "none", "session",
)
_BOOL_WORDS = frozenset({
    "true", "false", "yes", "no", "on", "off", "1", "0",
})


def _refuse(label: str, source: str = "exact-label"):
    raise PluginError(
        400, f"{label} must not contain credential values; "
             "credentials belong in the Hub secret vault",
        source=source)


def _pct_decode(text: str, label: str = "manifest",
                source: str = "exact-label") -> str:
    """Percent-decode to stable, bounded (N11): <=8 rounds and
    cumulative decoded bytes <=8x input +1024; over bound refuses,
    never silently truncates."""
    if "%" not in text:
        return text
    budget = 8 * len(text.encode()) + 1024
    spent = 0
    cur = text
    for _ in range(8):
        if not re.search(r"%[0-9a-fA-F]{2}", cur):
            return cur
        nxt = unquote(cur)
        if nxt == cur:
            return cur
        spent += len(nxt.encode())
        if spent > budget:
            _refuse(label, source)
        cur = nxt
    if re.search(r"%[0-9a-fA-F]{2}", cur) and unquote(cur) != cur:
        _refuse(label, source)
    return cur


def _pct_rounds(text: str) -> int:
    rounds = 0
    cur = text
    while rounds < 9 and re.search(r"%[0-9a-fA-F]{2}", cur):
        nxt = unquote(cur)
        if nxt == cur:
            break
        rounds += 1
        cur = nxt
    return rounds


def _norm_label(name: str) -> str:
    # Design v2.3: label percent-decoding is at most 3 rounds.
    # A label needing more rounds to reach an exact form is
    # judged as that exact form (over-bound refuses, M6);
    # the value layer keeps its own 8-round bound (N11).
    folded = _fold(name)
    cur = folded
    for _ in range(3):
        if not re.search(r"%[0-9a-fA-F]{2}", cur):
            break
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    return re.sub(r"[^a-z0-9]", "", cur.lower())


def _label_over_encoded(name: str) -> bool:
    if _pct_rounds(_fold(name)) <= 3:
        return False
    full = _pct_decode(_fold(name))
    norm = re.sub(r"[^a-z0-9]", "", full.lower())
    return norm in _EXACT_LABELS or norm == "auth"


def _placeholder_inner_strong(inner: str) -> bool:
    """Strong form beats placeholder exemption (P1): the name
    inside a placeholder wrapper is judged by the same
    strong-form layer as a bare value, never by a list of
    vendor names."""
    if not inner:
        return False
    if _SK_PROSE.search(inner) or _SK_IDENT.search(inner) \
            or _JWT.search(inner):
        return True
    if any(p.search(inner) for p in _PREFIX_PATTERNS) \
            or _contains_pem_header(inner):
        return True
    return _strong_value_shape(inner, "strong")


def _is_placeholder(value: str) -> bool:
    v = value.strip().strip("\"'`,;").strip()
    if not v:
        return True
    low = v.lower()
    if low in _PLACEHOLDER_WORDS:
        return True
    if re.fullmatch(r"x{3,}|\*{3,}|\.{3,}", low):
        return True
    # Open/close forms are bound pairs (P2): ${NAME} and
    # {{NAME}} are separate alternatives, a doubled close
    # on a single open is not a placeholder.
    m = (re.fullmatch(r"\$\{([A-Z_][A-Z0-9_]{0,63})\}", v)
         or re.fullmatch(r"\{\{([A-Z_][A-Z0-9_]{0,63})\}\}", v)
         or re.fullmatch(r"\$([A-Z_][A-Z0-9_]{0,63})", v)
         or re.fullmatch(r"(?:env|ref|vault):"
                         r"([A-Z_][A-Z0-9_]{0,63})", v))
    if m:
        return not _placeholder_inner_strong(m.group(1))
    if v.startswith("file:"):
        path = v[5:]
        return bool(path) and _path_format_ok(path) \
            and not _placeholder_inner_strong(path)
    if v.startswith("<") and v.endswith(">") and len(v) > 2:
        inner = v[1:-1]
        if _placeholder_inner_strong(inner):
            return False
        if inner.lower() in _BRACKET_WORDS:
            return True
        if re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", inner):
            return True
        if re.fullmatch(r"(?i)your[-_][a-z0-9]+(?:[-_][a-z0-9]+)*",
                        inner):
            return True
        return False
    if re.fullmatch(r"your-[a-z0-9]+(?:-[a-z0-9]+)*", v):
        return not _placeholder_inner_strong(v[5:])
    if re.fullmatch(r"YOUR[-_][A-Z0-9]+(?:[-_][A-Z0-9]+)*", v):
        return not _placeholder_inner_strong(v[5:])
    return False


def _path_format_ok(path: str) -> bool:
    if not path or "\\" in path or ":" in path:
        return False
    body = path[2:] if path.startswith("./") else path
    if not body:
        return False
    for seg in body.split("/"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", seg):
            return False
        if seg in (".", ".."):
            return False
    return True


def _token_shape(value: str) -> bool:
    if not value or any(c.isspace() for c in value):
        return False
    if len(value) >= 16:
        return True
    return len(value) >= 6 and (
        any(c.isdigit() for c in value)
        or (any(c.islower() for c in value)
            and any(c.isupper() for c in value))
        or any(c in value for c in "._-"))


def _numeric_reject(value, raw=None) -> bool:
    """K1/K1a/K1b: raw source-token digit count (exponent part
    included) or by-value total >=4 rejects; any failure is a
    fail-closed reject, never a 500. Ints go through
    Decimal(value) directly: str(huge_int) past the digit limit
    raises ValueError and must not escape."""
    try:
        if raw is not None and sum(
                c.isdigit() for c in raw) >= 4:
            return True
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            d = Decimal(value)
        elif isinstance(value, float):
            if not math.isfinite(value):
                return True
            # Float-only path (K1b): str(123.0)='123.0' raw
            # digit count 4 rejects, same as the source token;
            # str(12.3)='12.3' count 3 passes (known limit).
            if raw is None and sum(
                    c.isdigit() for c in str(value)) >= 4:
                return True
            d = Decimal(str(value))
        else:
            d = Decimal(str(value))
        if not d.is_finite():
            return True
        _sign, digits, exp = d.as_tuple()
        digs = list(digits)
        while digs and digs[-1] == 0:
            digs.pop()
            exp += 1
        total = 1 if not digs else len(digs) + (exp if exp > 0 else 0)
    except Exception:
        return True
    return total >= 4


def _auth_value_reject(value: str, context: str, bare: bool) -> bool:
    if _is_placeholder(value):
        return False
    parts = value.split(None, 1)
    if len(parts) == 2 and parts[0].lower() in _AUTH_SCHEMES:
        return not _is_placeholder(parts[1].strip())
    low = value.strip().lower()
    if low in _AUTH_SCHEMES:
        return False
    if re.sub(r"[-_.]", "", low) in ("oauth", "apikey", "none"):
        return False
    if context == "query" and bare:
        return not (re.fullmatch(r"[a-z0-9]+([-_][a-z0-9]+)*", low)
                    and not _token_shape(value.strip()))
    if context == "prose":
        return _token_shape(value.strip())
    return True


def _session_value_reject(value: str, context: str) -> bool:
    v = value.strip()
    if _is_placeholder(v):
        return False
    if context in ("strong", "query") and any(
            c.isspace() for c in v):
        return True
    low = v.lower()
    if low in _BOOL_WORDS or low in _SESSION_STEMS:
        return False
    for stem in _SESSION_STEMS:
        if re.fullmatch(re.escape(stem) + r"-v[0-9]+", low):
            return False
    for stem in _SESSION_STEMS:
        if low.startswith(stem) and len(low) > len(stem):
            return True
    return _token_shape(v)


def _bound_reject(norm: str, value, context: str,
                  depth: int = 0) -> bool:
    # Depth gate before recursing (gate3 Q3): an exact
    # label bound to a deeply nested container is a
    # format refusal, never a RecursionError 500.
    if depth > _MAX_DEPTH:
        raise PluginError(400, "manifest nested too deep")
    exact = norm in _EXACT_LABELS or (
        context == "query" and norm in _QUERY_LABELS) or norm == "auth"
    if not exact:
        return False
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(k, str) and _bound_reject(
                    _norm_label(k), v, context, depth + 1):
                return True
            if _bound_reject(norm, v, context, depth + 1):
                return True
        return False
    if isinstance(value, list):
        return any(_bound_reject(norm, item, context,
                                 depth + 1)
                   for item in value)
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return _numeric_reject(
            value, raw=getattr(value, "raw", None))
    if not isinstance(value, str):
        return False
    if norm == "auth" or norm.endswith("auth") \
            or norm.endswith("authorization"):
        return _auth_value_reject(value, context, norm == "auth")
    if norm == "session" or norm.endswith("session"):
        return _session_value_reject(value, context)
    if _is_placeholder(value):
        return False
    if context == "prose":
        return _token_shape(value.strip())
    return bool(value.strip())


def _strong_placeholder(value) -> bool:
    if not isinstance(value, str):
        return False
    v = value.strip().strip("\"'`,;").strip()
    # Wrapper punctuation around a placeholder (parenthesised
    # or bracketed form, sentence punctuation glued to the
    # close) does not change the judgment: placeholder-inner
    # strong form marks strong-form at every entry (gate3 Q1).
    while len(v) >= 2 and ((v[0] == "(" and v[-1] == ")")
                           or (v[0] == "[" and v[-1] == "]")):
        v = v[1:-1].strip().strip("\"'`,;").strip()
    v = v.rstrip(".,;:!?")
    m = (re.fullmatch(r"\$\{(.+)\}", v)
         or re.fullmatch(r"\{\{(.+)\}\}", v)
         or re.fullmatch(r"\$(.+)", v)
         or re.fullmatch(r"(?:env|ref|vault):(.+)", v)
         or re.fullmatch(r"<(.+)>", v)
         or re.fullmatch(r"(?i)your[-_](.+)", v))
    return bool(m and _placeholder_inner_strong(m.group(1)))


def _contains_strong_placeholder(obj) -> bool:
    # Same depth discipline as the main traversal (gate3
    # Q3): a cycle or deep nest terminates at the depth
    # bound as a format refusal, never unbounded.
    stack = [(obj, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > _MAX_DEPTH:
            raise PluginError(400, "manifest nested too deep")
        if isinstance(cur, dict):
            stack.extend((v, depth + 1)
                         for v in cur.values())
        elif isinstance(cur, list):
            stack.extend((v, depth + 1) for v in cur)
        elif _strong_placeholder(cur):
            return True
    return False


def _judge_pair(name: str, value, context: str, label: str) -> None:
    if _contains_strong_placeholder(value):
        _refuse(label, "strong-form")
    if _label_over_encoded(name):
        _refuse(label)
    if _bound_reject(_norm_label(name), value, context):
        _refuse(label)


def _strong_scan(text: str, label: str, mode: str, depth: int) -> None:
    if _is_placeholder(text.strip()):
        return  # whole-string placeholder is a reference (N5)
    folded = _fold(text)
    variants = [folded]
    decoded = _pct_decode(folded, label, "strong-form")
    if decoded != folded:
        variants.append(decoded)
    escaped = folded
    for _ in range(3):
        nxt = re.sub(r"\\u([0-9a-fA-F]{4})",
                     lambda m: chr(int(m.group(1), 16)), escaped)
        nxt = re.sub(r"\\x([0-9a-fA-F]{2})",
                     lambda m: chr(int(m.group(1), 16)), nxt)
        if nxt == escaped:
            break
        escaped = nxt
        variants.append(_fold(escaped))
    for variant in variants:
        sk = _SK_IDENT if mode == "identifier" else _SK_PROSE
        if sk.search(variant) or _JWT.search(variant):
            _refuse(label, "strong-form")
        if any(p.search(variant) for p in _PREFIX_PATTERNS) \
                or _contains_pem_header(variant):
            _refuse(label, "strong-form")
        if _strong_value_shape(variant, mode):
            _refuse(label, "strong-form")
        if "://" in variant:
            for m in _USERINFO.finditer(variant):
                low = m.group(0).lower()
                if not (low.startswith("ssh://")
                        and ":" not in low[6:-1]):
                    _refuse(label, "strong-form")
        if "@" in variant and _USERINFO_REL.search(variant):
            _refuse(label, "strong-form")
        for m in re.finditer(
                r"(?<![\w/@.-])([A-Za-z0-9._-]{1,64}):"
                r"([^\s/@:]{4,})@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
                variant):
            if m.group(1).lower() in ("mailto", "tel", "sms"):
                continue
            if not _is_placeholder(m.group(2)):
                _refuse(label, "strong-form")
        for m in _AUTH_SCHEME.finditer(variant):
            header_ctx, value = m.group(1), m.group(3)
            value = value.rstrip(".,;:!?")
            if _is_placeholder(value):
                continue
            if header_ctx or mode == "strong" or _token_shape(value):
                _refuse(label, "strong-form")
        for m in re.finditer(r"(?i)\bsshpass\s+-p\s*([^\s\"']+)",
                             variant):
            if not _is_placeholder(m.group(1)):
                _refuse(label, "strong-form")
        for m in re.finditer(
                r"(?i)\b(password|passwd|secret|token|"
                r"api[-_ ]?key)\s+is\s+([^\s\"',;]+)", variant):
            # is-phrase belongs to the binding tier: only a
            # token-shaped value refuses here, ordinary prose
            # ("password is required") passes (P13 FB-4).
            if not _is_placeholder(m.group(2)) and \
                    _token_shape(m.group(2).rstrip(".,;:!?")):
                _refuse(label, "strong-form")
        for m in _HEADER.finditer(variant):
            value = m.group(2)
            if value.lower() in ("bearer", "basic"):
                rest = variant[m.end():].strip().split()
                value = rest[0] if rest else ""
            # Cookie pair form: judge the pair value, a
            # placeholder pair value passes (P13 FB-3).
            if "=" in value and _is_placeholder(
                    value.split("=", 1)[1].rstrip(";,)]")):
                continue
            if value and not _is_placeholder(
                    value.rstrip(";,)]")):
                _refuse(label, "strong-form")
    if depth < 3:
        candidates = _decoded_candidates(folded)
        if len(candidates) > 64 or sum(
                len(c.encode()) for c in candidates) > \
                8 * len(folded.encode()) + 1024:
            _refuse(label, "strong-form")
        for cand in candidates:
            if cand != folded:
                _scan_text(cand, label, "strong", depth + 1)


# Placeholder forms are captured whole (closing braces kept) at
# the extraction layer, uniformly for prose/strong/shell scans;
# a placeholder immediately followed by token characters is not
# a placeholder and falls back to the generic capture.
_PLACEHOLDER_TOKEN = (
    r"(?:\$\{[A-Z_][A-Z0-9_]{0,63}\}"
    r"|\{\{[A-Z_][A-Z0-9_]{0,63}\}\})"
    r"(?![A-Za-z0-9_.-])")
_ASSIGN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])[\"']?(_*[A-Za-z][A-Za-z0-9_.-]*)[\"']?"
    r"\s*(?::=|:|=)\s*[\"']?(" + _PLACEHOLDER_TOKEN
    + r"|[^\s\"',;\]}&?#]+)")
_FLAG_RE = re.compile(
    r"(?<![\w-])-{1,2}(_*[A-Za-z][A-Za-z0-9_.-]*)"
    r"(?:\s*(?::=|:|=)\s*[\"']?([^\s\"']+)|[ \t]+[\"']?([^\s\"']+))?")
_NAME_TOKEN = re.compile(r"_*[A-Za-z][A-Za-z0-9_.-]*")


def _clean_value(v: str) -> str:
    # Sentence punctuation glued to a placeholder is not part
    # of the value (P13); a glued tail after / : + = ~ @ is.
    return v.strip().strip("\"'`,;").rstrip(".,;:!?) ]".replace(" ",""))


def _binding_scan(text: str, label: str, mode: str) -> None:
    variants = [_fold(text)]
    decoded = _pct_decode(variants[0], label)
    if decoded != variants[0]:
        variants.append(decoded)
    prose_ctx = "prose" if mode == "prose" else "strong"
    for variant in variants:
        # query / fragment / matrix pairs: strong context
        for m in _PAIR.finditer(variant):
            _judge_pair(unquote(m.group(1)), unquote(m.group(2)),
                        "query", label)
        # header joined forms -H<串> / -H=<串>
        for m in re.finditer(r"(?<![\w-])-H=?([^\s\"']+)", variant):
            _header_string_scan(m.group(1), label)
        # flags
        for m in _FLAG_RE.finditer(variant):
            name = m.group(1)
            value = m.group(2) if m.group(2) is not None else m.group(3)
            if value is None:
                continue
            lname = name.lower()
            if lname in ("user", "proxy-user", "u"):
                if ":" in value and not _is_placeholder(
                        value.split(":", 1)[1]):
                    _refuse(label)
                continue
            if lname == "pass":
                if not _is_placeholder(_clean_value(value)):
                    _refuse(label)
                continue
            if lname in ("header", "h"):
                _header_string_scan(_clean_value(value), label)
                continue
            _judge_pair(name, _clean_value(value), prose_ctx, label)
        # attached -u<user:pass>
        for m in re.finditer(
                r"(?<![\w-])-[uU][\"']?([^\s\"':]{0,64}):([^\s\"']+)",
                variant):
            if not _is_placeholder(m.group(2)):
                _refuse(label)
        # Assignments: advance token by token so an outer
        # pair cannot swallow an inner binding as its value
        # (P5), and capture the complete value token before
        # any placeholder judgment (P4 glued tails).
        for nm in _NAME_TOKEN.finditer(variant):
            if nm.start() > 0 and variant[nm.start() - 1] in "?&#;":
                continue  # query pair, judged above in query context
            vm = re.match(
                r"[\"']?\s*(?::=|:|=)\s*[\"']?"
                r"([^\s\"',;&?#]+)", variant[nm.end():])
            if not vm:
                continue
            name = nm.group(0)
            value = _clean_value(vm.group(1))
            if name.lower() in ("http", "https") \
                    and value.startswith("//"):
                continue
            if _norm_label(name) in (
                    "cookie", "setcookie") and "=" in value \
                    and _is_placeholder(
                        value.split("=", 1)[1].rstrip(";,)]")):
                continue  # header pair, judged by header arm
            _judge_pair(name, value, prose_ctx, label)
        # prose phrase: up to 3 tokens before is/was/:=/:/=
        for m in re.finditer(
                r"(?i)(?:\b(?:is|was)\b|\s*(?::=|:|=))\s*[\"']?"
                r"([^\s\"',;]+)", variant):
            before = _NAME_TOKEN.findall(variant[:m.start()])
            value = _clean_value(m.group(1))
            if _is_placeholder(value):
                continue  # placeholder grammar judged at value
            if "=" in value and before and _norm_label(
                    before[-1]) in ("cookie", "setcookie") \
                    and _is_placeholder(
                        value.split("=", 1)[1].rstrip(";,)]")):
                continue  # header pair, judged by header arm
            for width in (3, 2, 1):
                if len(before) < width:
                    continue
                phrase = "".join(before[-width:])
                norm = _norm_label(phrase)
                if norm in _EXACT_LABELS or norm == "auth":
                    if _bound_reject(norm, value, "prose"):
                        _refuse(label)
                    break
        # path segment exact label bound to next segment
        for token in re.split(r"[\s\"'<>]+", variant):
            if "/" not in token:
                continue
            segs = [s for s in token.split("/") if s]
            for i in range(len(segs) - 1):
                norm = _norm_label(segs[i].split("?")[0]
                                   .split("#")[0].split(";")[0])
                nxt = segs[i + 1].split("?")[0].split("#")[0] \
                    .split(";")[0]
                if (norm in _EXACT_LABELS or norm == "auth") \
                        and _token_shape(nxt) \
                        and not _is_placeholder(nxt):
                    _refuse(label)


def _header_string_scan(text: str, label: str) -> None:
    t = text.strip()
    m = re.match(r"(?i)(authorization|x-api-key|api-key|cookie|"
                 r"set-cookie)\s*:\s*(.+)$", t)
    if m:
        value = m.group(2).strip()
        parts = value.split(None, 1)
        if len(parts) == 2 and parts[0].lower() in _AUTH_SCHEMES:
            value = parts[1].strip()
        cleaned = _clean_value(value)
        if "=" in cleaned and _is_placeholder(
                cleaned.split("=", 1)[1].rstrip(";,)]")):
            return
        if not _is_placeholder(cleaned):
            _refuse(label, "strong-form")
        return
    m = re.match(r"(?i)(bearer|basic|digest)\s+(.+)$", t)
    if m and not _is_placeholder(_clean_value(m.group(2))):
        _refuse(label, "strong-form")


def _scan_text(text: str, label: str, mode: str = "strong",
               depth: int = 0) -> None:
    if not text:
        return
    _strong_scan(text, label, mode, depth)
    if mode in ("identifier", "strongform"):
        return
    _binding_scan(text, label, mode)


def _scan_shell(text: str, label: str) -> None:
    _strong_scan(text, label, "strong", 0)
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError:
        tokens = text.split()
    _scan_args(tokens, label)
    rest = [t for t in tokens
            if not t.startswith("-") and "=" not in t
            and ":=" not in t]
    if rest:
        _binding_scan(" ".join(rest), label, "prose")


def _scan_args(args: list, label: str) -> None:
    for i, arg in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else None
        _scan_text(arg, label, "strong")
        m = re.fullmatch(r"-H=?(.+)", arg)
        if m:
            _header_string_scan(m.group(1), label)
            continue
        # A flag/assignment element whose inline value is empty
        # (trailing =, := or :) pairs with the next element,
        # exactly like the bare flag form. The flag name is
        # percent-decoded before matching (N2 label
        # normalization): --api%2dkey pairs like --api-key.
        # Pairing names go through the one normalization
        # pipeline (fold + percent-decode, P3); surrounding
        # whitespace does not break pairing (P10).
        decoded_arg = _pct_decode(_fold(arg.strip()), label)
        flag = re.fullmatch(
            r"-{1,2}(_*[A-Za-z][A-Za-z0-9_.-]*)(?::=|:|=)?",
            decoded_arg)
        if flag is None:
            bare = re.fullmatch(
                r"(_*[A-Za-z][A-Za-z0-9_.-]*)(?::=|:|=)",
                decoded_arg)
            if bare is not None and nxt is not None and not re.match(
                    r"-{1,2}[A-Za-z]", _fold(nxt.strip())):
                # A following flag element is not a value
                # (P13 FB-5), same skip as flag pairing.
                if _norm_label(bare.group(1)) in (
                        "authorization", "xapikey", "apikey",
                        "cookie", "setcookie") \
                        and decoded_arg.rstrip().endswith(":"):
                    if not _is_placeholder(nxt):
                        _refuse(label, "strong-form")
                else:
                    _judge_pair(bare.group(1), nxt, "strong", label)
        if flag:
            name = flag.group(1)
            lname = name.lower()
            if nxt is None or re.match(
                    r"-{1,2}[A-Za-z]",
                    _pct_decode(_fold(nxt.strip()), label)):
                continue
            if _norm_label(name) in (
                    "authorization", "xapikey", "apikey",
                    "cookie", "setcookie") \
                    and decoded_arg.rstrip().endswith(":") \
                    and not decoded_arg.lstrip().startswith("-"):
                if not _is_placeholder(nxt):
                    _refuse(label, "strong-form")
            elif lname in ("user", "proxy-user", "u"):
                if ":" in nxt and not _is_placeholder(
                        nxt.split(":", 1)[1]):
                    _refuse(label)
            elif lname == "pass":
                if not _is_placeholder(nxt):
                    _refuse(label)
            elif lname in ("header", "h"):
                _header_string_scan(nxt, label)
            else:
                _judge_pair(name, nxt, "strong", label)
            continue
        if arg.lower() in ("bearer", "basic", "digest") and nxt:
            if not _is_placeholder(nxt):
                _refuse(label, "strong-form")
        if _fold(arg.strip()).lower() in (
                "authorization:", "x-api-key:", "api-key:",
                "cookie:", "set-cookie:") and nxt:
            value = nxt
            following = args[i + 2] if i + 2 < len(args) else None
            if value.lower() in _AUTH_SCHEMES and following:
                value = following
            if not _is_placeholder(value):
                _refuse(label, "strong-form")
    joins = []
    for i in range(len(args) - 1):
        if _is_placeholder(args[i]) or _is_placeholder(args[i + 1]):
            continue
        joins.append(args[i] + args[i + 1])
        joins.append(args[i] + " " + args[i + 1])
    if len(args) > 2 and not any(
            _is_placeholder(a) for a in args):
        joins.append("".join(args))
        joins.append(" ".join(args))
    for joined in joins:
        _scan_text(joined, label, "strongform")


def _scan_normalized(obj, label: str, path: str = "",
                     depth: int = 0) -> None:
    if depth > _MAX_DEPTH:
        raise PluginError(400, "manifest nested too deep")
    prose_paths = {
        "description", "author.name", "interface.displayName",
        "interface.shortDescription", "interface.longDescription",
        "interface.developerName", "interface.category",
        "interface.defaultPrompt",
    }
    identifier_paths = {
        "name", "version", "skills", "keywords", "author.email",
        "interface.brandColor", "interface.capabilities",
        "connectors.id", "connectors.auth", "license",
    }
    if isinstance(obj, dict):
        for k, v in obj.items():
            if path == "mcpServers":
                _scan_text(k, "mcpServers name", "identifier")
                _scan_normalized(v, label, "mcpServers.*", depth + 1)
            elif path == "hooks":
                _scan_normalized(v, label, "hooks.*", depth + 1)
            else:
                child = f"{path}.{k}" if path else k
                _scan_normalized(v, label, child, depth + 1)
    elif isinstance(obj, list):
        if path == "mcpServers.*.args":
            _scan_args(obj, label)
            return
        for item in obj:
            _scan_normalized(item, label, path, depth + 1)
    elif isinstance(obj, str):
        if path == "hooks.*.command":
            _scan_shell(obj, label)
        elif path in prose_paths:
            _scan_text(obj, label, "prose")
        elif path == "mcpServers.*.command":
            _scan_text(obj, label, "identifier")
            # Command path segments judge exact-label binding
            # exactly like skills segments (P8).
            segs = [seg for seg in re.split(r"[/\\]", obj) if seg]
            for i in range(len(segs) - 1):
                norm = _norm_label(segs[i])
                if (norm in _EXACT_LABELS or norm == "auth") \
                        and _token_shape(segs[i + 1]) \
                        and not _is_placeholder(segs[i + 1]):
                    _refuse(label)
        elif path in identifier_paths or path.endswith(".env"):
            _scan_text(obj, label, "identifier")
        else:
            _scan_text(obj, label, "strong")


def _raw_scan(manifest: dict) -> None:
    """Raw layer: depth, string keys, exact key bound literal and
    strong-form values, including stripped fields. Server-name
    layer under mcpServers is exempt from label judging (slug +
    strong form in format step)."""
    stack = [(manifest, 1, "")]
    while stack:
        obj, depth, path = stack.pop()
        if depth > _MAX_DEPTH:
            raise PluginError(400, "manifest nested too deep")
        if isinstance(obj, dict):
            for k, v in obj.items():
                if not isinstance(k, str):
                    raise PluginError(
                        400, "manifest keys must be strings")
                if path == "mcpServers":
                    _scan_text(k, "mcpServers name", "identifier")
                    stack.append((v, depth + 1, "mcpServers.*"))
                    continue
                if _contains_strong_placeholder(v):
                    _refuse("manifest", "strong-form")
                if _label_over_encoded(k) or _bound_reject(
                        _norm_label(k), v, "strong"):
                    _refuse("manifest")
                child = f"{path}.{k}" if path else k
                stack.append((v, depth + 1, child))
        elif isinstance(obj, list):
            if path.endswith(".args") and all(
                    isinstance(x, str) for x in obj):
                _scan_args(obj, "manifest")
            for item in obj:
                stack.append((item, depth + 1, path))
        elif isinstance(obj, str):
            _scan_text(obj, "manifest", "strongform")
