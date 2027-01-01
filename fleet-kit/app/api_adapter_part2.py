def _identity_memories(tenant_id, agent_id, task_id):
    """Shared-active + this agent's own private + this task's
    ephemeral memories. Another agent's private rows never enter
    the packet; pending (unconfirmed) shared rows do not either."""
    now = datetime.now(timezone.utc)
    picked = []
    for row in storage.list_memories(tenant_id):
        if row["status"] == "archived":
            continue
        layer = row["layer"]
        if layer == "shared" and row["status"] != "active":
            continue
        if layer == "private" and row["owner_agent_id"] != agent_id:
            continue
        if layer == "ephemeral" and (
                not task_id or row["task_id"] != task_id):
            continue
        if row.get("valid_until"):
            try:
                until = datetime.fromisoformat(row["valid_until"])
            except ValueError:
                until = None
            if until is not None and until <= now:
                continue
        picked.append(row)
        if len(picked) >= MAX_IDENTITY_MEMORIES:
            break
    return picked


def build_identity_packet(tenant_id, agent_id, task_id=None,
                          extra_context=""):
    """Assemble who this agent is, from Hub records only: memory
    summary, capability table, permissions, task context, memories."""
    agent = _agent_or_404(tenant_id, agent_id)
    adapter = _public_adapter(
        storage.get_agent_adapter(tenant_id, agent_id))
    memories = _identity_memories(tenant_id, agent_id, task_id)
    caps = storage.capability_names_map(tenant_id).get(agent_id, [])
    lines = [
        f"你是 {agent['name']}"
        + (f" ({agent['product']})" if agent.get("product") else "")
        + ", Octopus 舰队成员。你的身份资料存在 Hub 里, "
        "这次执行是 Hub 拉起的实例, 按下面的身份干活。",
    ]
    if agent.get("role"):
        lines.append(f"职责: {agent['role']}")
    if adapter and adapter["instructions"]:
        lines.append("身份说明:\n" + adapter["instructions"])
    if adapter and adapter["memory_summary"]:
        lines.append("记忆摘要:\n" + adapter["memory_summary"])
    if caps:
        lines.append("能力 (静态能力表, 主人维护): " + "、".join(caps))
    if adapter and adapter["permissions"]:
        lines.append("权限边界: " + "、".join(adapter["permissions"]))
    context_parts = []
    if adapter and adapter["task_context"]:
        context_parts.append(adapter["task_context"])
    if task_id:
        task = storage.get_task(task_id)
        if task and task["tenant_id"] == tenant_id:
            title = task.get("title") or ""
            desc = task.get("description") or ""
            context_parts.append(
                f"任务 {task_id}: {title}" + (f"\n{desc}" if desc else ""))
    if extra_context:
        context_parts.append(extra_context)
    if context_parts:
        lines.append("任务上下文:\n" + "\n".join(context_parts))
    if memories:
        lines.append("记忆 (共享层 + 你自己的私人层"
                     + (" + 本任务临时层" if task_id else "") + "):")
        for row in memories:
            lines.append(f"- [{row['layer']}] {row['title']}: "
                         f"{row['content']}")
    try:
        from app import blackboard as _bb
        bb_ctx = _bb.build_blackboard_context(tenant_id, visible_agent_id=agent_id)
        if bb_ctx:
            lines.append(bb_ctx)
    except Exception as exc:
        logger.warning("build_blackboard_context failed for tenant=%s: %s", tenant_id, exc)
    tier = adapter["response_tier"] if adapter else "realtime"
    return {
        "agent_id": agent_id,
        "name": agent["name"],
        "product": agent.get("product") or "",
        "role": agent.get("role") or "",
        "response_tier": tier,
        "response_tier_label": TIER_LABELS[tier],
        "capabilities": caps,
        "permissions": adapter["permissions"] if adapter else [],
        "memory_summary": adapter["memory_summary"] if adapter else "",
        "task_context": "\n".join(context_parts),
        "memory_ids": [r["memory_id"] for r in memories],
        "system_prompt": "\n\n".join(lines),
    }


