"""Runway/Midjourney strong-form + explicit-binding scan guard.

move-only 拆分自 test_runway_midjourney_connector.py 原 548-2481 行,
逐字搬移; 仅新增文件头 import。
"""
import base64
import functools
import html
import math
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

from runway_midjourney_doc import (
    OFFICIAL_MCP_URL,
    _MU_CHARS,
    _decode_escapes,
    _normalize,
    _strict_json,
)


def _guardrail_section(doc):
    start = doc.index("护栏 (credits")
    end = doc.index("未实测项", start)
    return doc[start:end]



# --- Strong-form + explicit-binding guard -----------------------
# Owner ruling A (2026-12-18), propagated to #312 in comment
# 7850272299: blockers are only strong-form escapes, explicit
# binding escapes, legal-baseline false-blocks and performance
# regressions. Descriptive / conceptual ambiguity passes and is
# recorded here as a known limitation, not chased with more
# enumeration: ordinary or junk -id/-oid/-aid stems before
# journey (valid / testid / coinageoid journey), attachment,
# combining / tech / bound-root sibling spellings (symoid,
# vulkanoid, staemia, quendaid), bare target-derived stems
# (idjourney, journe journey, j0urney) and short ambiguous
# abbreviations in prose (zw). The wordlist / stem-inventory /
# segmentation / coinage layers that used to decide those cases
# were deleted, not expanded. Two layers remain:
#   1. strong form: the exact brand token and its unambiguous
#      spellings (compact separator splits at any split point,
#      leet, rn-visual, rot13, edit-distance-1 typosquats,
#      glued suffix forms, homoglyph/fullwidth via _normalize,
#      encoded payloads of any length that decode to the exact
#      token, utf-16/32), the standalone mj token, and known
#      vendor credential shapes;
#   2. explicit binding: a binding key (segmented on _ / - / .
#      and camelCase, compound keys included) bound to a brand
#      value in any container, a credential key bound to a
#      secret-shaped value, a brand identifier bound by
#      assignment, a brand host label, or a URL/path/template
#      component naming the brand. All scans are linear:
#      segment/token passes with bounded windows, no regex
#      backtracking over long runs.
# Descriptive fields (note / description / comment /
# account_ref) are not binding fields: descriptive ambiguity
# in them passes; an exact strong form in them still blocks
# under layer 1. The one legal mention, the env template's
# reference to docs/runway-midjourney-connect.md, is stripped
# before scanning.


# --- Format-whitelist guard (attempt46, design v2+v3+v4) -----
# Semantic subject judgment and lexicon tables are retired:
# admission is registry + exact schema/grammar + strong-form
# (STR) + exact-label binding (LBL) + link checks (LNK).
# Every rejection cites a rule ID from the closed set below
# and never echoes the offending value. Known limitations
# (criterion A): exact-length STR-01 substring semantics,
# 3+ layer escapes, pure-lowercase 8-11 bound values,
# <4-char short tokens, descriptive prose ambiguity.
import hashlib as _hashlib
import random as _random
import stat as _stat
import time as _time
try:
    import tomllib as _tomllib
except ModuleNotFoundError:  # pragma: no cover
    _tomllib = None

_RULE_IDS = frozenset(
    [f"REG-0{i}" for i in (1, 2, 3)]
    + [f"FMT-JSON-0{i}" for i in (1, 2, 3, 4)]
    + [f"FMT-ID-0{i}" for i in range(1, 7)]
    + [f"FMT-CMD-0{i}" for i in (1,)]
    + [f"FMT-ARG-0{i}" for i in (1, 2, 3, 4)]
    + ["FMT-ENV-01"]
    + [f"FMT-URL-0{i}" for i in range(1, 8)]
    + [f"FMT-TOML-0{i}" for i in (1, 2, 3, 4)]
    + ["FMT-SIZE-01", "FMT-DOC-01"]
    + [f"LBL-0{i}" for i in range(1, 6)]
    + [f"STR-0{i}" for i in range(1, 10)]
    + [f"LNK-0{i}" for i in (1, 2, 3, 4)]
)
_LABELS = frozenset(
    "apikey secretkey accesstoken authtoken bearertoken "
    "refreshtoken idtoken sessiontoken password passwd pwd pw "
    "pass passcode pswd cred creds "
    "passphrase secret token credential credentials "
    "authorization cookie setcookie privatekey clientsecret "
    "apisecret sharedsecret signingkey encryptionkey accesskey "
    "secretaccesskey sessionkey masterkey otp totp".split()
)
_QUERY_LABELS = frozenset("sig signature code sid jwt pass key".split())
_CN_LABELS = ("密钥", "令牌", "口令", "密码", "凭据")
# Vendor prefix closed set (old _VENDOR_KEY_RE table,同源钉死;
#增删须改设计). Longest-first consumption, no backtracking.
_PREFIXES = (
    "github_pat_", "sk-ant-", "xoxb-", "xoxa-",
    "xoxp-", "xoxr-", "xoxs-", "ghp_", "gho_", "ghu_",
    "ghs_", "ghr_", "sk-",
)
_REGISTRY = frozenset({
    "runway-mcp.json", "runway-dev-api.env.example",
    "antigravity-mcp_config.json", "cursor-mcp-local.json",
    "gemini-settings.json", "cursor-mcp-remote.json",
    "grok-bot-connector.json", "grok-connector.json",
    "codex-config.toml",
})
_LOCAL_ID = {
    "antigravity-mcp_config.json": "antigravity",
    "cursor-mcp-local.json": "cursor",
    "gemini-settings.json": "gemini",
}
_REMOTE_URL = "https://octopus.example.com/mcp"
_GROK_AUTH = (
    "OAuth 2.1 (Hub discovery + DCR + PKCE; bind one Active "
    "Grok agent on the Hub authorization page)"
)
_ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_HEX32_RE = re.compile(r"[0-9A-Fa-f]{32,}")
_TOKEN_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789_-"
)


