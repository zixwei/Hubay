def _proxy_from_mapping(m: object) -> Optional[Proxy]:
    """One mapping -> Proxy, or None for a malformed entry. Non-mapping
    entries and wrong-typed core fields (list server, float/bool port,
    non-string name/type) return None; unflattenable nested fields raise
    ProxyPoolError loudly (see _flatten_params)."""
    if not isinstance(m, Mapping):
        return None
    params = _flatten_params(m)  # may raise loudly, by design

    def core(key: str):
        # Exact key wins; case/punctuation variants (Name, userName) are
        # accepted rather than silently dropping the entry.
        if key in m:
            value = m[key]
        else:
            value = next((v for k, v in m.items()
                          if _norm_key(k) == _norm_key(key)), None)
        return None if isinstance(value, Mapping) and not value else value

    name, ptype, server = core("name"), core("type"), core("server")
    if name is not None and not isinstance(name, str):
        return None
    if not isinstance(ptype, str) or not isinstance(server, str):
        return None
    port = _strict_port(core("port"))
    if port is None:
        return None

    def secret(key: str) -> tuple[bool, Optional[str]]:
        value = core(key)
        if value is None or value == "":
            return True, None
        if isinstance(value, str):
            return True, value
        if type(value) is int:  # numeric password in JSON/YAML
            return True, str(value)
        return False, None

    ok_u, username = secret("username")
    ok_p, password = secret("password")
    uuid_raw = core("uuid")
    if not ok_u or not ok_p:
        return None
    if uuid_raw is not None and not isinstance(uuid_raw, str):
        return None
    try:
        return Proxy(
            name=name if isinstance(name, str) else "",
            type=ptype,
            server=server,
            port=port,
            username=username,
            password=password,
            uuid=uuid_raw or None,
            params=params,
        )
    except ProxyPoolError:
        return None


# --------------------------------------------------------------------------
# sing-box config generation (interface only, no bundled binary)
# --------------------------------------------------------------------------

def to_singbox_outbound(proxy: Proxy, tag: Optional[str] = None) -> dict:
    """Map one proxy to a sing-box outbound dict. Contains secrets."""
    if not isinstance(proxy, Proxy):
        raise ProxyPoolError("expected a Proxy")
    if tag is not None and not isinstance(tag, str):
        raise ProxyPoolError("sing-box tag must be a string")
    if tag is not None and tag.strip() in ("direct", "octopus-proxy",
                                            "octopus-proxy-auto"):
        # Reserved generated tags: a caller-supplied "direct" would make
        # selector defaults ambiguous with the bare direct outbound.
        raise ProxyPoolError(f"sing-box tag {tag.strip()!r} is reserved")
    if tag is not None and any(ord(c) < 32 or ord(c) == 127 for c in tag):
        raise ProxyPoolError("sing-box tag contains control characters")
    p = proxy.params
    base: dict = {"tag": (tag or "").strip() or proxy.name,
                  "server": proxy.server, "server_port": proxy.port}
    if proxy.type in ("http", "https"):
        out = {"type": "http", **base}
        if proxy.username:
            out["username"] = proxy.username
        if proxy.password:
            out["password"] = proxy.password
        if proxy.type == "https":
            out["tls"] = {"enabled": True, "server_name": p.get("sni", proxy.server)}
        return out
    if proxy.type == "socks5":
        out = {"type": "socks", **base, "version": "5"}
        if proxy.username:
            out["username"] = proxy.username
        if proxy.password:
            out["password"] = proxy.password
        return out
    if proxy.type == "ss":
        return {"type": "shadowsocks", **base,
                "method": p.get("cipher", "aes-128-gcm"), "password": proxy.password or ""}
    if proxy.type == "vmess":
        out = {"type": "vmess", **base, "uuid": proxy.uuid or "",
               "security": p.get("scy", p.get("cipher", "auto"))}
        _add_tls_transport(out, proxy,
                           tls_default=p.get("tls", "").strip().lower()
                           in ("tls", "true", "1"))
        return out
    if proxy.type == "vless":
        out = {"type": "vless", **base, "uuid": proxy.uuid or ""}
        if p.get("flow"):
            out["flow"] = p["flow"]
        _add_tls_transport(out, proxy, tls_default=p.get("security") in ("tls", "reality")
                           or p.get("tls", "").strip().lower() in ("tls", "true", "1")
                           or bool(p.get("pbk")))
        if p.get("pbk"):  # a reality public key always means reality TLS
            out["tls"]["reality"] = {"enabled": True, "public_key": p["pbk"],
                                     "short_id": p.get("sid", "")}
        return out
    if proxy.type == "trojan":
        out = {"type": "trojan", **base, "password": proxy.password or ""}
        _add_tls_transport(out, proxy, tls_default=True)
        return out
    if proxy.type == "hysteria2":
        out = {"type": "hysteria2", **base, "password": proxy.password or ""}
        if p.get("obfs"):
            out["obfs"] = {"type": p["obfs"], "password": p.get("obfs-password", "")}
        out["tls"] = {"enabled": True, "server_name": p.get("sni", proxy.server),
                      "insecure": _truthy(p.get("insecure"))
                      or _truthy(p.get("skip-cert-verify"))}
        return out
    raise ProxyPoolError(f"cannot export type {proxy.type!r} to sing-box")


