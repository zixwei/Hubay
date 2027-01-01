
logger = logging.getLogger("agent_fleet_hub.adapter")

TIERS = ("realtime", "near_realtime", "daily")
TIER_ALIASES = {"process": "realtime", "api": "near_realtime",
                "web_daily": "daily", "web": "daily"}
TIER_LABELS = {"realtime": "实时", "near_realtime": "准实时",
               "daily": "日询"}
MAX_PROMPT_CHARS = 20000
MAX_TEXT_CHARS = 8000
MAX_LIST_ITEMS = 32
MAX_ITEM_CHARS = 64
MAX_IDENTITY_MEMORIES = 50
PROVIDER_TIMEOUT_SECONDS = 120
_BATCH_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
# Env-key path is operator-whitelisted by dedicated prefix: a tenant
# admin naming an arbitrary Hub variable (vault master key, database
# credentials) must never get its value sent to a provider address.
ENV_KEY_PREFIX = "OCTOPUS_AGENT_KEY_"
MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_TOKENS = 4096
MAX_MAX_TOKENS = 200000


class AdapterError(ValueError):
    """Refused adapter operation; ``status`` is the HTTP status and
    the message is the user-facing Chinese detail."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def normalize_tier(value):
    tier = TIER_ALIASES.get((value or "").strip().lower(),
                            (value or "").strip().lower())
    return tier


def _clean(value, field, max_chars, required=False):
    if value is not None and not isinstance(value, str):
        raise AdapterError(400, f"{field}格式不对")
    text = (value or "").strip()
    if required and not text:
        raise AdapterError(400, f"{field}不能为空")
    if len(text) > max_chars:
        raise AdapterError(400, f"{field}太长, 最多 {max_chars} 个字符")
    return text


def _clean_list(value, field):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_LIST_ITEMS:
        raise AdapterError(400, f"{field}要是最多 {MAX_LIST_ITEMS} 项的列表")
    out = []
    for item in value:
        text = _clean(item, field, MAX_ITEM_CHARS, required=True)
        if text not in out:
            out.append(text)
    return out


def _clean_cents(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AdapterError(400, f"{field}必须是非负整数 (美分)")
    return value


def _check_base_url(url):
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise AdapterError(400, "接口地址要是 https 地址")
    if parts.scheme == "http" and not local:
        raise AdapterError(400, "接口地址要用 https, 本机地址除外")
    if parts.username or parts.password:
        raise AdapterError(400, "接口地址里不要带账号密码, 密钥放密钥库")
    if not local:
        # SSRF guard: a public https endpoint must not resolve into
        # private/loopback/link-local space. Unresolvable names pass
        # config (the call itself then fails plainly); literal IPs
        # and resolved addresses are checked here.
        host = parts.hostname
        addrs = []
        try:
            addrs = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                addrs = [ipaddress.ip_address(info[4][0])
                         for info in socket.getaddrinfo(
                             host, parts.port or 443,
                             proto=socket.IPPROTO_TCP)]
            except (OSError, ValueError):
                addrs = []
        blocked_nets = [ipaddress.ip_network(n) for n in (
            "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
            "100.64.0.0/10", "169.254.0.0/16", "192.0.0.0/24",
            "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",
            "240.0.0.0/4", "fc00::/7", "fe80::/10")]
        for addr in addrs:
            if (addr.is_loopback or addr.is_link_local
                    or addr.is_multicast or addr.is_unspecified
                    or any(addr in net for net in blocked_nets
                           if addr.version == net.version)):
                raise AdapterError(
                    400, "接口地址不能指向内网/本机地址, "
                         "本机模型请用 localhost")
    return url.rstrip("/")


def _agent_or_404(tenant_id, agent_id):
    agent = storage.get_agent(agent_id, tenant_id)
    if agent is None:
        raise AdapterError(404, "成员不存在或不属于当前租户")
    return agent


def _refuse_native_api_tier(tenant_id, agent_id, tier):
    """最高指令: a native product member (ChatGPT/Codex/Grok/
    Grok Bot/Cursor) is the agent itself, reached through its
    official plugin/connector/MCP/runner channel. It must never be
    re-tiered into a base_url/key/model chat-completions window
    (near_realtime) or a web batch (daily) that answers in its
    name. An API model is a different member: create it separately
    and label it as what it is."""
    if tier == "realtime":
        return
    agent = storage.get_agent(agent_id, tenant_id)
    product = (agent or {}).get("product") or ""
    if native_agents.is_native_product(product):
        label = native_agents.native_label(product)
        raise AdapterError(
            400,
            f"{label} 是本体产品成员, 不能改成准实时(API 模型直调)或"
            f"日询(网页攒批)冒充本体执行。{label} 走官方 "
            "plugin/connector/MCP/runner 通道; 想用 API 模型请另建"
            "一个成员并如实命名, 不要挂在本体产品名下。")


def _missing_config(row):
    """What a near_realtime adapter still needs before it can run.
    Stated plainly everywhere instead of pretending to be ready."""
    if row["response_tier"] != "near_realtime":
        return []
    missing = []
    if not row["model"]:
        missing.append("模型")
    if not row["base_url"]:
        missing.append("接口地址")
    if row["key_source"] == "env":
        if not row["env_var"]:
            missing.append("环境变量名")
    elif not row["secret_name"]:
        missing.append("密钥库密钥名")
    return missing


def _public_adapter(row):
    if row is None:
        return None
    missing = _missing_config(row)
    return {
        "agent_id": row["agent_id"],
        "response_tier": row["response_tier"],
        "response_tier_label": TIER_LABELS[row["response_tier"]],
        "provider": row["provider"],
        "model": row["model"],
        "base_url": row["base_url"],
        # References only -- a key value never enters this row, logs
        # or responses.
        "key_source": row["key_source"],
        "secret_name": row["secret_name"],
        "env_var": row["env_var"],
        # Sole source: capability_table (#171 ruling). The adapter
        # row's own column is legacy storage, never read back.
        "capabilities": storage.capability_names_map(
            row["tenant_id"]).get(row["agent_id"], []),
        "permissions": loads_stored_json(row["permissions"], [], str),
        "instructions": row["instructions"],
        "memory_summary": row["memory_summary"],
        "task_context": row["task_context"],
        "daily_batch_time": row["daily_batch_time"],
        "price_in_cents_per_1k": row["price_in_cents_per_1k"],
        "price_out_cents_per_1k": row["price_out_cents_per_1k"],
        "budget_cap_cents": row["budget_cap_cents"],
        "enabled": bool(row["enabled"]),
        "configured": not missing,
        "missing_config": missing,
        "updated_at": row["updated_at"],
    }


def put_adapter(tenant_id, agent_id, body):
    """Owner-maintained identity + adapter row. Agents never write
    this: capabilities and permissions are not self-reported."""
    _agent_or_404(tenant_id, agent_id)
    if not isinstance(body, dict):
        raise AdapterError(400, "请求格式不对")
    tier = normalize_tier(
        _clean(body.get("response_tier") or body.get("tier"),
               "响应等级", 32)) or "realtime"
    if tier not in TIERS:
        raise AdapterError(
            400, "响应等级只能是 realtime (实时) / near_realtime "
                 "(准实时) / daily (日询)")
    _refuse_native_api_tier(tenant_id, agent_id, tier)
    enabled = body.get("enabled", True)
    if enabled is None:  # bare-row tier switch passes None through
        enabled = True
    if not isinstance(enabled, bool):
        raise AdapterError(400, "enabled 要是 true 或 false")
    key_source = _clean(body.get("key_source"), "密钥来源", 16) or "vault"
    if key_source not in ("vault", "env"):
        raise AdapterError(400, "密钥来源只能是 vault (密钥库) 或 env (环境变量)")
    secret_name = _clean(body.get("secret_name"), "密钥名", 128)
    if secret_name and not secret_vault.valid_secret_name(secret_name):
        raise AdapterError(400, "密钥名格式不对, 请填密钥库里的名字")
    env_var = _clean(body.get("env_var"), "环境变量名", 128)
    if env_var and not _ENV_NAME.match(env_var):
        raise AdapterError(400, "环境变量名格式不对 (大写字母/数字/下划线)")
    if env_var and not env_var.startswith(ENV_KEY_PREFIX):
        raise AdapterError(
            400, f"环境变量密钥只认 {ENV_KEY_PREFIX} 前缀的专用变量, "
                 "其他密钥请放密钥库并授权给这个成员")
    daily = _clean(body.get("daily_batch_time"), "日询时间", 5) or "09:00"
    if not _BATCH_TIME.match(daily):
        raise AdapterError(400, "日询时间要用 HH:MM 格式")
    row = {
        "tenant_id": tenant_id,
        "agent_id": agent_id,
        "response_tier": tier,
        "provider": _clean(body.get("provider"), "服务商", 64),
        "model": _clean(body.get("model"), "模型", 128),
        "base_url": _check_base_url(
            _clean(body.get("base_url"), "接口地址", 500)),
        "key_source": key_source,
        "secret_name": secret_name,
        "env_var": env_var,
        "capabilities": _clean_list(body.get("capabilities"), "能力"),
        "permissions": _clean_list(body.get("permissions"), "权限"),
        "instructions": _clean(
            body.get("instructions"), "身份说明", MAX_TEXT_CHARS),
        "memory_summary": _clean(
            body.get("memory_summary"), "记忆摘要", MAX_TEXT_CHARS),
        "task_context": _clean(
            body.get("task_context"), "任务上下文", MAX_TEXT_CHARS),
        "daily_batch_time": daily,
        "price_in_cents_per_1k": _clean_cents(
            body.get("price_in_cents_per_1k"), "输入单价"),
        "price_out_cents_per_1k": _clean_cents(
            body.get("price_out_cents_per_1k"), "输出单价"),
        "budget_cap_cents": _clean_cents(
            body.get("budget_cap_cents"), "预算封顶"),
        "enabled": enabled,
        "updated_at": _now_iso(),
    }
    saved = storage.upsert_agent_adapter(row)
    if body.get("capabilities") is not None:
        # Write through to the sole source so /capabilities, the
        # identity packet and the dispatch summary agree; an empty
        # list really clears.
        # Preserve level/note for names that already exist; only
        # genuinely new names land as secondary.
        prior = {r["capability"]: (r["level"], r["note"])
                 for r in storage.capability_rows(tenant_id, agent_id)}
        storage.replace_capabilities(
            tenant_id, agent_id,
            [(c, *prior.get(c, ("secondary", "")))
             for c in row["capabilities"]],
            row["updated_at"])
    return _public_adapter(saved)


def validate_tier(tier_value):
    """Tier check alone, so PATCH can validate before writing
    anything (no half-landed profile edits)."""
    tier = normalize_tier(_clean(tier_value, "响应等级", 32))
    if tier not in TIERS:
        raise AdapterError(
            400, "响应等级只能是 realtime (实时) / near_realtime "
                 "(准实时) / daily (日询)")
    return tier


def validate_tier_for_agent(tenant_id, agent_id, tier_value):
    """Tier + native-product check with no writes, so PATCH can
    refuse before the profile half-lands."""
    tier = validate_tier(tier_value)
    _refuse_native_api_tier(tenant_id, agent_id, tier)
    return tier


def set_response_tier(tenant_id, agent_id, tier_value):
    """Agents-page tier switch: change only the tier, keep the rest
    of the identity row (create a bare row when none exists)."""
    _agent_or_404(tenant_id, agent_id)
    tier = normalize_tier(_clean(tier_value, "响应等级", 32))
    if tier not in TIERS:
        raise AdapterError(
            400, "响应等级只能是 realtime (实时) / near_realtime "
                 "(准实时) / daily (日询)")
    existing = _public_adapter(
        storage.get_agent_adapter(tenant_id, agent_id)) or {}
    # No "capabilities" key: tier switch must not rewrite the
    # capability table (level/note/excluded rows are owner data).
    body = {k: existing.get(k) for k in (
        "provider", "model", "base_url", "key_source", "secret_name",
        "env_var", "permissions", "instructions",
        "memory_summary", "task_context", "daily_batch_time",
        "price_in_cents_per_1k", "price_out_cents_per_1k",
        "budget_cap_cents", "enabled")}
    body["response_tier"] = tier
    return put_adapter(tenant_id, agent_id, body)


def get_adapter(tenant_id, agent_id):
    _agent_or_404(tenant_id, agent_id)
    return _public_adapter(storage.get_agent_adapter(tenant_id, agent_id))


def tier_of(tenant_id, agent_id):
    row = storage.get_agent_adapter(tenant_id, agent_id)
    return row["response_tier"] if row else "realtime"


def capability_table(tenant_id):
    """Every member with its response tier and owner-maintained
    capabilities. No adapter row = realtime with no declared
    capabilities, stated plainly."""
    adapters = {r["agent_id"]: r
                for r in storage.list_agent_adapters(tenant_id)}
    caps_map = storage.capability_names_map(tenant_id)
    rows = []
    for agent in storage.list_agents(tenant_id):
        adapter = _public_adapter(adapters.get(agent["agent_id"]))
        caps = caps_map.get(agent["agent_id"], [])
        tier = adapter["response_tier"] if adapter else "realtime"
        rows.append({
            "agent_id": agent["agent_id"],
            "name": agent["name"],
            "product": agent.get("product") or "",
            "role": agent.get("role") or "",
            "status": agent["status"],
            "response_tier": tier,
            "response_tier_label": TIER_LABELS[tier],
            "enabled": adapter["enabled"] if adapter else True,
            "configured": adapter["configured"] if adapter else True,
            "missing_config": adapter["missing_config"] if adapter else [],
            "capabilities": caps,
            "permissions": adapter["permissions"] if adapter else [],
            "provider": adapter["provider"] if adapter else "",
            "model": adapter["model"] if adapter else "",
            "daily_batch_time": (
                adapter["daily_batch_time"] if adapter else None),
            "native_handshake": native_agents.handshake(
                tenant_id, agent["agent_id"], agent.get("product")),
        })
    return {"agents": rows}