def get_identity(tenant_id, agent_id):
    """Queryable identity: the stored row plus the assembled packet
    preview (what an API instance would be fed)."""
    adapter = get_adapter(tenant_id, agent_id)
    return {"adapter": adapter,
            "identity_packet": build_identity_packet(tenant_id, agent_id)}


def _public_run(row):
    return {
        "run_id": row["run_id"],
        "agent_id": row["agent_id"],
        "task_id": row["task_id"],
        "response_tier": row["response_tier"],
        "response_tier_label": TIER_LABELS.get(
            row["response_tier"], row["response_tier"]),
        "prompt": row["prompt"],
        "status": row["status"],
        "result": row["result"],
        "error": row["error"],
        "usage": loads_stored_json(row["usage"], {}),
        "cost_entry_id": row["cost_entry_id"],
        "cost_cents": row["cost_cents"],
        "identity_memory_ids": loads_stored_json(
            row["identity_memory_ids"], [], str),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "delivered_at": row["delivered_at"],
        "completed_at": row["completed_at"],
    }


def _ledger(tenant_id, task_id, event_type, agent_id, detail, run_id):
    """Result back into the task ledger chain (step 1). No task, no
    ledger row -- the run record itself is the record then."""
    if not task_id:
        return
    storage.record_ledger(
        tenant_id=tenant_id, task_id=task_id, event_type=event_type,
        actor="hub", recipient=agent_id, detail=detail,
        idempotency_key=f"adapter:{run_id}:{event_type}",
        created_at=_now_iso())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _provider_call(base_url, model, secret, system_prompt, prompt,
                   max_tokens=DEFAULT_MAX_TOKENS):
    """One OpenAI-compatible chat completion. Split out so tests
    substitute a fake transport; the secret only ever rides the
    Authorization header of this one request."""
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    # Call-time revalidation (config-time check is in _check_base_url):
    # a name that resolved public at save time and private now is
    # refused before the key rides anywhere. localhost stays allowed
    # for local models, same caliber as _check_base_url.
    _host = urllib.parse.urlsplit(url).hostname
    check_outbound_url(
        url, purpose="api_adapter",
        allow_private=_host in ("localhost", "127.0.0.1", "::1"))
    payload = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    request = urllib.request.Request(url, data=payload, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", "Bearer " + secret)
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(request, timeout=PROVIDER_TIMEOUT_SECONDS) as resp:
        raw = resp.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
        if len(raw) > MAX_PROVIDER_RESPONSE_BYTES:
            raise ValueError("provider response too large")
        return json.loads(raw.decode("utf-8"))


# Tests replace this; production uses the real provider call.
transport = _provider_call


def _resolve_key(tenant_id, agent_id, adapter):
    """Vault grant or named environment variable. Returns the value
    or None; the value is never logged or returned to callers."""
    if adapter["key_source"] == "env":
        name = adapter["env_var"] or ""
        if not name.startswith(ENV_KEY_PREFIX):
            return None  # legacy rows outside the whitelist: no read
        value = os.environ.get(name, "")
        return value or None
    try:
        return secret_vault.get_for_agent(
            tenant_id, agent_id, adapter["secret_name"], requester_tenant_id=tenant_id) or None
    except secret_vault.VaultError:
        return None


def _fail_run(tenant_id, run, agent_id, task_id, error):
    now = _now_iso()
    updated = storage.update_adapter_run(tenant_id, run["run_id"], {
        "status": "failed", "error": error,
        "updated_at": now, "completed_at": now})
    _ledger(tenant_id, task_id, "adapter_failed", agent_id,
            {"run_id": run["run_id"], "error": error}, run["run_id"])
    return _public_run(updated)


_invoke_locks = {}  # (tenant, agent) -> [lock, refcount]
_invoke_locks_guard = threading.Lock()


def _transport_error(exc):
    """Typed transport mapping only. Shape/content/outbound errors
    are not transport failures and classify unknown."""
    if isinstance(exc, urllib.error.HTTPError):
        return None
    reason = getattr(exc, "reason", None) \
        if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(reason, ConnectionRefusedError):
        return "connect_refused"
    if isinstance(reason, socket.gaierror):
        return "dns"
    if isinstance(reason, ssl.SSLError):
        return "tls"
    if isinstance(reason, (ConnectionResetError,
                           ConnectionAbortedError)):
        return "reset"
    # Any other URLError reason (string/ValueError/unknown type)
    # is not a typed transport failure: unknown, never triggers.
    return None


def _retry_after_seconds(exc):
    """Retry-After header (seconds or HTTP-date), capped in audit.
    Unparseable -> None, never raises."""
    headers = getattr(exc, "headers", None) or getattr(
        exc, "hdrs", None)
    try:
        raw = headers.get("Retry-After") if headers is not None else None
    except Exception:
        return None
    if raw is None:
        return None
    raw = str(raw).strip()
    try:
        return max(0, int(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0, int(
            (when - datetime.now(timezone.utc)).total_seconds()))
    except Exception:
        return None


def _failover_observe(tenant_id, agent_id, adapter, exc):
    """Phase-1 observe (#mbedem): classify only, never switch.
    Default off. Hub storage has no evidence/pool/trial/candidate
    registry yet, so this wiring honestly records classify-only
    (observe_mode=classify_only, no would-be decision/exclusions)
    instead of a stub decision. Failure here never masks the
    original provider error."""
    if os.environ.get("OCTOPUS_FAILOVER_OBSERVE") != "1":
        return
    try:
        status = getattr(exc, "code", None)
        if isinstance(status, bool) or not isinstance(status, int):
            status = None
        body = None
        read = getattr(exc, "read", None)
        if callable(read) and status is not None:
            try:
                body = json.loads(read(65536).decode("utf-8", "replace"))
            except Exception:
                body = None
        canonical = connector_failover.canonical_provider(
            adapter.get("provider") if isinstance(adapter, dict)
            else None)
        signal = connector_failover.classify(
            canonical, status, body,
            transport_error=_transport_error(exc)
            if status is None else None)
        source = {"connection_id": agent_id, "tenant_id": tenant_id,
                  "provider_canonical": canonical}
        decision = {
            "would_switch_to": None, "excluded": None,
            "reason_code": "classify_only_no_evidence_registry",
            "candidate_snapshot_hash": None}
        from app import observability
        observability.record(
            tenant_id, "connector.failover.observe", agent_id,
            connector_failover.audit_detail(
                signal=signal, decision=decision, source=source,
                agent_id=agent_id, attempt_seq=0,
                observe_mode="classify_only",
                backoff_seconds=_retry_after_seconds(exc)
                if signal.get("signal_class") == "rate_limited"
                else None))
    except Exception:
        logger.exception("failover observe failed")


def invoke(tenant_id, agent_id, body, *, idempotency_key=None):
    """Serialize per agent: budget check + provider call + cost
    record are one critical section. Durable job handlers may pass their
    stable job id so a retry can reuse an existing run instead of calling
    the provider again after an already completed side effect."""
    # Audit: the lock dict grew per (tenant, agent) forever. Refcount
    # under the guard; the last user removes the entry, so idle agents
    # leave nothing behind and concurrent users keep the same lock.
    key = (tenant_id, agent_id)
    with _invoke_locks_guard:
        entry = _invoke_locks.get(key)
        if entry is None:
            entry = [threading.Lock(), 0]
            _invoke_locks[key] = entry
        entry[1] += 1
        lock = entry[0]
    try:
        with lock:
            return _invoke_locked(
                tenant_id, agent_id, body, idempotency_key=idempotency_key)
    finally:
        with _invoke_locks_guard:
            entry[1] -= 1
            if entry[1] == 0 and _invoke_locks.get(key) is entry:
                del _invoke_locks[key]