def _is_placeholder(value):
    if not isinstance(value, str):
        return False
    if value in ("", "redacted", "placeholder", "<redacted>"):
        return True
    if re.fullmatch(r"\$[A-Z_][A-Z0-9_]{0,63}", value):
        return True
    if re.fullmatch(r"\$\{[A-Z_][A-Z0-9_]{0,63}\}", value):
        return True
    if re.fullmatch(r"\{\{[A-Z_][A-Z0-9_]{0,63}\}\}", value):
        return True
    if (1 < len(value) <= 120 and value.startswith("<")
            and value.endswith(">") and "<" not in value[1:-1]
            and ">" not in value[1:-1]
            and value[1:-1].strip()
            and (value[1].isalnum() or value[1] in "_.")
            and any(c.isalnum() for c in value[1:-1])
            and not any(ord(c) < 0x20 or ord(c) == 0x7f
                        for c in value)):
        return True
    return False


def _placeholder_inner_ids(text):
    """Placeholder is not an exemption: inner text passes
    STR + label binding + brand (B-LBL-R46)."""
    ids = set()
    for m in re.finditer(r"<([^<>]{1,120})>", str(text)):
        inner = m.group(1)
        if inner.strip() in ("redacted", "key"):
            continue
        ids |= _strong_ids(inner)
        ids |= _binding_ids(inner)
        if _brand_component(inner):
            ids.add("LBL-05")
    return ids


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


def _encoded_ids(text, depth):
    """STR-08: base64/hex payloads decoding (<=2) to STR/brand.

    No candidate cap: input is size-bounded upstream
    (<=4096B/file, docs lines), candidates deduped, each
    decode bounded; >64 flooding cannot挤出载荷
    (B-ENC-R46). Decoded bytes scanned via latin1 view so
    non-UTF-8 neighbours do not skip ASCII strong forms.
    """
    ids = set()
    candidates = re.findall(r"[A-Za-z0-9+/=_-]{12,}", text)
    # Whitespace-segmented base64 reassembly.
    for m in re.finditer(
        r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{4,}"
        r"(?:[ \t\r\n]+"
        r"[A-Za-z0-9+/=_-]{4,})+", text,
    ):
        compact = re.sub(r"\s+", "", m.group(0))
        if len(compact) >= 12:
            candidates.append(compact)
    candidates += re.findall(r"(?:[0-9A-Fa-f]{2}[:\- ]?){6,}", text)
    for cand in dict.fromkeys(candidates):
        if len(cand.encode()) > 4096:
            ids.add("STR-08")
            continue
        decoded = None
        compact = re.sub(r"[:\- ]", "", cand)
        try:
            if re.fullmatch(r"[0-9A-Fa-f]+", compact) \
                    and len(compact) % 2 == 0 \
                    and len(compact) >= 12:
                decoded = bytes.fromhex(compact)
            else:
                padded = cand.rstrip("=")
                if len(padded) % 4 == 1:
                    continue
                padded += "=" * (-len(padded) % 4)
                decoded = base64.b64decode(
                    padded, altchars=b"-_", validate=False
                )
        except Exception:
            continue
        if not decoded or len(decoded) > 16384:
            if decoded:
                ids.add("STR-08")
            continue
        view = "".join(
            c for c in decoded.decode("latin1") if ord(c) < 128)
        inner = _strong_ids(view, depth + 1)
        tokens = re.split(r"[^A-Za-z0-9]+", view.lower())
        if inner or "midjourney" in tokens or "mj" in tokens:
            ids.add("STR-08")
    return ids


def _second_layer(text):
    """One \\uXXXX / \\UXXXXXXXX replacement layer (M3/M3')."""
    def repl_u(m):
        code = int(m.group(1), 16)
        if 0xD800 <= code <= 0xDFFF:
            return m.group(0)
        return chr(code)

    def repl_big(m):
        code = int(m.group(1), 16)
        if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return m.group(0)
        return chr(code)

    out = re.sub(r"\\U([0-9A-Fa-f]{8})", repl_big, text)
    out = re.sub(r"\\u([0-9A-Fa-f]{4})", repl_u, out)
    return out


def _percent_view(text):
    if not re.search(r"%[0-9A-Fa-f]{2}", text):
        return None
    view = unquote(text)
    if re.search(r"%[0-9A-Fa-f]{2}", view):
        view = unquote(view)  # depth <=2 total
    return view


_LABEL_SUFFIX_OK = frozenset(
    "value values field fields data text string literal "
    "entry input header content material bytes raw actual "
    "real current plain plaintext cleartext key secret "
    "token password credential".split())
_LABEL_SUFFIX_EXEMPT = frozenset(
    "count type name id length size expires expiry ttl "
    "required policy rule rotation status state format "
    "kind class version env var variable file path url "
    "endpoint provider service account user username "
    "usage limit quota budget cost price description "
    "pattern format docs charset".split())


