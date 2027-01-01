
__all__ = [
    "Proxy",
    "ProxyPool",
    "ProxyPoolError",
    "parse_clash_yaml",
    "parse_subscription",
    "parse_proxy_uri",
    "to_singbox_outbound",
    "to_singbox_config",
    "tcp_probe",
]

SUPPORTED_TYPES = ("http", "https", "socks5", "ss", "vmess", "trojan", "vless", "hysteria2")
_SECRET_KEYS = {"password", "uuid", "auth", "psk", "private-key", "private_key", "token"}


class ProxyPoolError(RuntimeError):
    """Raised when no healthy proxy is available or input is unusable."""


def _validate_server(server: str) -> str:
    """Return a canonical bare host (hostname or IP literal, no brackets).

    Rejects anything that could smuggle userinfo/path/query/fragment into a
    proxy URL (``good.example.com@evil.example.com``, ``/path?x=1#frag``),
    whitespace/control characters, YAML anchors (``*anchor``) and other
    non-host characters. Bracketed IPv6 (``[::1]``) is accepted and stored
    bare (``::1``); proxy_url() re-adds the brackets.
    """
    host = server.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host or len(host) > 253:
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in host):
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    if any(c in host for c in "@/?#\\*[]%!~^|<>\"'`;,&=+$(){}"):
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if ":" in host:  # colon only ever belongs to a valid IPv6 literal
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    if host.endswith(".."):
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    # Canonical form: lower-case, one trailing dot stripped, IDN labels in
    # punycode, so EXAMPLE.com. / example.com / unicode IDN share one
    # rotation key and sing-box never sees a raw unicode server.
    labels = host[:-1].split(".") if host.endswith(".") else host.split(".")
    if all(label.isdigit() for label in labels):
        raise ProxyPoolError(f"bad proxy server: {server!r}")  # not a valid IPv4
    if not labels or any(not label or len(label) > 63 for label in labels):
        raise ProxyPoolError(f"bad proxy server: {server!r}")
    canonical = []
    for label in labels:
        # Hex IP spellings (0x7f000001, 0x7f.1) resolve as IPs in some
        # stacks while looking like hostnames here: reject, fail closed.
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", label):
            raise ProxyPoolError(f"bad proxy server: {server!r}")
        if label.startswith("-") or label.endswith("-"):
            raise ProxyPoolError(f"bad proxy server: {server!r}")
        if not all(c.isalnum() or c in "-_" for c in label):
            raise ProxyPoolError(f"bad proxy server: {server!r}")
        label = label.lower()
        if not label.isascii():
            try:
                label = label.encode("idna").decode("ascii")
            except (UnicodeError, ValueError):
                raise ProxyPoolError(f"bad proxy server: {server!r}") from None
        canonical.append(label)
    return ".".join(canonical)


def _norm_key(key: object) -> str:
    """Case/punctuation-insensitive key form: ``WS-OPTS``, ``ws_opts`` and
    ``wsOpts`` all normalize to ``wsopts``; ``publicKey``/``public-key``/
    ``public_key`` to ``publickey``."""
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


# Normalized param key -> canonical alias the sing-box exporter reads.
_PARAM_ALIASES = {
    "wsoptspath": "ws-path", "wspath": "ws-path",
    "wsoptsheadershost": "ws-host", "headershost": "ws-host",
    "wsoptshost": "ws-host", "wshost": "ws-host",
    "realityoptspublickey": "pbk", "publickey": "pbk",
    "realityoptsshortid": "sid", "shortid": "sid",
    "grpcoptsgrpcservicename": "serviceName",
    "grpcoptsservicename": "serviceName",
    "grpcservicename": "serviceName", "servicename": "serviceName",
    "skipcertverify": "skip-cert-verify",
    "obfspassword": "obfs-password",
}
# Top-level scalar params whose case variants must not be dropped.
_PARAM_CANONICAL = ("sni", "host", "path", "flow", "cipher", "insecure",
                    "security", "network", "obfs", "pbk", "sid")


