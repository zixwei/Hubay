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