@functools.lru_cache(maxsize=4096)
def _components(identifier):
    """Identifier componentisation (B-LBL-R48): glue runs
    fold, camel peaks and digit suffixes split."""
    comps = []
    for chunk in _GLUE_RE.split(str(identifier)):
        if not chunk:
            continue
        for part in re.findall(
                r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z\u0001]+"
                r"|[0-9]+",
                chunk):
            comps.append(part.lower())
    return comps


_LABEL_SEQ_CACHE = {}


def _label_seqs(labels):
    key = frozenset(labels)
    if key not in _LABEL_SEQ_CACHE:
        _LABEL_SEQ_CACHE[key] = [
            _LABEL_COMPONENTS.get(label, (label,))
            for label in labels]
    return _LABEL_SEQ_CACHE[key]


def _comp_stems(comp):
    """Plural stem candidates, single point
    (B-LBL-R52): passwords/tokens/keys/cookies fold
    to their singular label component; no plural
    form is enumerated into the label set."""
    stems = {comp}
    if len(comp) > 2 and comp.endswith("s"):
        stems.add(comp[:-1])
    if len(comp) > 4 and comp.endswith("es"):
        stems.add(comp[:-2])
    if len(comp) > 4 and comp.endswith("ies"):
        stems.add(comp[:-3] + "y")
        stems.add(comp[:-3] + "ie")
    return stems


def _label_match(comps, labels):
    """Label component sequence as a contiguous
    subsequence (plural stems same judgement,
    B-LBL-R52); components after it must be numeric
    instance suffixes or value-carrier suffixes, and a
    descriptive suffix (count/type/...) exempts."""
    cache_key = (tuple(comps), frozenset(labels))
    if cache_key in _LABEL_MATCH_CACHE:
        return _LABEL_MATCH_CACHE[cache_key]
    result = _label_match_uncached(comps, labels)
    _LABEL_MATCH_CACHE[cache_key] = result
    return result


_LABEL_MATCH_CACHE = {}


def _comp_matches(seq_comp, stems):
    if seq_comp in stems:
        return True
    # Wildcard residual homoglyph (B-ESC-R53): a
    # component with \u0001 markers matches a label
    # component of equal length at every known letter.
    for stem in stems:
        if "\u0001" in stem and len(stem) == len(seq_comp) \
                and stem.count("\u0001") * 2 <= len(stem) \
                and all(a == "\u0001" or a == b
                        for a, b in zip(stem, seq_comp)):
            return True
    return False


def _label_match_uncached(comps, labels):
    if "".join(comps) in labels:
        return True
    # Component expansion (B-LBL-R53): a glued compound
    # component whose stem is a compound label expands
    # to that label's component sequence, so glued /
    # separated / camel / plural forms share one
    # judgement (clientsecrets == client_secrets).
    expanded = []
    for comp in comps:
        hit = None
        for stem in _comp_stems(comp):
            if stem in _LABEL_COMPONENTS \
                    and stem in labels:
                hit = _LABEL_COMPONENTS[stem]
                break
            if "\u0001" in stem:
                for lab, seq in _LABEL_COMPONENTS.items():
                    if lab in labels and len(lab) == len(stem) \
                            and stem.count("\u0001") * 2 \
                            <= len(stem) and all(
                                a == "\u0001" or a == b
                                for a, b in zip(stem, lab)):
                        hit = seq
                        break
            if hit:
                break
        expanded.extend(hit if hit else (comp,))
    comps = expanded
    if "".join(comps) in labels:
        return True
    stemmed = [_comp_stems(c) for c in comps]
    # Longest label sequence wins: a compound label
    # with metadata suffix (secretaccesskeysCount)
    # must not fall through to its first component.
    for seq in sorted(_label_seqs(labels),
                      key=len, reverse=True):
        n = len(seq)
        for i in range(len(comps) - n + 1):
            if not all(_comp_matches(seq[k], stemmed[i + k])
                       for k in range(n)):
                continue
            suffix = comps[i + n:]
            if suffix and all(
                    c in _LABEL_SUFFIX_EXEMPT
                    for c in suffix):
                if n > 1:
                    return False
                continue
            return True
    return False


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


