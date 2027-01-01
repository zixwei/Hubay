def parse_proxy_uri(uri: str) -> Proxy:
    if not isinstance(uri, str):
        raise ProxyPoolError("proxy URI must be text")
    uri = uri.strip().lstrip("\ufeff").strip()
    scheme, sep, rest = uri.partition("://")
    scheme = scheme.lower()
    if not sep:
        raise ProxyPoolError("malformed proxy URI")
    if scheme == "vmess":
        return _parse_vmess(rest)
    if scheme == "ss":
        return _parse_ss(uri)
    if scheme in ("trojan", "vless", "hysteria2", "hy2", "http", "https", "socks5", "socks"):
        parts, host, port = _urlsplit(uri, scheme)
        if not host or not port:
            raise ProxyPoolError(f"missing host/port in {scheme} URI")
        name = unquote(parts.fragment) or f"{scheme}-{host}-{port}"
        query = dict(parse_qsl(parts.query))
        user = unquote(parts.username) if parts.username else None
        password = unquote(parts.password) if parts.password else None
        uuid = None
        if scheme == "vless":
            uuid, user = user, None
        elif scheme in ("trojan", "hysteria2", "hy2") and user and not password:
            password, user = user, None
        return Proxy(name=name, type=scheme, server=host, port=port,
                     username=user, password=password, uuid=uuid, params=query)
    raise ProxyPoolError(f"unsupported proxy URI scheme: {scheme!r}")


def _parse_ss(uri: str) -> Proxy:
    parts, host, port = _urlsplit(uri, "ss")
    name = unquote(parts.fragment) or "ss"
    query = dict(parse_qsl(parts.query))
    if host and port:  # SIP002: ss://userinfo@host:port
        if parts.password is not None:
            # Plain userinfo: ss://method:password@host (password may itself
            # contain ':' percent-encoded or raw after the first colon).
            method = unquote(parts.username or "")
            password = unquote(parts.password)
        else:
            userinfo = unquote(parts.username or "")
            if ":" in userinfo:  # plain method:password, never base64-decode
                method, _, password = userinfo.partition(":")
            else:
                # Base64 only counts when it decodes to method:password.
                decoded = _b64_text(userinfo)
                if decoded and ":" in decoded:
                    method, _, password = decoded.partition(":")
                else:
                    method, password = userinfo, ""
        if not method:
            raise ProxyPoolError("malformed ss URI: missing method")
        return Proxy(name=name, type="ss", server=host, port=port,
                     password=password or None, params={**query, "cipher": method})
    if "@" in uri[5:].split("#")[0].split("?")[0]:
        # SIP002 shape but missing host or port (legacy base64 has no '@').
        raise ProxyPoolError("malformed ss URI: missing host/port")
    # Legacy: ss://base64(method:password@host:port)
    decoded = _b64_text(uri[5:].split("#")[0].split("?")[0])
    if not decoded or "@" not in decoded:
        raise ProxyPoolError("malformed ss URI")
    creds, _, hostport = decoded.rpartition("@")
    method, _, password = creds.partition(":")
    host, _, port_text = hostport.rpartition(":")
    port = _strict_port(port_text)
    if not method or not host or port is None:
        raise ProxyPoolError("malformed ss URI")
    return Proxy(name=name, type="ss", server=host, port=port,
                 password=password or None, params={**query, "cipher": method})


def _parse_vmess(rest: str) -> Proxy:
    decoded = _b64_text(rest.strip().split("#")[0])
    if not decoded:
        raise ProxyPoolError("malformed vmess URI")
    try:
        cfg = json.loads(decoded)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ProxyPoolError("malformed vmess payload") from exc
    if not isinstance(cfg, dict):
        raise ProxyPoolError("malformed vmess payload")
    port = _strict_port(cfg.get("port"))
    server = cfg.get("add")
    if port is None or not isinstance(server, str) or not server:
        raise ProxyPoolError("malformed vmess payload: bad server/port")
    params = {}
    for k in ("net", "tls", "sni", "host", "path", "scy", "type"):
        v = cfg.get(k)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v):
            params[k] = str(v)
    ps = cfg.get("ps")
    uid = cfg.get("id")
    return Proxy(name=ps if isinstance(ps, str) and ps else "vmess", type="vmess",
                 server=server, port=port,
                 uuid=uid if isinstance(uid, str) and uid else None, params=params)


# --- Minimal Clash YAML subset parser (no PyYAML dependency) ---------------