def _truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes")


def _add_tls_transport(out: dict, proxy: Proxy, tls_default: bool) -> None:
    p = proxy.params
    if tls_default:
        out["tls"] = {"enabled": True,
                      "server_name": p.get("sni") or p.get("host") or proxy.server,
                      "insecure": _truthy(p.get("insecure"))
                      or _truthy(p.get("skip-cert-verify"))}
    network = (p.get("net") or p.get("network") or p.get("type") or "").strip().lower()
    if network == "ws":
        transport: dict = {"type": "ws", "path": p.get("path") or p.get("ws-path") or "/"}
        host = p.get("host") or p.get("ws-host")
        if host:
            transport["headers"] = {"Host": host}
        out["transport"] = transport
    elif network == "grpc":
        out["transport"] = {"type": "grpc",
                            "service_name": p.get("serviceName")
                            or p.get("grpc-opts-grpc-service-name") or ""}


def to_singbox_config(proxies: Iterable[Proxy], *, selector_tag: str = "octopus-proxy",
                      urltest: bool = True) -> dict:
    """Full sing-box config fragment: outbounds + selector (+ urltest group).

    The user runs their own sing-box binary with this config; Octopus does
    not ship sing-box (GPL-3.0-or-later, see module docstring).

    Generated tags (the selector, its urltest group and ``direct``) are
    reserved: a proxy named e.g. ``direct`` or ``octopus-proxy`` is renamed
    (``direct-2``...) so the selector default can never silently become a
    bare direct connection, and every outbound tag is unique and non-empty.
    """
    if isinstance(proxies, (str, bytes)) or not isinstance(selector_tag, str) \
            or not selector_tag.strip() or selector_tag.strip() == "direct" \
            or any(ord(c) < 32 or ord(c) == 127 for c in selector_tag):
        raise ProxyPoolError("bad sing-box config arguments")
    selector_tag = selector_tag.strip()
    try:
        proxies = list(proxies)
    except TypeError:
        raise ProxyPoolError("proxies must be iterable") from None
    if not proxies or not all(isinstance(p, Proxy) for p in proxies):
        raise ProxyPoolError("no proxies to export")
    reserved = {selector_tag, f"{selector_tag}-auto", "direct",
                "octopus-proxy", "octopus-proxy-auto"}
    used: set[str] = set(reserved)
    tags: list[str] = []
    outbounds: list[dict] = []
    for proxy in proxies:
        base_tag = proxy.name.strip() or f"{proxy.type}-{proxy.server}-{proxy.port}"
        tag, n = base_tag, 2
        while tag in used:
            tag = f"{base_tag}-{n}"
            n += 1
        used.add(tag)
        tags.append(tag)
        outbounds.append(to_singbox_outbound(proxy, tag=tag))
    group_tags = list(tags)
    if urltest and len(tags) > 1:
        outbounds.append({"type": "urltest", "tag": f"{selector_tag}-auto",
                          "outbounds": tags, "url": "https://www.gstatic.com/generate_204",
                          "interval": "3m"})
        group_tags = [f"{selector_tag}-auto", *tags]
    outbounds.append({"type": "selector", "tag": selector_tag,
                      "outbounds": group_tags, "default": group_tags[0]})
    outbounds.append({"type": "direct", "tag": "direct"})
    return {"outbounds": outbounds,
            "route": {"final": selector_tag, "auto_detect_interface": True}}


# --------------------------------------------------------------------------
# Pool: sticky per-account binding, rotation, failover
# --------------------------------------------------------------------------