def _binding_ids(text):
    """Exact-label binding over the single grammar.

    Identifier candidates parse at every word start with
    symmetric wrap layers; each chunk-boundary prefix is
    component-matched, so glue runs, camel suffixes and
    numeric instance suffixes share one judgement with
    CLI, query and fragment entry points."""
    ids = set()
    _roots = ("api", "secret", "access", "auth", "bearer",
              "refresh", "session", "password", "passwd",
              "passphrase", "token", "credential",
              "authorization", "cookie", "private",
              "client", "shared", "signing", "encryption",
              "master", "otp", "totp", "idtoken", "sig",
              "jwt", "code", "sid", "pass", "pwd", "pw",
              "passcode", "pswd", "cred", "key")
    if not any(root in text.lower() for root in _roots) \
            and "\u0001" not in text \
            and not any(c in text for label in _CN_LABELS
                        for c in label):
        return ids
    for start in range(len(text)):
        if not (text[start].isalnum()
                or text[start] in "_\u0001"):
            continue
        if start and (text[start - 1].isalnum()
                      or text[start - 1] in "_\u0001"):
            continue
        m = _IDENT_RE.match(text, start)
        if not m:
            continue
        ident = m.group(0)
        # Chunk-boundary prefixes of the maximal ident.
        ends = [len(ident)]
        for gm in _GLUE_RE.finditer(ident):
            ends.append(gm.start())
        for end in ends:
            candidate = ident[:end]
            if not _label_match(
                    _components(candidate), _LABELS):
                continue
            bound = _bound_value(text[start + end:])
            if not bound:
                continue
            raw, strict = bound
            token = _clean_value(raw)
            if _is_placeholder(token) or _pwd_path_legal(
                    candidate, token):
                continue
            if token.lower() in ("bearer", "basic"):
                continue
            if _value_shape(token, strict=strict):
                ids.add("LBL-04")
                break
    for label in _CN_LABELS:
        pattern = r"\s*".join(re.escape(c) for c in label)
        for m in re.finditer(pattern, text):
            rest = text[m.end():]
            bound = _bound_value(rest)
            strict = False
            if bound:
                raw, strict = bound
            else:
                sep = re.match(
                    r"[\]\)\}>\"'`]*\s+", rest)
                if not sep:
                    continue
                vm = _VALUE_RE.match(rest[sep.end():])
                if not vm:
                    continue
                raw, strict = vm.group(0), True
            token = _clean_value(raw)
            if not _is_placeholder(token) and _value_shape(
                    token, strict=strict):
                ids.add("LBL-03")
                ids.add("LBL-04")
    # CLI entry: same components, same separator grammar
    # (space tier opted in), same clean value.
    for m in re.finditer(
            r"--?([A-Za-z0-9_](?:[A-Za-z0-9_\-./]*[A-Za-z0-9])?)", text):
        if not _label_match(_components(m.group(1)), _LABELS):
            continue
        bound = _bound_value(text[m.end():], allow_space=True)
        if not bound:
            continue
        token = _clean_value(bound[0])
        if not _is_placeholder(token) \
                and not _pwd_path_legal(m.group(1), token) \
                and _value_shape(token):
            ids.add("LBL-04")
    # Query + fragment entry: ? & ; | # delimiters, same
    # separator grammar, query value terminators.
    for m in re.finditer(
            r"[?&#;|]([A-Za-z0-9_](?:[A-Za-z0-9_\-./]*[A-Za-z0-9])?)", text):
        if not _label_match(_components(m.group(1)),
                            _QUERY_LABELS | _LABELS):
            continue
        bound = _bound_value(text[m.end():],
                             terminators="&;|#\"\'`,")
        if not bound:
            continue
        token = _clean_value(bound[0])
        if not _is_placeholder(token) \
                and not _pwd_path_legal(m.group(1), token) \
                and _value_shape(token):
            ids.add("LBL-02")
            ids.add("LBL-04")
    return ids


def _views(text):
    """Normalisation views for STR+LBL: NFKC (fullwidth
    separators), percent, HTML entity, zero-width/format
    strip, second-layer \\u/\\U, full _normalize
    (escape decode + confusable fold, B-ESC-R52) -- two
    rounds of combos. Each transform is gated on the
    characters it can change, so plain ASCII prose
    stays a single view (B-PERF-R52)."""
    seen = {text}
    frontier = [text]
    for _ in range(2):
        nxt = []
        for view in frontier:
            cands = []
            non_ascii = not view.isascii()
            if non_ascii:
                cands.append(
                    unicodedata.normalize("NFKC", view))
                cands.append("".join(
                    c for c in view
                    if unicodedata.category(c) != "Cf"))
                cands.append(_normalize(view))
                cands.append("".join(
                    "\u0001" if ord(c) > 127 and c.isalpha() and not (0x2E80 <= ord(c) <= 0x9FFF or 0xF900 <= ord(c) <= 0xFAFF)
                    else c for c in view))
                if any(c in view for c in _MU_CHARS):
                    cands.append(_normalize(
                        view.translate(
                            {ord(c): "m" for c in _MU_CHARS})))
            if "&" in view:
                cands.append(html.unescape(view))
            if "\\" in view:
                cands.append(_second_layer(view))
                cands.append(_decode_escapes(view))
                if not non_ascii:
                    cands.append(_normalize(view))
            if "%" in view:
                pct = _percent_view(view)
                if pct is not None:
                    cands.append(pct)
            for cand in cands:
                if cand not in seen:
                    seen.add(cand)
                    nxt.append(cand)
        frontier = nxt
        if not frontier:
            break
    return seen


def _prose_ids(line):
    """Prose: STR + label binding on every view (B-LBL/B-ENC)."""
    ids = set()
    for view in _views(line):
        ids |= _strong_ids(view)
        ids |= _binding_ids(view)
    ids |= _placeholder_inner_ids(line)
    return ids


def _brand_component(text):
    tokens = re.split(r"[^A-Za-z0-9]+", str(text).lower())
    return "midjourney" in tokens or "mj" in tokens


def _url_ids(url, allowed_hosts):
    ids = set()
    if len(url) > 300 or any(
        c in url for c in "%\\ \t\n\r;"
    ):
        ids.add("FMT-URL-07")
    if "@" in url:
        ids.add("FMT-URL-02")
    if "?" in url:
        ids.add("FMT-URL-03")
    if "#" in url:
        ids.add("FMT-URL-04")
    try:
        parsed = urlparse(url)
        _host_probe = parsed.hostname
        _port_probe = parsed.port
    except ValueError:
        # B-CRASH-R48: malformed bracket host cites an ID.
        return ids | {"FMT-URL-05", "FMT-URL-06"}
    if url == "http://127.0.0.1:8000":
        return ids - {"FMT-URL-07"}
    if parsed.scheme != "https":
        ids.add("FMT-URL-01")
    port = _port_probe
    if port not in (None, 443):
        ids.add("FMT-URL-06")
    host = _host_probe or ""
    if host not in allowed_hosts:
        ids.add("FMT-URL-05")
    if len(host) > 253 or any(
        not re.fullmatch(
            r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", label
        )
        for label in host.split(".")
    ):
        ids.add("FMT-URL-05")
    # Path segment grammar 1..64 (N1.5): empty segments
    # (double slash / trailing slash) reject FMT-URL-07
    # (B-FMT-R47); bare root carries no segment.
    if parsed.path in ("", "/"):
        segments = []
    else:
        segments = parsed.path.split("/")[1:]
    if len(segments) > 8 or len(parsed.path) > 200 or any(
        not re.fullmatch(r"[a-z0-9-]{1,64}", s)
        for s in segments
    ):
        ids.add("FMT-URL-07")
    if _brand_component(host) or any(
        _brand_component(s) for s in segments
    ):
        ids.add("LBL-05")
    return ids