def _strip_yaml_comment(line: str) -> str:
    """Strip a trailing ``# comment`` outside quotes. A ``#`` only starts a
    comment at line start or after whitespace (YAML rule), so ``p#ss`` and
    quoted ``"p # ss"`` survive intact."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                quote = None
        elif quote == "'":
            if c == "'":
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _split_top_level(text: str) -> list[str]:
    """Split on commas at bracket depth 0, outside quotes."""
    parts, depth, quote, start = [], 0, None, 0
    i = 0
    while i < len(text):
        c = text[i]
        if quote == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                quote = None
        elif quote == "'":
            if c == "'":
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[(":
            depth += 1
        elif c in "}])":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _split_kv(text: str) -> tuple[str, Optional[str]]:
    """Split ``key: value`` on the first depth-0, unquoted colon."""
    depth, quote = 0, None
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[(":
            depth += 1
        elif c in "}])":
            depth -= 1
        elif c == ":" and depth == 0:
            return text[:i].strip().strip("\"'"), text[i + 1:].strip()
    return text.strip().strip("\"'"), None


def _yaml_scalar(value: str) -> str:
    value = value.strip().rstrip(",")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        return inner.replace("''", "'") if value[0] == "'" else inner
    return value


_MAX_NESTING_DEPTH = 32


def _parse_flow_value(value: str, depth: int = 0):
    if depth > _MAX_NESTING_DEPTH:
        raise ProxyPoolError("proxy entry nested too deeply")
    value = value.strip()
    if value.startswith("{") and value.endswith("}"):
        return _parse_flow_map(value, depth)
    if value.startswith("[") and value.endswith("]"):
        return [_parse_flow_value(p, depth + 1)
                for p in _split_top_level(value[1:-1])]
    return _yaml_scalar(value)


def _parse_flow_map(payload: str, depth: int = 0) -> dict:
    if depth > _MAX_NESTING_DEPTH:
        raise ProxyPoolError("proxy entry nested too deeply")
    inner = payload.strip()
    if inner.startswith("{") and inner.endswith("}"):
        inner = inner[1:-1]
    out: dict = {}
    for part in _split_top_level(inner):
        key, value = _split_kv(part)
        if value is not None:
            out[key] = _parse_flow_value(value, depth + 1)
    return out


def _yaml_kv(target: dict, text: str) -> dict:
    key, value = _split_kv(text)
    if value is None:
        return target
    target[key] = {} if value == "" else _parse_flow_value(value)
    return target


def parse_clash_yaml(text: str) -> list[Proxy]:
    """Parse the ``proxies:`` list of a Clash YAML config (subset).

    Handles block items (``- name: x`` + indented keys), flow items
    (``- {name: x, ...}``), a same-line flow list
    (``proxies: [{...}, {...}]``, possibly spanning lines), quoted strings,
    inline ``# comments`` outside quotes, and nested maps/lists
    (``ws-opts``/``reality-opts``/``grpc-opts``/``headers``), which are
    flattened by _proxy_from_mapping. For full YAML fidelity, pre-parse
    with PyYAML and feed dicts to ProxyPool.from_mappings().
    """
    if not isinstance(text, str):
        raise ProxyPoolError("Clash YAML must be text")
    text = text.lstrip("\ufeff")
    raw_lines = [_strip_yaml_comment(line) for line in text.splitlines()]
    items: list[dict] = []
    bad_item_ids: set[int] = set()  # entries isolated per-entry, siblings kept
    in_proxies = False
    proxies_indent = 0
    current: Optional[dict] = None
    current_indent = 0
    # Stack of (indent, container, parent_dict, key) for nested maps/lists.
    stack: list[list] = []
    i = 0
    while i < len(raw_lines):
        raw = raw_lines[i]
        i += 1
        if not raw.strip() or raw.strip() in ("---", "..."):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if not in_proxies:
            if stripped == "proxies:" or stripped.startswith("proxies:"):
                in_proxies, proxies_indent = True, indent
                rest = stripped[len("proxies:"):].strip()
                if rest.startswith("["):
                    flow = rest
                    while flow.count("[") > flow.count("]") and i < len(raw_lines):
                        flow += " " + raw_lines[i].strip()
                        i += 1
                    inner = flow[1:flow.rfind("]")] if "]" in flow else flow[1:]
                    for part in _split_top_level(inner):
                        if part.startswith("{"):
                            try:
                                items.append(_parse_flow_map(part))
                            except ProxyPoolError:
                                continue  # skip bad entry, keep siblings
            continue
        is_dash = stripped == "-" or stripped.startswith("- ")
        if is_dash and current is not None and indent > current_indent and stack:
            # Nested list item under the current proxy (e.g. alpn:).
            payload = stripped[1:].strip()
            top = stack[-1]
            if isinstance(top[1], dict) and not top[1]:
                top[1] = []
                top[2][top[3]] = top[1]
            if isinstance(top[1], list):
                try:
                    top[1].append(_parse_flow_value(payload) if payload else "")
                except ProxyPoolError:
                    bad_item_ids.add(id(current))
                    current, stack = None, []
            continue
        if indent <= proxies_indent and not is_dash:
            break  # next top-level section
        if is_dash:
            payload = stripped[1:].strip()
            current, current_indent, stack = {}, indent, []
            items.append(current)
            try:
                if payload.startswith("{"):
                    current.update(_parse_flow_map(payload))
                elif payload:
                    key, value = _split_kv(payload)
                    if value == "":
                        nested: dict = {}
                        current[key] = nested
                        stack.append([indent + 2, nested, current, key])
                    elif value is not None:
                        current[key] = _parse_flow_value(value)
            except ProxyPoolError:
                bad_item_ids.add(id(current))
                current, stack = None, []
            continue
        if current is None or indent <= current_indent:
            continue
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1] if stack and isinstance(stack[-1][1], dict) else current
        key, value = _split_kv(stripped)
        if value is None:
            continue
        if value == "":
            nested = {}
            parent[key] = nested
            stack.append([indent, nested, parent, key])
        else:
            try:
                parent[key] = _parse_flow_value(value)
            except ProxyPoolError:
                bad_item_ids.add(id(current))
                current, stack = None, []
    # Per-entry isolation: an unflattenable/too-deep entry is skipped,
    # never fatal to the whole subscription.
    proxies = []
    for m in items:
        if id(m) in bad_item_ids:
            continue
        try:
            proxy = _proxy_from_mapping(m)
        except ProxyPoolError:
            continue
        if proxy is not None:
            proxies.append(proxy)
    return _dedupe(proxies)


def _flatten_params(m: Mapping) -> dict[str, str]:
    """Flatten nested mapping values into ``a-b-c`` param keys.

    Known Clash nests get their sing-box aliases (ws-opts path/Host,
    reality-opts public-key/short-id, grpc-opts service name). Anything
    that cannot be flattened losslessly (list of maps, exotic objects)
    fails loudly with ProxyPoolError instead of being silently dropped.
    """
    params: dict[str, str] = {}

    def put(key: str, value: object) -> None:
        if isinstance(value, bool):
            params[key] = "true" if value else "false"
        elif isinstance(value, (str, int, float)):
            params[key] = str(value)
        elif value is None:
            return
        else:
            raise ProxyPoolError(f"unsupported nested proxy field: {key!r}")

    def walk(prefix: str, value: object, depth: int = 0,
             path_ids: frozenset = frozenset()) -> None:
        # Depth cap + cycle detection: PyYAML anchors can produce
        # self-referential dicts; both must surface as ProxyPoolError,
        # never RecursionError escaping to the caller.
        if depth > _MAX_NESTING_DEPTH or id(value) in path_ids:
            raise ProxyPoolError(f"unsupported nested proxy field: {prefix!r}")
        if isinstance(value, Mapping):
            path_ids = path_ids | {id(value)}
            for k, v in value.items():
                walk(f"{prefix}-{k}" if prefix else str(k), v, depth + 1, path_ids)
        elif isinstance(value, (list, tuple)):
            if all(isinstance(v, (str, int, float, bool)) or v is None for v in value):
                params[prefix] = ",".join(
                    "true" if v is True else "false" if v is False else str(v)
                    for v in value if v is not None)
            else:
                raise ProxyPoolError(f"unsupported nested proxy field: {prefix!r}")
        else:
            put(prefix, value)

    core_norms = {"name", "type", "server", "port", "username", "password", "uuid"}
    for k, v in m.items():
        if _norm_key(k) in core_norms:
            continue
        walk(str(k), v)
    # Alias/case variants (publicKey, HOST, ws_opts, WS-OPTS...) resolve
    # to the canonical exporter keys; unrecognized reality blocks raise.
    return _canonicalize_params(params)