def tcp_probe(proxy: Proxy, timeout: float = 5.0) -> bool:
    """Best-effort TCP reachability check (does not speak the proxy protocol)."""
    if not isinstance(proxy, Proxy):
        raise ProxyPoolError("expected a Proxy")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or not (0 < timeout < float("inf")):
        raise ProxyPoolError("timeout must be a positive number")
    try:
        with socket.create_connection((proxy.server, proxy.port), timeout=timeout):
            return True
    except OSError:
        return False


class ProxyPool:
    """Thread-safe pool. Each account sticks to one proxy; a new account
    prefers a proxy no other account is bound to (independent egress).
    When every healthy proxy is already bound, acquire() SHARES one (see
    allow_shared=False to refuse sharing instead). Failed proxies cool
    down and are skipped until the cooldown expires.
    """

    def __init__(self, proxies: Iterable[Proxy] = (), *, cooldown: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._proxies: list[Proxy] = []
        self._bindings: dict[str, str] = {}  # account -> proxy key
        self._cooldown_until: dict[str, float] = {}
        self._rr = 0
        if isinstance(cooldown, bool) or not isinstance(cooldown, (int, float)) \
                or not (0 <= cooldown < float("inf")):
            raise ProxyPoolError("cooldown must be a non-negative number")
        if not callable(clock):
            raise ProxyPoolError("clock must be callable")
        self._cooldown = float(cooldown)
        self._clock = clock
        if proxies is None or isinstance(proxies, (str, bytes)):
            raise ProxyPoolError("proxies must be an iterable of Proxy")
        try:
            proxies = list(proxies)
        except TypeError:
            raise ProxyPoolError("proxies must be an iterable of Proxy") from None
        for proxy in proxies:
            self.add(proxy)

    @classmethod
    def from_subscription(cls, text: str, **kw) -> "ProxyPool":
        return cls(parse_subscription(text), **kw)

    @classmethod
    def from_mappings(cls, items: Iterable[Mapping], **kw) -> "ProxyPool":
        """Build from Clash-style mappings. Non-mapping entries and
        wrong-typed entries are skipped; unflattenable nested fields
        raise ProxyPoolError loudly instead of being silently dropped."""
        if isinstance(items, (str, bytes, Mapping)):
            raise ProxyPoolError("items must be an iterable of mappings")
        try:
            items = list(items)
        except TypeError:
            raise ProxyPoolError("items must be an iterable of mappings") from None
        proxies = [_proxy_from_mapping(m) for m in items]
        return cls([p for p in proxies if p is not None], **kw)

    def __len__(self) -> int:
        with self._lock:
            return len(self._proxies)

    def add(self, proxy: Proxy) -> bool:
        """Add a proxy. Same key (type/server/port/name) REPLACES the old
        entry in place, so credential rotation takes effect immediately
        for already-bound accounts and clears its cooldown. Returns True
        if an existing entry was replaced."""
        if not isinstance(proxy, Proxy):
            raise ProxyPoolError("expected a Proxy")
        with self._lock:
            for i, existing in enumerate(self._proxies):
                if existing.key == proxy.key:
                    self._proxies[i] = proxy
                    self._cooldown_until.pop(proxy.key, None)
                    return True
            self._proxies.append(proxy)
            return False

    def remove(self, name: str) -> bool:
        """Remove ALL proxies with this name (names are not unique) and
        drop bindings to them. Returns True if anything was removed."""
        if not isinstance(name, str):
            raise ProxyPoolError("name must be a string")
        with self._lock:
            before = len(self._proxies)
            gone = {p.key for p in self._proxies if p.name == name}
            self._proxies = [p for p in self._proxies if p.name != name]
            self._bindings = {a: k for a, k in self._bindings.items() if k not in gone}
            for key in gone:
                self._cooldown_until.pop(key, None)
            return len(self._proxies) != before

    def _healthy(self, proxy: Proxy, now: float) -> bool:
        return self._cooldown_until.get(proxy.key, 0.0) <= now

    def _pick_locked(self, now: float, prefer_unbound: bool,
                     allow_shared: bool = True) -> Proxy:
        if not self._proxies:
            raise ProxyPoolError("proxy pool is empty")
        bound = set(self._bindings.values())
        n = len(self._proxies)
        order = [self._proxies[(self._rr + i) % n] for i in range(n)]
        healthy = [p for p in order if self._healthy(p, now)]
        if not healthy:
            raise ProxyPoolError("all proxies are in cooldown")
        chosen = healthy[0]
        if prefer_unbound:
            unbound = [p for p in healthy if p.key not in bound]
            if unbound:
                chosen = unbound[0]
            elif not allow_shared:
                raise ProxyPoolError(
                    "all healthy proxies are bound to other accounts "
                    "(pool exhausted; sharing refused)")
            # else: pool exhausted -> share healthy[0], explicitly.
        self._rr = (self._proxies.index(chosen) + 1) % n
        return chosen

    def rotate(self) -> Proxy:
        """Next healthy proxy, round-robin, skipping cooldown."""
        with self._lock:
            return self._pick_locked(self._clock(), prefer_unbound=False)

    def acquire(self, account_id: str, *, allow_shared: bool = True) -> Proxy:
        """Sticky proxy for an account; rebinds (failover) if it cooled down.

        A new account prefers an unbound proxy. If every healthy proxy is
        already bound, the account SHARES one by default; pass
        allow_shared=False to raise ProxyPoolError instead of sharing.
        """
        if not isinstance(account_id, str) or not account_id.strip():
            raise ProxyPoolError("account_id is required")
        with self._lock:
            now = self._clock()
            key = self._bindings.get(account_id)
            if key:
                for p in self._proxies:
                    if p.key == key and self._healthy(p, now):
                        return p
            chosen = self._pick_locked(now, prefer_unbound=True,
                                       allow_shared=allow_shared)
            self._bindings[account_id] = chosen.key
            return chosen

    def release(self, account_id: str) -> None:
        if not isinstance(account_id, str):
            raise ProxyPoolError("account_id must be a string")
        with self._lock:
            self._bindings.pop(account_id, None)

    def report_failure(self, proxy: Proxy) -> None:
        if not isinstance(proxy, Proxy):
            raise ProxyPoolError("expected a Proxy")
        with self._lock:
            self._cooldown_until[proxy.key] = self._clock() + self._cooldown

    def report_success(self, proxy: Proxy) -> None:
        if not isinstance(proxy, Proxy):
            raise ProxyPoolError("expected a Proxy")
        with self._lock:
            self._cooldown_until.pop(proxy.key, None)

    def health_check(self, proxy: Proxy, probe: Callable[[Proxy], bool] = tcp_probe) -> bool:
        """Probe one proxy. A probe that RAISES counts as a failure: the
        proxy cools down (so bound accounts fail over) and False returns;
        the exception never propagates and never leaves a bad proxy bound.
        Only an exact ``True`` return counts as healthy: truthy non-bool
        returns (``"degraded"``, ``1``) are failures, fail closed."""
        if not isinstance(proxy, Proxy):
            raise ProxyPoolError("expected a Proxy")
        if not callable(probe):
            raise ProxyPoolError("probe must be callable")
        try:
            ok = probe(proxy) is True
        except Exception:
            ok = False
        if ok:
            self.report_success(proxy)
        else:
            self.report_failure(proxy)
        return ok

    def snapshot(self) -> dict:
        """Redacted status for logs/UI: no secrets and no account ids.
        Bindings are aggregated to per-proxy account counts."""
        with self._lock:
            now = self._clock()
            counts: dict[str, int] = {}
            for key in self._bindings.values():
                counts[key] = counts.get(key, 0) + 1
            return {
                "proxies": [{"name": p.name, "type": p.type, "server": p.server,
                             "port": p.port, "healthy": self._healthy(p, now),
                             "bound_accounts": counts.get(p.key, 0)}
                            for p in self._proxies],
                "bindings": [{"proxy": p.name, "account_count": counts[p.key]}
                             for p in self._proxies if counts.get(p.key)],
            }

    def singbox_config(self, account_id: Optional[str] = None, *,
                       bind: bool = True) -> dict:
        """sing-box config for one account's proxy, or the whole pool.

        With account_id and bind=True (default) this ACQUIRES, i.e. it
        binds the account if it was not bound yet (side effect). Pass
        bind=False to preview without binding: an existing healthy
        binding is used, otherwise a healthy proxy is picked unbound.
        """
        if account_id is not None:
            if bind:
                return to_singbox_config([self.acquire(account_id)], urltest=False)
            if not isinstance(account_id, str) or not account_id.strip():
                raise ProxyPoolError("account_id is required")
            with self._lock:
                now = self._clock()
                key = self._bindings.get(account_id)
                bound = next((p for p in self._proxies
                              if p.key == key and self._healthy(p, now)), None)
                chosen = bound or self._pick_locked(now, prefer_unbound=True)
            return to_singbox_config([chosen], urltest=False)
        with self._lock:
            proxies = list(self._proxies)
        return to_singbox_config(proxies)