def _args_ids(args):
    ids = set()
    if not isinstance(args, list) or len(args) > 8:
        return {"FMT-ARG-01"}
    for item in args:
        if not isinstance(item, str) or not 1 <= len(item) <= 300:
            ids.add("FMT-ARG-01")
            continue
        if any(ord(c) < 0x20 or ord(c) == 0x7f for c in item):
            ids.add("FMT-ARG-02")
        if "\\" in item or "://" in item or "%" in item \
                or item.startswith("~") or item.startswith("-"):
            ids.add("FMT-ARG-03")
        segments = item.split("/")
        if len(segments) > 8:
            ids.add("FMT-ARG-02")
        for seg in segments:
            if seg in (".", ".."):
                ids.add("FMT-ARG-04")
            elif seg.startswith("<") and seg.endswith(">"):
                inner = seg[1:-1]
                if len(seg) > 80 or "<" in inner \
                        or ">" in inner or not inner.strip() \
                        or any(ord(c) < 0x20 or ord(c) == 0x7f
                               for c in seg):
                    ids.add("FMT-ARG-02")
                ids |= _placeholder_inner_ids(seg)
            elif not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", seg):
                ids.add("FMT-ARG-02")
            if _brand_component(seg):
                ids.add("LBL-05")
    return ids


def _env_value_ids(value):
    if _is_placeholder(value):
        return _strong_ids(str(value)) \
            | _placeholder_inner_ids(str(value))
    return {"FMT-ENV-01"} | _strong_ids(str(value))


def _parsed_string_ids(key, value):
    """Parsed key/value: STR + second layer + percent + LBL."""
    ids = set()
    for text in (str(key), str(value)):
        ids |= _strong_ids(text)
        view = _second_layer(text)
        if view != text:
            ids |= _strong_ids(view)
            if _label_of(view) and not _is_placeholder(str(value)):
                ids.add("LBL-04")
        pct = _percent_view(text)
        if pct is not None:
            ids |= _strong_ids(pct)
    if isinstance(value, str):
        ids |= _prose_ids(value)
    if _label_of(key) and isinstance(value, str) \
            and not _is_placeholder(
                _clean_value(value)) \
            and value != "" and not _pwd_path_legal(
                str(key), _clean_value(value)):
        ids.add("LBL-04")
    if _brand_component(key):
        ids.add("LBL-05")
    return ids


def _json_shape_ids(data):
    ids = set()
    keys = 0

    def walk(node, depth):
        nonlocal keys
        if depth > 6:
            ids.add("FMT-JSON-03")
            return
        if isinstance(node, dict):
            keys += len(node)
            for k, v in node.items():
                if len(str(k)) > 512:
                    ids.add("FMT-JSON-04")
                ids.update(_parsed_string_ids(k, v)
                           if isinstance(v, str)
                           else _strong_ids(str(k)))
                if _brand_component(k):
                    ids.add("LBL-05")
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node:
                walk(v, depth + 1)
        elif isinstance(node, str):
            if len(node) > 512:
                ids.add("FMT-JSON-04")
        elif isinstance(node, bool) or node is None:
            ids.add("REG-02")
        elif isinstance(node, (int, float)):
            ids.add("REG-02")

    walk(data, 1)
    if keys > 64:
        ids.add("FMT-JSON-03")
    return ids


def _as_dict(value, ids, rule="REG-02"):
    """Container type guard (B-CRASH-R46): non-object
    containers cite a closed ID, never crash."""
    if isinstance(value, dict):
        return value
    ids.add(rule)
    return {}