def _canonicalize_params(params: dict[str, str]) -> dict[str, str]:
    """Resolve alias/case variants to canonical exporter keys.

    ``reality-opts: {publicKey, shortId}``, ``ws-opts.headers: {HOST: ...}``,
    ``Headers``/``ws_opts``/``WS-OPTS`` spellings all land on the same
    canonical keys as the kebab-case forms, so security/transport fields
    are never silently dropped (a dropped reality block would export a
    vless outbound with no TLS at all). A reality block with no recognized
    public key, or ws+grpc opts together, fails loudly instead.
    """
    lookup: dict[str, str] = {}
    for k, v in params.items():
        lookup.setdefault(_norm_key(k), v)
    for norm, canonical in _PARAM_ALIASES.items():
        if norm in lookup:
            params.setdefault(canonical, lookup[norm])
    for canonical in _PARAM_CANONICAL:
        if canonical not in params and _norm_key(canonical) in lookup:
            params[canonical] = lookup[_norm_key(canonical)]
    for key in ("security", "network"):
        if key in params:
            params[key] = params[key].strip().lower()
    has_ws = any(_norm_key(k).startswith("wsopts") for k in params)
    has_grpc = any(_norm_key(k).startswith("grpcopts") for k in params)
    has_reality = any(_norm_key(k).startswith("realityopts") for k in params)
    if has_ws and has_grpc:
        raise ProxyPoolError("proxy has both ws-opts and grpc-opts")
    if has_ws:
        params["network"] = "ws"
    if has_grpc:
        params["network"] = "grpc"
    if has_reality or params.get("security") == "reality":
        if not params.get("pbk"):
            raise ProxyPoolError(
                "reality proxy without a recognized public key "
                "(reality-opts public-key/publicKey)")
        params["security"] = "reality"
    return params


@dataclass(frozen=True)
class Proxy:
    name: str
    type: str
    server: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    uuid: Optional[str] = None
    params: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Strict types: no silent coercion (bool/float ports, list servers...).
        if not isinstance(self.name, str) or not isinstance(self.type, str):
            raise ProxyPoolError("proxy name and type must be strings")
        if not isinstance(self.server, str):
            raise ProxyPoolError("proxy server must be a string")
        if type(self.port) is not int or not (1 <= self.port <= 65535):
            raise ProxyPoolError(f"bad proxy port: {self.port!r}")
        for field_name in ("username", "password", "uuid"):
            value = getattr(self, field_name)
            if value is not None and not isinstance(value, str):
                raise ProxyPoolError(f"proxy {field_name} must be a string or None")
        if not isinstance(self.params, Mapping):
            raise ProxyPoolError("proxy params must be a mapping")
        params: dict[str, str] = {}
        for k, v in self.params.items():
            if isinstance(v, bool):
                params[str(k)] = "true" if v else "false"
            elif isinstance(v, (str, int, float)):
                params[str(k)] = str(v)
            else:
                raise ProxyPoolError(f"unsupported proxy param value for {k!r}")
        t = self.type.strip().lower()
        t = {"socks": "socks5", "hy2": "hysteria2", "shadowsocks": "ss"}.get(t, t)
        if t not in SUPPORTED_TYPES:
            raise ProxyPoolError(f"unsupported proxy type: {self.type!r}")
        server = _validate_server(self.server)
        name = self.name.strip()
        if any(ord(c) < 32 or ord(c) == 127 for c in name):
            raise ProxyPoolError("proxy name contains control characters")
        if not name:  # empty name gets a generated one, never an empty tag
            name = f"{t}-{server}-{self.port}"
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "type", t)
        object.__setattr__(self, "server", server)
        object.__setattr__(self, "params", _canonicalize_params(params))

    def __repr__(self) -> str:  # secrets redacted
        auth = "auth=<redacted>" if (self.username or self.password or self.uuid) else "auth=None"
        return f"Proxy(name={self.name!r}, type={self.type!r}, server={self.server!r}, port={self.port}, {auth})"

    __str__ = __repr__

    @property
    def key(self) -> str:
        return f"{self.type}://{self.server}:{self.port}#{self.name}"

    def proxy_url(self) -> str:
        """HTTP/SOCKS5 URL for HTTP clients. Contains the password: keep secret."""
        if self.type not in ("http", "https", "socks5"):
            raise ProxyPoolError(
                f"{self.type} proxies cannot be used as a plain proxy URL; "
                "run them through a user-installed sing-box/Clash core instead"
            )
        scheme = "socks5" if self.type == "socks5" else self.type
        auth = ""
        if self.username:
            auth = _quote(self.username)
            if self.password:
                auth += ":" + _quote(self.password)
            auth += "@"
        host = f"[{self.server}]" if ":" in self.server else self.server
        if not host.isascii():  # IDN hostname -> punycode for URL consumers
            try:
                host = host.encode("idna").decode("ascii")
            except (UnicodeError, ValueError):
                raise ProxyPoolError(f"bad proxy server: {self.server!r}") from None
        return f"{scheme}://{auth}{host}:{self.port}"


