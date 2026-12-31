"""插件核心常量、PluginError 与基础 helper (move-only 自 app/plugins.py)。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone


_TABLE = """
CREATE TABLE IF NOT EXISTS plugin_installs (
    tenant_id TEXT NOT NULL,
    plugin_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    risk TEXT NOT NULL DEFAULT 'low',
    risk_acknowledged INTEGER NOT NULL DEFAULT 0,
    risk_ack_version TEXT NOT NULL DEFAULT '',
    risk_ack_sha256 TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    installed_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, plugin_id)
);
CREATE INDEX IF NOT EXISTS idx_plugin_installs_tenant
    ON plugin_installs (tenant_id);
"""


MAX_MANIFEST_BYTES = 64 * 1024
# One depth discipline for every manifest traversal (raw
# scan, bound judgment, placeholder scan, structural
# precheck): nesting past this is a format refusal,
# never a RecursionError (gate3 Q3).
_MAX_DEPTH = 32
_KNOWN_FIELDS = {
    "name", "version", "description", "author", "homepage",
    "repository", "license", "keywords", "skills", "mcpServers",
    "apps", "connectors", "hooks", "interface",
}
_SLUG = re.compile(r"^[a-z0-9]+([-_][a-z0-9]+)*$")
_TAG = _SLUG
# semver 2.0.0 strict: core/prerelease numeric identifiers carry no
# leading zero and no empty identifier anywhere (build included).
_SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_HOOK_EVENTS = {
    "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
    "Stop", "SubagentStop",
}
_AUTH_TYPES = {"oauth", "api_key", "none"}
_AUTHOR_FIELDS = {"name", "email", "url"}
_INTERFACE_TEXT = {
    "displayName", "shortDescription", "longDescription",
    "developerName", "category", "websiteURL", "privacyPolicyURL",
    "termsOfServiceURL", "brandColor", "composerIcon", "logo",
}
_MISSING = object()
_BRAND_COLOR = re.compile(r"^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6}|"
                          r"[0-9A-Fa-f]{8})$")
_LICENSE_WORD = re.compile(r"^[A-Za-z0-9.+-]+$")
_WARN_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
    r"(\.\d{1,6})?(Z|[+-]\d{2}:\d{2}|[+-]\d{4}|[+-]\d{2})$")


class PluginError(Exception):
    """Rejection with a distinguishable source (design v1 s0):
    (i) "format" field-format violation, (ii) "exact-label"
    exact credential label bound to a literal, (iii)
    "strong-form" strong-form credential value. The source is
    carried on the exception and appended to the message as
    [source=...]; the rejected value/key is never echoed.
    Lifecycle errors (403/404/409) carry source=None."""

    def __init__(self, status: int, message: str, source=None):
        if source is None and status == 400:
            source = "format"
        if source is not None:
            message = f"{message} [source={source}]"
        super().__init__(message)
        self.status = status
        self.message = message
        self.source = source


class _RawInt(int):
    """JSON integer preserving its source token text (K1b raw
    counting). A token past the int<->str digit limit keeps a
    sentinel magnitude; the raw text still judges."""

    def __new__(cls, raw: str):
        try:
            value = int(raw)
        except ValueError:
            value = -(10 ** 30) if raw.startswith("-") else 10 ** 30
        obj = super().__new__(cls, value)
        obj.raw = raw
        return obj


class _RawFloat(float):
    """JSON float preserving its source token text (K1b: 12.30
    and 1e-999 judge on the source token, not the float)."""

    def __new__(cls, raw: str):
        obj = super().__new__(cls, float(raw))
        obj.raw = raw
        return obj


def loads_preserving_number_tokens(text):
    """json.loads keeping numeric source tokens (K1b plumbing
    for the install route and stored-manifest re-check)."""
    return json.loads(text, parse_int=_RawInt, parse_float=_RawFloat)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _semver_key(version) -> tuple:
    # type + length first: a non-string or a huge digit string is a
    # 400, never a TypeError/ValueError escaping as 500. The raw
    # value is not echoed back in the error.
    if not isinstance(version, str) or len(version) > 64:
        raise PluginError(400, "manifest.version must be semver (e.g. 1.0.0)")
    m = _SEMVER.match(version)
    if not m:
        raise PluginError(400, "manifest.version must be semver (e.g. 1.0.0)")
    core = tuple(int(m.group(i)) for i in (1, 2, 3))
    pre = m.group(4)
    if pre is None:
        return core + ((1, ()),)
    # semver 2.0.0 item 11: numeric identifiers compare numerically
    # and rank below alphanumeric ones; shorter list ranks lower
    # when it is a prefix of the longer.
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x)
                for x in pre.split("."))
    return core + ((0, ids),)


def _text(value, field: str, cap: int = 500) -> str:
    """Present value must be a string; None is wrong type, not empty.
    Callers pass the default only when the field is absent."""
    if not isinstance(value, str) or len(value) > cap:
        raise PluginError(400, f"manifest.{field} must be a string <={cap} (e.g. demo)")
    return value