def _schema_ids(name, data):
    ids = set()
    if not isinstance(data, dict):
        return {"FMT-JSON-02"}
    if name == "runway-mcp.json":
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"runway"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("runway"), ids)
        if set(srv) != {"type", "url"}:
            ids.add("REG-02")
        if srv.get("type") != "http":
            ids.add("FMT-ID-05")
        if srv.get("url") != OFFICIAL_MCP_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(srv.get("url", "")),
                        {"mcp.runwayml.com"})
    elif name in _LOCAL_ID:
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"octopus"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("octopus"), ids)
        if set(srv) != {"command", "args", "env"}:
            ids.add("REG-02")
        if srv.get("command") != "python3":
            ids.add("FMT-CMD-01")
        args = srv.get("args")
        ids |= _args_ids(args if isinstance(args, list) else [])
        if not (isinstance(args, list) and len(args) == 1
                and isinstance(args[0], str)
                and args[0].endswith(
                    ">/fleet-kit/mcp_server.py")
                and args[0].startswith("<")):
            ids.add("REG-02")
        env = _as_dict(srv.get("env"), ids)
        if set(env) != {"FLEET_HUB_URL", "FLEET_AGENT_ID",
                        "FLEET_AGENT_API_KEY"}:
            ids.add("REG-02")
        for k in env:
            if not _ENV_NAME_RE.fullmatch(str(k)):
                ids.add("FMT-ID-02")
        if env.get("FLEET_AGENT_ID") != _LOCAL_ID[name]:
            ids.add("REG-02")
        agent_id = str(env.get("FLEET_AGENT_ID", ""))
        if len(agent_id) > 32 or not _SLUG_RE.fullmatch(agent_id):
            ids.add("FMT-ID-01")
        hub = env.get("FLEET_HUB_URL")
        if hub != "http://127.0.0.1:8000" \
                and not _is_placeholder(str(hub)):
            ids.add("FMT-ENV-01")
        ids |= _env_value_ids(str(env.get("FLEET_AGENT_API_KEY", "")))
    elif name == "cursor-mcp-remote.json":
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"octopus"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("octopus"), ids)
        if set(srv) != {"url"}:
            ids.add("REG-02")
        if srv.get("url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(srv.get("url", "")),
                        {"octopus.example.com"})
    elif name == "grok-bot-connector.json":
        if set(data) != {"_comment", "name", "type",
                         "server_url", "http_headers",
                         "oauth_client_id",
                         "oauth_client_secret"}:
            ids.add("REG-02")
        if data.get("name") != "Octopus":
            ids.add("FMT-ID-04")
        if data.get("type") != "Remote HTTPS":
            ids.add("FMT-ID-05")
        if data.get("server_url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(data.get("server_url", "")),
                        {"octopus.example.com"})
        if data.get("http_headers") != {}:
            ids.add("FMT-ID-03")
        if data.get("oauth_client_id") != "" \
                or data.get("oauth_client_secret") != "":
            ids.add("REG-02")
    elif name == "grok-connector.json":
        if set(data) != {"_comment", "name", "type",
                         "server_url", "auth"}:
            ids.add("REG-02")
        if data.get("name") != "Octopus":
            ids.add("FMT-ID-04")
        if data.get("type") != "Custom MCP connector":
            ids.add("FMT-ID-05")
        if data.get("server_url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(data.get("server_url", "")),
                        {"octopus.example.com"})
        if data.get("auth") != _GROK_AUTH:
            ids.add("FMT-ID-05")
    comment = data.get("_comment")
    if comment is not None:
        if not isinstance(comment, str) or len(comment) > 500 \
                or any(ord(c) < 0x20 for c in str(comment)):
            ids.add("FMT-ID-06")
        else:
            ids |= _prose_ids(comment)
    return ids


