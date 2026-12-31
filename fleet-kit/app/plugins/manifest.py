"""manifest 格式校验与规范化 (move-only 自 app/plugins.py)。"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from urllib.parse import unquote, urlparse, urlunparse
from .core import (
    MAX_MANIFEST_BYTES,
    PluginError,
    _AUTHOR_FIELDS,
    _AUTH_TYPES,
    _BRAND_COLOR,
    _EMAIL,
    _ENV_NAME,
    _HOOK_EVENTS,
    _INTERFACE_TEXT,
    _KNOWN_FIELDS,
    _LICENSE_WORD,
    _MAX_DEPTH,
    _MISSING,
    _RawFloat,
    _RawInt,
    _SLUG,
    _TAG,
    _WARN_NAME,
    _semver_key,
    _text,
    loads_preserving_number_tokens,
)
from .labels import (
    _EXACT_LABELS,
)
from .scan import (
    _is_placeholder,
    _judge_pair,
    _norm_label,
    _path_format_ok,
    _pct_decode,
    _raw_scan,
    _refuse,
    _scan_normalized,
    _scan_text,
    _token_shape,
)


# ------------------------------------------------------------------
# URL and path format.
# ------------------------------------------------------------------
_PARAM_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-\[\]]{0,63}$")


def _url_params_scan(value: str, field: str) -> None:
    parsed = urlparse(value)
    # urlparse lifts the last segment's ;matrix into params;
    # judge it with the path matrix pairs (M20).
    path_parts = parsed.path.split("/")
    if parsed.params:
        path_parts[-1] = path_parts[-1] + ";" + parsed.params
    for part in path_parts:
        if ";" in part:
            for pair in part.split(";")[1:]:
                if "=" in pair or ":" in pair:
                    name, _, val = re.split(r"[:=]", pair, maxsplit=1) \
                        if False else (pair.split("=", 1)[0]
                                       if "=" in pair else
                                       pair.split(":", 1)[0],
                                       None,
                                       pair.split("=", 1)[1]
                                       if "=" in pair else
                                       pair.split(":", 1)[1])
                    if "%" in name:
                        # Percent-encoded exact label judges as
                        # (ii) before the param-name format gate.
                        _judge_pair(name, unquote(val), "query",
                                    f"manifest.{field}")
                    if not _PARAM_NAME.match(name):
                        raise PluginError(
                            400, f"manifest.{field} url param name "
                                 "must start alphanumeric <=64 "
                                 "(e.g. ?page=1)")
                    _judge_pair(name, unquote(val), "query",
                                f"manifest.{field}")
    for chunk, is_fragment in ((parsed.query, False),
                               (parsed.fragment, True)):
        if not chunk:
            continue
        if is_fragment and "=" not in chunk and ":" not in chunk:
            continue
        for pair in re.split(r"[&;]", chunk):
            if not pair:
                continue
            if "=" in pair:
                name, val = pair.split("=", 1)
            elif ":" in pair:
                name, val = pair.split(":", 1)
            else:
                continue
            if "%" in name:
                _judge_pair(name, unquote(val), "query",
                            f"manifest.{field}")
            if not _PARAM_NAME.match(name):
                raise PluginError(
                    400, f"manifest.{field} url param name must "
                         "start alphanumeric <=64 (e.g. ?page=1)")
            _judge_pair(name, unquote(val), "query",
                        f"manifest.{field}")
    segs = [s for s in parsed.path.split("/") if s]
    for i in range(len(segs) - 1):
        norm = _norm_label(segs[i].split(";")[0])
        nxt = segs[i + 1].split(";")[0]
        if (norm in _EXACT_LABELS or norm == "auth") \
                and _token_shape(nxt) and not _is_placeholder(nxt):
            _refuse(f"manifest.{field}")


def _web_url(value: str, field: str, *, https_only: bool = False,
             allow_bare: bool = False, allow_git: bool = False) -> str:
    if value == "":
        return ""
    if any(c.isspace() or ord(c) < 0x20 or c == "\\"
           or unicodedata.category(c) == "Cf" for c in value):
        raise PluginError(400, f"manifest.{field} must be an https url (e.g. https://example.test/x)")
    if allow_git and re.fullmatch(
            r"git@[A-Za-z0-9.-]+:[A-Za-z0-9._~/-]+", value):
        _url_params_scan("https://host/" + value.split(":", 1)[1],
                         field)
        _scan_text(value, f"manifest.{field}", "strongform")
        return value
    parsed = urlparse(value)
    scheme = parsed.scheme.lower()
    if scheme:
        allowed = {"https"} if https_only else {"http", "https"}
        if allow_git and scheme == "ssh":
            if (not parsed.username or parsed.password
                    or not parsed.hostname):
                raise PluginError(
                    400, f"manifest.{field} must be an https url (e.g. https://example.test/x)")
            try:
                ssh_port = parsed.port
            except ValueError:
                raise PluginError(
                    400, f"manifest.{field} url port must be 1-65535 (e.g. https://example.test:443/x)")
            if ssh_port is not None and not 1 <= ssh_port <= 65535:
                raise PluginError(
                    400, f"manifest.{field} url port must be 1-65535 (e.g. https://example.test:443/x)")
            _url_params_scan(value, field)
            return value
        if scheme not in allowed:
            raise PluginError(
                400, f"manifest.{field} url scheme must be "
                     "https (e.g. https://example.test/x)")
        if parsed.username or parsed.password or not parsed.hostname:
            raise PluginError(
                400, f"manifest.{field} url must not carry "
                     "userinfo (e.g. https://example.test/x)")
        try:
            port = parsed.port
        except ValueError:
            raise PluginError(400, f"manifest.{field} url port must be 1-65535 (e.g. https://example.test:443/x)")
        if port is not None and not 1 <= port <= 65535:
            raise PluginError(400, f"manifest.{field} url port must be 1-65535 (e.g. https://example.test:443/x)")
        _url_params_scan(value, field)
        host = parsed.hostname.lower()
        netloc = f"[{host}]" if ":" in host else host
        if port:
            netloc = f"{netloc}:{port}"
        return urlunparse((scheme, netloc, parsed.path,
                           parsed.params, parsed.query,
                           parsed.fragment))
    if https_only or not allow_bare:
        raise PluginError(
            400, f"manifest.{field} must be an https url "
                 "(e.g. https://example.test/x)")
    first = value.split("/", 1)[0]
    if value.startswith("//") or "@" in first or ":" in first:
        raise PluginError(400, f"manifest.{field} must be an https url (e.g. https://example.test/x)")
    return value


def _safe_rel_path(value, field: str, cap: int = 300) -> str:
    p = _text(value, field, cap)
    decoded = _pct_decode(p, f"manifest.{field}", "format")
    for candidate in (p, decoded):
        if not _path_format_ok(candidate):
            raise PluginError(
                400, f"manifest.{field} must be a relative path "
                     "(e.g. skills/demo)")
    segs = [s for s in p.split("/") if s and s != "."]
    for i, seg in enumerate(segs):
        _scan_text(seg, f"manifest.{field}", "strongform")
        if i + 1 < len(segs):
            norm = _norm_label(seg)
            if (norm in _EXACT_LABELS or norm == "auth") \
                    and _token_shape(segs[i + 1]) \
                    and not _is_placeholder(segs[i + 1]):
                _refuse(f"manifest.{field}")
    return p


def _asset_ref(value: str, field: str) -> str:
    if value == "":
        return ""
    if len(value) > 500:
        raise PluginError(400, f"manifest.{field} must be <=500 (e.g. logo.png)")
    if "://" in value or value.lower().startswith(
            ("javascript:", "data:", "vbscript:")):
        return _web_url(value, field, https_only=True,
                        allow_bare=False)
    return _safe_rel_path(value, field, 500)


def _validate_connectors(conn_in: list, label: str) -> list:
    connectors = []
    seen = set()
    for c in conn_in:
        if not isinstance(c, dict):
            raise PluginError(400, f"{label} entries must be objects")
        cid = c.get("id", _MISSING)
        if not isinstance(cid, str) or len(cid) > 64 \
                or not _SLUG.match(cid):
            raise PluginError(
                400, "connector needs slug id "
                     "(e.g. demo-plugin)")
        auth = c.get("auth", "none")
        if not isinstance(auth, str) or auth not in _AUTH_TYPES:
            raise PluginError(
                400, "connector auth must be oauth/api_key/none")
        if cid in seen:
            raise PluginError(400, "duplicate connector id")
        seen.add(cid)
        connectors.append({"id": cid, "auth": auth})
    return connectors


def _field(manifest: dict, key: str, default, types, label: str):
    value = manifest.get(key, _MISSING)
    if value is _MISSING:
        return default
    if not isinstance(value, types):
        raise PluginError(400, f"manifest.{label} has wrong type")
    return value


def _prose_text(value, field: str, cap: int = 500) -> str:
    text = _text(value, field, cap)
    if any((ord(c) < 0x20 and c not in "\n\t") or ord(c) == 0x7f
           for c in text):
        raise PluginError(
            400, f"manifest.{field} must not contain control chars")
    return text


def _license_ok(value: str) -> bool:
    tokens = re.findall(r"\(|\)|[^\s()]+", value)
    if not tokens:
        return False
    pos = 0

    def parse_expr():
        nonlocal pos
        if not parse_term():
            return False
        while pos < len(tokens) and tokens[pos] in ("AND", "OR"):
            pos += 1
            if not parse_term():
                return False
        return True

    def parse_term():
        nonlocal pos
        if pos < len(tokens) and tokens[pos] == "(":
            pos += 1
            if not parse_expr():
                return False
            if pos >= len(tokens) or tokens[pos] != ")":
                return False
            pos += 1
        elif pos < len(tokens) and _LICENSE_WORD.match(tokens[pos]) \
                and tokens[pos] not in ("AND", "OR", "WITH"):
            pos += 1
        else:
            return False
        if pos < len(tokens) and tokens[pos] == "WITH":
            pos += 1
            if pos >= len(tokens) or not _LICENSE_WORD.match(
                    tokens[pos]):
                return False
            pos += 1
        return True

    return parse_expr() and pos == len(tokens)


def _command_ok(command: str) -> bool:
    if not 1 <= len(command) <= 300 or command.startswith("-"):
        return False
    if "://" in command or not any(c.isalnum() for c in command):
        return False
    if re.match(r"[/\\]{2}", command):
        return False  # UNC network-share form (design N8)
    parts = re.split(r"[/\\]", command.lstrip("/\\"))
    for i, part in enumerate(parts):
        if i == 0 and re.fullmatch(r"[A-Za-z]:", part):
            continue
        if part == ".." or not re.fullmatch(
                r"[A-Za-z0-9._-]+", part):
            return False
    return True


def _source_checked(source) -> str:
    if not isinstance(source, str) or len(source) > 200:
        raise PluginError(400, "source must be a slug or https url <=200 (e.g. demo-plugin)")
    if source == "":
        return ""
    if "://" in source:
        return _web_url(source, "source")
    if len(source) <= 64 and _SLUG.match(source):
        _scan_text(source, "source", "identifier")
        return source
    raise PluginError(400, "source must be a slug or https url <=200 (e.g. demo-plugin)")



def _strong_form_name(name: str) -> bool:
    """True when a field name itself is a strong-form credential
    string; such names are never echoed back in warnings."""
    try:
        _scan_text(name, "manifest", "strongform")
    except PluginError:
        return True
    return False


def _raw_token_extra(manifest) -> int:
    """Bytes the canonical dumps undercounts when a numeric
    source token is longer than its parsed value (12.30, a
    past-digit-limit integer sentinel); counted toward 64K."""
    extra = 0
    stack = [(manifest, 0)]
    while stack:
        obj, depth = stack.pop()
        if depth > _MAX_DEPTH:
            raise PluginError(400, "manifest nested too deep")
        if isinstance(obj, dict):
            stack.extend((v, depth + 1)
                         for v in obj.values())
        elif isinstance(obj, list):
            stack.extend((v, depth + 1) for v in obj)
        elif isinstance(obj, (_RawInt, _RawFloat)):
            extra += max(0, len(obj.raw) - len(repr(
                int(obj) if isinstance(obj, _RawInt)
                else float(obj))))
    return extra


def validate_manifest(manifest) -> dict:
    """校验并归一 manifest; 返回 {manifest, risk, warnings, sha256}。

    五步管线: 原始层 -> 逐字段格式 -> 白名单规范化 -> 结构复扫
    -> sha 只基于规范化结果, 原始串永不落库。
    """
    if isinstance(manifest, (str, bytes, bytearray)):
        # Raw JSON text entry (K1b): numeric source tokens are
        # preserved for the exact-label numeric judgment.
        text = bytes(manifest) if isinstance(
            manifest, (bytes, bytearray)) else manifest
        try:
            text_len = len(text.encode() if isinstance(text, str)
                           else text)
        except UnicodeEncodeError:
            raise PluginError(400, "manifest must be JSON-shaped")
        if text_len > MAX_MANIFEST_BYTES:
            raise PluginError(400, "manifest too large")
        try:
            manifest = loads_preserving_number_tokens(text)
        except (ValueError, RecursionError):
            raise PluginError(400, "manifest must be JSON-shaped")
    if not isinstance(manifest, dict):
        raise PluginError(400, "manifest must be an object")
    # Structural precheck, one iterative traversal with the
    # shared depth discipline (gate3 Q3): nesting past
    # _MAX_DEPTH and reference cycles are format refusals
    # before any recursive judgment runs; lone surrogates
    # fail closed as format, never a 500 from an encode
    # deep in the pipeline (P11). Depth policy is the same
    # bound the raw scan applies; the decode bound (Q6,
    # 3 layers) is a separate, documented limit.
    stack = [(manifest, 1, False)]
    path_ids = set()
    while stack:
        cur, depth, exiting = stack.pop()
        if exiting:
            path_ids.discard(id(cur))
            continue
        if depth > _MAX_DEPTH:
            raise PluginError(400, "manifest nested too deep")
        if isinstance(cur, (dict, list)):
            if id(cur) in path_ids:
                raise PluginError(
                    400, "manifest must be JSON-shaped")
            path_ids.add(id(cur))
            stack.append((cur, depth, True))
            children = (list(cur.keys()) + list(cur.values())
                        if isinstance(cur, dict) else cur)
            stack.extend((v, depth + 1, False)
                         for v in children)
        elif isinstance(cur, str) and any(
                0xD800 <= ord(c) <= 0xDFFF for c in cur):
            raise PluginError(400, "manifest must be JSON-shaped")
    try:
        raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        raw_len = len(raw.encode())
    except (TypeError, ValueError, RecursionError,
            UnicodeEncodeError):
        # A huge int past the digit limit or a lone surrogate
        # must not mask an exact-label refusal or crash (P11/
        # P14): the raw layer judges first, then format.
        _raw_scan(manifest)
        raise PluginError(400, "manifest must be JSON-shaped")
    if raw_len + _raw_token_extra(manifest) > MAX_MANIFEST_BYTES:
        raise PluginError(400, "manifest too large")
    _raw_scan(manifest)
    warnings = []
    unnamed = 0
    for k in sorted(manifest):
        if k in _KNOWN_FIELDS:
            continue
        if _WARN_NAME.match(k) and not _strong_form_name(k):
            warnings.append(f"unknown field ignored: {k}")
        else:
            unnamed += 1
    if unnamed:
        warnings.append(f"unknown fields ignored: {unnamed}")

    name = _text(manifest.get("name", ""), "name", 64)
    if not _SLUG.match(name):
        raise PluginError(
            400, "manifest.name must be a slug (e.g. demo-plugin)")
    version = _text(manifest.get("version", ""), "version", 64)
    _semver_key(version)

    author_in = _field(manifest, "author", {}, dict, "author")
    author = {}
    for k in sorted(author_in):
        if k not in _AUTHOR_FIELDS:
            continue
        if k == "name":
            author[k] = _prose_text(author_in[k], "author.name", 300)
        else:
            author[k] = _text(author_in[k], f"author.{k}", 300)
    if author.get("email"):
        email = author["email"]
        if len(email) > 254 or len(email.split("@")[0]) > 64 \
                or not _EMAIL.match(email):
            raise PluginError(400, "manifest.author.email must be an email (e.g. dev@example.test)")
    if "url" in author:
        author["url"] = _web_url(author["url"], "author.url")

    keywords = _field(manifest, "keywords", [], list, "keywords")
    if len(keywords) > 50 or not all(
            isinstance(k, str) and 1 <= len(k) <= 32
            and _TAG.match(k) for k in keywords):
        raise PluginError(
            400, "manifest.keywords must be tags <=32, list <=50")

    skills = _field(manifest, "skills", [], list, "skills")
    if len(skills) > 100:
        raise PluginError(400, "manifest.skills must be a list <=100")
    skills = [_safe_rel_path(x, "skills[]") for x in skills]

    mcp_in = _field(manifest, "mcpServers", {}, dict, "mcpServers")
    if len(mcp_in) > 20:
        raise PluginError(
            400, "manifest.mcpServers must be an object <=20")
    mcp = {}
    has_command = False
    for srv_name, srv in mcp_in.items():
        if (not isinstance(srv_name, str) or len(srv_name) > 64
                or not _SLUG.match(srv_name)
                or not isinstance(srv, dict)):
            raise PluginError(
                400, "mcpServers entry invalid (slug name, "
                     "e.g. demo-plugin)")
        env = _field(srv, "env", [], list,
                     "mcpServers.*.env")
        if len(env) > 50 or not all(
                isinstance(e, str) and _ENV_NAME.match(e)
                for e in env):
            raise PluginError(
                400, "mcpServers env: names only, never values")
        if ("command" in srv) == ("url" in srv):
            raise PluginError(
                400, "mcpServers entry needs exactly one of "
                     "command or url")
        if "command" in srv:
            has_command = True
            command = _text(
                srv["command"], "mcpServers.*.command", 300)
            if not _command_ok(command):
                raise PluginError(
                    400, "mcpServers command must be a "
                         "single executable token")
            args = _field(srv, "args", [], list,
                          "mcpServers.*.args")
            if len(args) > 100 or not all(
                    isinstance(a, str) and len(a) <= 300
                    and not any(ord(c) < 0x20 or ord(c) == 0x7f
                                for c in a) for a in args):
                raise PluginError(
                    400, "mcpServers args invalid")
            entry = {"command": command, "args": list(args)}
        else:
            url = _text(srv["url"], "mcpServers.*.url", 500)
            entry = {"url": _web_url(
                url, "mcpServers.*.url",
                https_only=True, allow_bare=False)}
        if env:
            entry["env"] = list(env)
        mcp[srv_name] = entry

    conn_raw = manifest.get("connectors", _MISSING)
    apps_raw = manifest.get("apps", _MISSING)
    connectors = []
    apps_checked = None
    if conn_raw is not _MISSING:
        if not isinstance(conn_raw, list) or len(conn_raw) > 50:
            raise PluginError(
                400, "manifest.connectors must be a list <=50")
        connectors = _validate_connectors(
            conn_raw, "manifest.connectors")
    if apps_raw is not _MISSING:
        if not isinstance(apps_raw, list) or len(apps_raw) > 50:
            raise PluginError(400, "manifest.apps must be a list <=50")
        apps_checked = _validate_connectors(apps_raw, "manifest.apps")
    if conn_raw is _MISSING and apps_checked is not None:
        connectors = apps_checked

    hooks_in = _field(manifest, "hooks", {}, dict, "hooks")
    hooks = {}
    for event, entries in hooks_in.items():
        if not isinstance(event, str) or event not in _HOOK_EVENTS:
            raise PluginError(400, "unknown hook event")
        if (not isinstance(entries, list) or not entries
                or len(entries) > 20 or not all(
                    isinstance(e, dict)
                    and isinstance(e.get("command"), str)
                    and e["command"].strip()
                    and "\x00" not in e["command"]
                    and len(e["command"]) <= 500
                    for e in entries)):
            raise PluginError(
                400, f"hooks.{event} entries need non-empty command")
        hooks[event] = [{"command": e["command"]} for e in entries]

    iface_in = _field(manifest, "interface", {}, dict, "interface")
    interface = {}
    for k in sorted(iface_in):
        if k not in _INTERFACE_TEXT:
            continue
        if k == "category":
            interface[k] = _prose_text(iface_in[k],
                                       "interface.category", 64)
        elif k in ("displayName", "shortDescription",
                   "longDescription", "developerName"):
            interface[k] = _prose_text(iface_in[k],
                                       f"interface.{k}", 500)
        else:
            interface[k] = _text(iface_in[k], f"interface.{k}", 500)
    if interface.get("brandColor") and not _BRAND_COLOR.match(
            interface["brandColor"]):
        raise PluginError(400, "manifest.interface.brandColor must be a hex color (e.g. #0B1F3A)")
    for url_field in ("websiteURL", "privacyPolicyURL",
                      "termsOfServiceURL"):
        if url_field in interface:
            interface[url_field] = _web_url(
                interface[url_field], f"interface.{url_field}")
    for asset_field in ("logo", "composerIcon"):
        if asset_field in interface:
            interface[asset_field] = _asset_ref(
                interface[asset_field], f"interface.{asset_field}")
    if "defaultPrompt" in iface_in:
        dp = iface_in["defaultPrompt"]
        if isinstance(dp, str):
            interface["defaultPrompt"] = _prose_text(
                dp, "interface.defaultPrompt")
        elif (isinstance(dp, list) and len(dp) <= 10 and all(
                isinstance(x, str) and x.strip() and len(x) <= 500
                for x in dp)):
            interface["defaultPrompt"] = [
                _prose_text(x, "interface.defaultPrompt") for x in dp]
        else:
            raise PluginError(400, "interface.defaultPrompt invalid")
    if "capabilities" in iface_in:
        caps = iface_in["capabilities"]
        if (not isinstance(caps, list) or len(caps) > 50 or not all(
                isinstance(x, str) and 1 <= len(x) <= 32
                and _TAG.match(x) for x in caps)):
            raise PluginError(
                400, "interface.capabilities must be tags <=32")
        interface["capabilities"] = list(caps)

    license_value = _text(manifest.get("license", ""), "license", 100)
    if license_value and not _license_ok(license_value):
        raise PluginError(400, "manifest.license must be an SPDX expression (e.g. MIT)")

    risk = "high" if (hooks or has_command) else "low"
    normalized = {
        "name": name, "version": version,
        "description": _prose_text(
            manifest.get("description", ""), "description"),
        "author": author,
        "homepage": _web_url(
            _text(manifest.get("homepage", ""), "homepage", 500),
            "homepage"),
        "repository": _web_url(
            _text(manifest.get("repository", ""), "repository", 500),
            "repository", allow_git=True),
        "license": license_value,
        "keywords": list(keywords), "skills": skills,
        "mcpServers": mcp, "connectors": connectors,
        "hooks": hooks, "interface": interface,
    }
    _scan_normalized(normalized, "manifest")
    canon = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
    return {"manifest": normalized, "risk": risk, "warnings": warnings,
            "sha256": hashlib.sha256(
                canon.encode("utf-8", "surrogatepass")).hexdigest()}