def _quote(s: str) -> str:
    from urllib.parse import quote

    return quote(s, safe="")


# --------------------------------------------------------------------------
# Subscription parsing
# --------------------------------------------------------------------------

def parse_subscription(text: str) -> list[Proxy]:
    """Parse a Clash subscription body in any common shape.

    Accepts: Clash YAML (``proxies:`` list), JSON (``{"proxies": [...]}`` or a
    bare list), a base64 blob of proxy URIs (one per line), or plain URI lines.
    Unparseable lines are skipped; raises ProxyPoolError if nothing parses.
    """
    if not isinstance(text, str):
        raise ProxyPoolError("subscription must be text")
    body = text.strip().lstrip("\ufeff").strip()
    if not body:
        raise ProxyPoolError("empty subscription")
    if body.startswith("{") or body.startswith("["):
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, RecursionError):
            data = None
        if data is not None:
            if isinstance(data, dict) and "proxies" in data:
                items = data["proxies"]
            elif isinstance(data, dict):
                items = [data]  # a single proxy object
            else:
                items = data
            if isinstance(items, dict):
                items = [items]
            if isinstance(items, list):
                # Per-entry isolation: one unflattenable entry is skipped,
                # its siblings survive (same contract as bad URI lines).
                proxies = []
                for m in items:
                    try:
                        proxy = _proxy_from_mapping(m)
                    except ProxyPoolError:
                        continue
                    if proxy is not None:
                        proxies.append(proxy)
                if proxies:
                    return _dedupe(proxies)
    if "proxies:" in body or re.search(r"(?m)^\s*-\s*\{?\s*name\s*:", body):
        proxies = parse_clash_yaml(body)
        if proxies:
            return proxies
    decoded = _try_base64(body)
    lines = (decoded or body).splitlines()
    proxies = []
    for line in lines:
        line = line.strip()
        if not line or "://" not in line:
            continue
        try:
            proxies.append(parse_proxy_uri(line))
        except ProxyPoolError:
            continue  # skip unsupported/malformed entries, keep the rest
    if not proxies:
        raise ProxyPoolError("no parseable proxies in subscription")
    return _dedupe(proxies)


def _dedupe(proxies: list[Proxy]) -> list[Proxy]:
    # Same key later in the list wins: a re-issued entry is a credential
    # rotation for that endpoint, not a duplicate to silently drop.
    seen: dict[str, Proxy] = {}
    for p in proxies:
        seen[p.key] = p
    return list(seen.values())


def _b64_text(body: str) -> Optional[str]:
    """Strict base64/base64url decode to text, or None. No garbage decodes:
    characters outside the alphabet reject instead of being silently skipped."""
    compact = re.sub(r"\s+", "", body).rstrip("=")
    if not compact or not re.fullmatch(r"[A-Za-z0-9+/_\-]+", compact):
        return None
    padded = compact.translate(str.maketrans("-_", "+/"))
    padded += "=" * (-len(padded) % 4)
    try:
        return base64.b64decode(padded, validate=True).decode("utf-8", "strict")
    except (binascii.Error, UnicodeDecodeError, ValueError, TypeError):
        return None


def _try_base64(body: str) -> Optional[str]:
    compact = re.sub(r"\s+", "", body)
    if "://" in compact or len(compact) < 16:
        return None
    return _b64_text(compact)


def _strict_port(value: object) -> Optional[int]:
    """int port or digit-string port; bool/float/other types are rejected."""
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{1,5}", value.strip()):
        return int(value.strip())
    return None


def _urlsplit(uri: str, scheme: str):
    """urlsplit + hostname/port access, with every ValueError (bad port
    99999/abc, broken IPv6, NFKC tricks) converted to ProxyPoolError so one
    bad line never kills a whole subscription."""
    try:
        parts = urlsplit(uri)
        host, port = parts.hostname, parts.port
    except ValueError as exc:
        raise ProxyPoolError(f"malformed {scheme} URI") from exc
    return parts, host, port