def _word_case_ok(word):
    """Word case pattern: lower/upper/title/camel with
    segments of length >=2 (JavaScript, PostgreSQL,
    McDonald, iPhone); alternating-case gibberish
    (aBcDeFgHiJ) is not a prose word."""
    if word.islower() or word.isupper() or word.istitle():
        return True
    parts = re.findall(
        r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+", word)
    if "".join(parts) != word:
        return False
    return all(len(part) >= 2 for part in parts[1:]) and (
        len(parts[0]) >= 2 or len(parts) > 1)


def _prose_token_ok(token):
    """Comment prose token whitelist (B-FB-R52): word
    (any case pattern above, any length), hyphen/slash/
    dot compounds of words, env identifier, number,
    date, version, numeric expressions (2x2, 16:9,
    50%, a+b), short alphanumeric forms (v2beta,
    base64, sha256), no-userinfo URL; wrap strips
    symmetrically. Credential-shape alphanumeric
    (hunter2x, password1) is not a prose token."""
    t = token.strip(_WRAP_OPEN + _WRAP_CLOSE).rstrip(".,;:!?")
    t = t.strip(_WRAP_OPEN + _WRAP_CLOSE)
    if not t:
        return True
    if re.fullmatch(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", t):
        for w in re.split(r"[-']", t):
            if not _word_case_ok(w):
                return False
            low = w.lower()
            if len(low) >= 12:
                # Long prose words (documentation,
                # configuration) vs alphabet-run /
                # vowel-starved gibberish tokens.
                run = best = 1
                for a, b in zip(low, low[1:]):
                    run = run + 1 if ord(b) - ord(a) == 1 \
                        else 1
                    best = max(best, run)
                vowels = sum(
                    c in "aeiouy" for c in low)
                if best >= 8 or vowels / len(low) < 0.2:
                    return False
        return True
    if re.fullmatch(
            r"[A-Za-z]+(?:/[A-Za-z]+)+", t):
        return all(_word_case_ok(w) for w in t.split("/"))
    if re.fullmatch(
            r"[A-Za-z]+(?:\.[A-Za-z]+)+", t):
        return all(_word_case_ok(w) for w in t.split("."))
    if _ENV_NAME_RE.fullmatch(t):
        return True
    if re.fullmatch(r"\d+", t):
        return True
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
        return True
    if re.fullmatch(r"v\d+(?:\.\d+)*[a-z]*"
                    r"|\d+(?:\.\d+)+", t):
        return True
    if re.fullmatch(
            r"\d+[x\u00d7]\d+|\d+:\d+(?::\d+)?"
            r"|\d+(?:\.\d+)?%|[A-Za-z]\+[A-Za-z]"
            r"|\d+-\d+|\d+/\d+", t):
        return True
    if re.fullmatch(r"[A-Za-z]{1,4}\d+[A-Za-z]{0,2}", t) \
            or re.fullmatch(r"\d+[A-Za-z]{1,3}", t):
        return True
    # Segment compound (B-FB-R53): 2-3 segments joined
    # by - . / , at least one digit segment and one
    # letter segment; letter segments are upper (1-8)
    # or Titlecase (>=3), digit segments 1-4 digits
    # with optional 1-2 letter tail, or digit-led
    # lowercase word segment. Lowercase-led compounds
    # (utf-8, hunter-2) stay credential-shape.
    if len(t) <= 16 and re.fullmatch(
            r"[A-Za-z0-9]+(?:[-./][A-Za-z0-9]+){1,2}", t):
        segs = re.split(r"[-./]", t)
        def _seg_ok(seg):
            if re.fullmatch(r"\d{1,4}[A-Za-z]{0,2}", seg):
                return True
            if re.fullmatch(r"[A-Z]{1,8}", seg):
                return True
            if re.fullmatch(r"[A-Z][a-z]{2,7}", seg):
                return True
            if re.fullmatch(r"\d{1,4}[a-z]{2,}", seg):
                return True
            return False
        if all(_seg_ok(seg) for seg in segs) \
                and any(c.isdigit() for c in t) \
                and any(c.isalpha() for c in t) \
                and not re.fullmatch(r"[a-z]+", segs[0]):
            return True
    if re.fullmatch(
            r"https?://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~/-]*)?",
            t) and "@" not in t:
        return True
    return False


def _comment_ids(line, pinned_bearer=False):
    ids = _prose_ids(line)
    body = line.lstrip("# ").strip()
    if pinned_bearer and body == (
        'bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"'
    ):
        return ids - {"LBL-04", "FMT-TOML-04"}
    # Comment grammar single pipeline (B-FB-R51): prose
    # token whitelist under an upper/titlecase heading
    # stays legal; env names trigger only in assignment
    # form; placeholder judged on the raw token; an
    # assignment separator (=/->/=>/:=) is itself
    # assignment form and a non-word-case first token
    # judges by value shape. True assignments reject.
    if body.startswith(("http://", "https://")) \
            and _prose_token_ok(body):
        return ids
    for view in _views(body):
        m = re.match(
            r"^[" + re.escape(_WRAP_OPEN) + r"]*"
            r"([A-Za-z0-9_](?:[A-Za-z0-9_\-.]*[A-Za-z0-9_])?)", view)
        if not m:
            continue
        span = _bound_span(view[m.end():])
        if not span:
            continue
        name = m.group(1)
        sep_text = view[m.end():m.end() + span[2]]
        rest = view[m.end() + span[2]:].strip()
        tokens = rest.split()
        if not tokens:
            continue
        raw_first = tokens[0].rstrip(".,;:!?")
        first = _clean_value(tokens[0])
        if _is_placeholder(raw_first) or _is_placeholder(first):
            continue
        if _pwd_path_legal(name, first):
            continue
        header = bool(re.fullmatch(
            r"[A-Za-z]+(?:-[A-Za-z0-9]+)+", name)) and bool(
            re.fullmatch(
                r"\d{4}-\d{2}-\d{2}|v?\d+(\.\d+)+",
                first)) and len(tokens) > 1
        if header:
            continue
        assignment = bool(re.search(
            r"=|->|=>|:=", sep_text)) or any(
            c in sep_text for c in "\u2261\u2254")
        single = len(tokens) == 1
        first_strong = bool(first) and (
            any(c.isdigit() for c in first)
            or any(c in "._~+/=-" for c in first.strip(
                "._~+/=-"))
            or (first.isalpha() and len(first) >= 12))
        # Alternating-case gibberish is value shape;
        # camel/title/lower/upper prose words are not
        # (B-FB-R52: no heading-case, first-token
        # length or titlecase gates).
        mixed = bool(re.fullmatch(r"[A-Za-z]+", first)) \
            and len(first) >= 8 \
            and not _word_case_ok(first)
        heading = name.isupper() or bool(
            re.fullmatch(r"[A-Z][a-z]+", name))
        prose = (
            not assignment
            and not _label_of(name)
            and all(_prose_token_ok(t) for t in tokens)
            and not mixed
            and not (single and first_strong
                     and not _prose_token_ok(first)))
        if prose:
            continue
        if mixed:
            ids.add("FMT-TOML-04")
            continue
        if assignment and not heading \
                and first.isalpha() and len(first) >= 8:
            ids.add("FMT-TOML-04")
            continue
        if _label_of(name):
            if _value_shape(first):
                ids.add("FMT-TOML-04")
            continue
        if assignment:
            if first_strong or mixed or (
                    _value_shape(first) and not (
                        first.isalpha() and first.istitle())) or (
                    len(tokens) >= 2 and all(
                        t.isalpha() and t.islower()
                        for t in tokens)):
                ids.add("FMT-TOML-04")
            continue
        if first_strong or (single and _value_shape(first)) \
                or (len(tokens) >= 2 and all(
                    t.isalpha() and t.islower()
                    for t in tokens)):
            ids.add("FMT-TOML-04")
    return ids


def _scan_template(name, raw):
    """Return sorted rule IDs rejecting this template file."""
    ids = set()
    if "/" in name or "\\" in name or name in (".", "..") \
            or name not in _REGISTRY:
        ids.add("REG-01")
        if _brand_component(name):
            ids.add("LBL-05")
        # Still strong-scan content for matrix accounting.
        try:
            ids |= _strong_ids(raw.decode("utf-8", "replace"))
        except Exception:
            pass
        return sorted(ids & _RULE_IDS)
    if _brand_component(name):
        ids.add("LBL-05")
    if len(raw) > 4096:
        ids.add("FMT-SIZE-01")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["FMT-JSON-01"]
    lines = text.splitlines()
    if len(lines) > 100 or any(
        len(line.encode()) > 512 for line in lines
    ):
        ids.add("FMT-SIZE-01")
    ids |= _strong_ids(text)  # raw double-scan (M3)
    if name.endswith(".json"):
        try:
            data = _strict_json(text)
        except Exception:
            ids.add("FMT-JSON-01")
            return sorted(ids & _RULE_IDS)
        if not isinstance(data, dict):
            ids.add("FMT-JSON-02")
        ids |= _json_shape_ids(data)
        ids |= _schema_ids(name, data)
    elif name == "codex-config.toml":
        if '"""' in text or "'''" in text:
            ids.add("FMT-TOML-03")
        bearer = 0
        for line in lines:
            if line.strip().startswith("#"):
                pinned = line.strip().lstrip("# ").strip() == 'bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"'
                bearer += pinned
                ids |= _comment_ids(line.strip(), pinned)
        if bearer > 1:
            ids.add("FMT-TOML-04")
        if _tomllib is None:
            ids.add("FMT-TOML-01")
        else:
            try:
                data = _tomllib.loads(text)
            except Exception:
                ids.add("FMT-TOML-01")
                data = {}
            if set(data) != {"mcp_servers"}:
                ids.add("FMT-TOML-02")
            servers = _as_dict(data.get("mcp_servers"), ids,
                               "FMT-TOML-02")
            if set(servers) != {"octopus"}:
                ids.add("FMT-TOML-02")
            srv = _as_dict(servers.get("octopus"), ids,
                           "FMT-TOML-02")
            if set(srv) != {"url", "auth"}:
                ids.add("FMT-TOML-02")
            if srv.get("url") != _REMOTE_URL:
                ids.add("REG-02")
            ids |= _url_ids(str(srv.get("url", "")),
                            {"octopus.example.com"})
            if srv.get("auth") != "oauth":
                ids.add("FMT-ID-05")
            for k, v in srv.items():
                if not isinstance(v, str):
                    ids.add("FMT-TOML-04")
                ids |= _parsed_string_ids(k, v)
            # Quoted-key second layer: parsed keys may still
            # carry literal \u/\U sequences.
            for table in (servers, srv):
                for k, v in table.items():
                    view = _second_layer(str(k))
                    if view != str(k) and _label_of(view) \
                            and isinstance(v, str) \
                            and v != "" and not _is_placeholder(
                                _clean_value(v)) \
                            and not _pwd_path_legal(
                                view, _clean_value(v)):
                        ids.add("LBL-04")
    elif name.endswith(".env.example"):
        assignments = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                ids |= _comment_ids(stripped)
            else:
                assignments.append(stripped)
        if assignments != ["RUNWAYML_API_SECRET="]:
            ids.add("REG-02")
            for line in assignments:
                m = re.match(r"^([^=:\s]+)\s*[:=]\s*(.*)$", line)
                if m:
                    if not _ENV_NAME_RE.fullmatch(m.group(1)):
                        ids.add("FMT-ID-02")
                    if _label_of(m.group(1)) and not _is_placeholder(
                        m.group(2).strip().strip("\"'")
                    ):
                        ids.add("LBL-04")
                    ids |= _env_value_ids(m.group(2).strip())
    return sorted(ids & _RULE_IDS)


def _assert_template_ok(name, raw):
    ids = _scan_template(name, raw)
    assert not ids, f"{name}: rejected {ids} (value not echoed)"


def _scan_registry_dir(root):
    """Registry + LNK checks over a template directory."""
    ids = set()
    root = Path(root)
    try:
        root_stat = root.lstat()
    except OSError:
        return ["REG-01"]
    if _stat.S_ISLNK(root_stat.st_mode):
        return ["LNK-01"]
    if not _stat.S_ISDIR(root_stat.st_mode):
        return ["REG-01"]
    names = set()
    total = 0
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return ["REG-01"]
    for entry in entries:
        names.add(entry.name)
        try:
            st = entry.lstat()
        except OSError:
            ids.add("LNK-02")
            continue
        if _stat.S_ISLNK(st.st_mode) \
                or not _stat.S_ISREG(st.st_mode):
            ids.add("LNK-01")
            continue
        if st.st_nlink != 1:
            ids.add("LNK-03")
        fd = None
        try:
            flags = os.O_RDONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(entry, flags)
            fst = os.fstat(fd)
            if not _stat.S_ISREG(fst.st_mode) \
                    or (fst.st_dev, fst.st_ino) != (
                        st.st_dev, st.st_ino):
                ids.add("LNK-02")
            raw = os.read(fd, 65536)
        except OSError:
            ids.add("LNK-02")
            continue
        finally:
            if fd is not None:
                os.close(fd)
        total += len(raw)
        ids.update(_scan_template(entry.name, raw))
    if names != set(_REGISTRY):
        ids.add("REG-01")
    if total > 32768:
        ids.add("FMT-SIZE-01")
    return sorted(ids & _RULE_IDS)

def _doc_ids(doc):
    """Docs full text, line by line: STR + prose binding,
    citing FMT-DOC-01 (B-DOC-R46). Pinned URLs/values stay
    legal (matrix proves)."""
    ids = set()
    for line in doc.splitlines():
        line_ids = _prose_ids(line)
        if line_ids:
            ids |= line_ids
            ids.add("FMT-DOC-01")
    return ids


