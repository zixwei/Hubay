def _invoke_locked(tenant_id, agent_id, body, *, idempotency_key=None):
    """Owner-only (an API run spends the owner's money).

    near_realtime: synchronous, identity-fed, cost measured, result
    to the ledger. daily: batched for the digest, honestly not
    realtime. realtime: refused -- that agent is woken by push."""
    _agent_or_404(tenant_id, agent_id)
    if not isinstance(body, dict):
        raise AdapterError(400, "请求格式不对")
    prompt = _clean(body.get("prompt"), "任务内容", MAX_PROMPT_CHARS,
                    required=True)
    task_id = _clean(body.get("task_id"), "task_id", 128) or None
    if task_id:
        task = storage.get_task(task_id)
        if task is None or task["tenant_id"] != tenant_id:
            raise AdapterError(404, "任务不存在或不属于当前租户")
    extra = _clean(body.get("context"), "任务上下文", MAX_PROMPT_CHARS)
    max_tokens = body.get("max_tokens", DEFAULT_MAX_TOKENS)
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) \
            or not 1 <= max_tokens <= MAX_MAX_TOKENS:
        raise AdapterError(
            400, f"max_tokens 要是 1 到 {MAX_MAX_TOKENS} 的整数")

    # A durable job retry reuses one stable adapter run. Return an existing
    # run before any provider call; terminal replies/cost rows already use
    # this run_id as their idempotency key. Nonterminal rows are also not
    # re-executed: a crash in the provider-call window needs reconciliation,
    # not an unbounded risk of duplicate spend.
    if idempotency_key is not None:
        key = str(idempotency_key).strip()
        if not key or len(key) > 256:
            raise AdapterError(400, "invalid idempotency key")
        run_id = str(uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"octopus-adapter-job:{tenant_id}:{key}"))
        existing_run = storage.get_adapter_run(tenant_id, run_id)
        if existing_run is not None:
            if (existing_run["agent_id"] != agent_id
                    or existing_run.get("task_id") != task_id
                    or existing_run.get("prompt") != prompt):
                raise AdapterError(409, "idempotency key reused for another run")
            return _public_run(existing_run)
    else:
        run_id = str(uuid.uuid4())

    adapter = _public_adapter(
        storage.get_agent_adapter(tenant_id, agent_id))
    if adapter is None:
        raise AdapterError(
            409, "这个成员还没配身份/响应等级, 先在 Agents 页给它定级")
    # Legacy rows written before the native guard: refuse here too,
    # so an old near_realtime/daily row can never answer in a native
    # product's name.
    _agent = storage.get_agent(agent_id, tenant_id) or {}
    if native_agents.is_native_product(_agent.get("product") or ""):
        label = native_agents.native_label(_agent.get("product"))
        raise AdapterError(
            409,
            f"{label} 是本体产品成员, API 适配器不代它执行。"
            "走官方 plugin/connector/MCP/runner 通道; "
            "API 模型请另建成员。")
    if not adapter["enabled"]:
        raise AdapterError(409, "这个成员的适配器已停用")
    if adapter["response_tier"] == "realtime":
        raise AdapterError(
            409, "这个成员是实时档, 有自己的进程, 走推送唤醒, "
                 "不走 API 适配器")
    packet = build_identity_packet(tenant_id, agent_id, task_id, extra)
    now = _now_iso()
    run = storage.insert_adapter_run({
        "run_id": run_id,
        "tenant_id": tenant_id,
        "agent_id": agent_id,
        "task_id": task_id,
        "response_tier": adapter["response_tier"],
        "prompt": prompt,
        "status": "batched" if adapter["response_tier"] == "daily"
                  else "running",
        "identity_memory_ids": packet["memory_ids"],
        "created_at": now,
        "updated_at": now,
    })
    if adapter["response_tier"] == "daily":
        _ledger(tenant_id, task_id, "adapter_batched", agent_id,
                {"run_id": run["run_id"],
                 "daily_batch_time": adapter["daily_batch_time"]},
                run["run_id"])
        out = _public_run(run)
        out["note"] = (
            f"日询档成员攒批处理, 每天 {adapter['daily_batch_time']} "
            "(UTC) 到点或手动一次性领取, 不是实时")
        out["identity_packet"] = packet
        return out
    if adapter["missing_config"]:
        return _fail_run(
            tenant_id, run, agent_id, task_id,
            "未配置: 缺" + "、".join(adapter["missing_config"])
            + ", 配好前不冒充这个成员执行")
    secret = _resolve_key(tenant_id, agent_id, adapter)
    if not secret:
        where = (f"环境变量 {adapter['env_var']}"
                 if adapter["key_source"] == "env"
                 else f"密钥库里授权给这个成员的 {adapter['secret_name']}")
        return _fail_run(
            tenant_id, run, agent_id, task_id,
            f"未配置密钥: {where} 没有值, 配好前不冒充这个成员执行")
    _ledger(tenant_id, task_id, "adapter_started", agent_id,
            {"run_id": run["run_id"], "model": adapter["model"],
             "provider": adapter["provider"]}, run["run_id"])
    try:
        reply = transport(adapter["base_url"], adapter["model"], secret,
                          packet["system_prompt"], prompt,
                          max_tokens=max_tokens)
        content = reply["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty content")
        usage = reply.get("usage") if isinstance(reply, dict) else None
    except Exception as exc:  # provider/network/shape: honest failure
        _failover_observe(tenant_id, agent_id, adapter, exc)
        detail = f"{type(exc).__name__}: {exc}"
        # Redact before truncating: a secret straddling the cut
        # would otherwise leave a readable prefix behind.
        if secret:
            detail = detail.replace(secret, "***")
        detail = detail[:300]
        return _fail_run(tenant_id, run, agent_id, task_id,
                         "API 调用失败: " + detail)
    usage = usage if isinstance(usage, dict) else {}
    now = _now_iso()
    run = storage.update_adapter_run(tenant_id, run["run_id"], {
        "status": "completed",
        "result": content,
        "usage": usage,
        "cost_entry_id": None,
        "cost_cents": 0,
        "updated_at": now, "completed_at": now,
    })
    _ledger(tenant_id, task_id, "adapter_completed", agent_id,
            {"run_id": run["run_id"], "model": adapter["model"],
             "tokens_in": usage.get("prompt_tokens"),
             "tokens_out": usage.get("completion_tokens"),
             "result_preview": content[:500]}, run["run_id"])
    return _public_run(run)


def list_runs(tenant_id, agent_id=None, status=None):
    return {"runs": [_public_run(r) for r in storage.list_adapter_runs(
        tenant_id, agent_id=agent_id, status=status)]}


def get_run(tenant_id, run_id):
    row = storage.get_adapter_run(tenant_id, run_id)
    if row is None:
        raise AdapterError(404, "运行记录不存在或不属于当前租户")
    return _public_run(row)


def digest(tenant_id, agent_id, now=None):
    """The batched digest for a daily-tier (web) agent: identity
    packet + one summary of every batched invocation, ready to paste
    into the web session. ``due`` says whether the daily time (UTC)
    has arrived; claiming is collect_digest, manual any time."""
    _agent_or_404(tenant_id, agent_id)
    adapter = _public_adapter(
        storage.get_agent_adapter(tenant_id, agent_id))
    runs = storage.list_adapter_runs(
        tenant_id, agent_id=agent_id, status="batched", limit=500)
    truncated = len(runs) >= 500
    runs.reverse()  # oldest first: the order they were queued
    public_runs = [_public_run(r) for r in runs]
    batch_time = adapter["daily_batch_time"] if adapter else None
    now_dt = now or datetime.now(timezone.utc)
    # Date-aware due: yesterday's batch is due this morning even
    # before today's batch time; only same-day batches wait.
    due = False
    if batch_time and public_runs:
        oldest = public_runs[0]["created_at"][:10]
        due = (oldest < now_dt.strftime("%Y-%m-%d")
               or now_dt.strftime("%H:%M") >= batch_time)
    elif batch_time:
        due = now_dt.strftime("%H:%M") >= batch_time
    summary_lines = [
        f"日询攒批摘要: {len(public_runs)} 条待处理"
        + (f", 每天 {batch_time} (UTC) 投递" if batch_time else "")
        + ("; 已到点" if due else "; 未到点, 可手动领取"),
    ]
    for i, r in enumerate(public_runs, 1):
        first = r["prompt"].strip().splitlines()[0][:120]
        summary_lines.append(
            f"{i}. [{r['created_at']}] {first} (run {r['run_id']})")
    return {
        "agent_id": agent_id,
        "response_tier": adapter["response_tier"] if adapter else "realtime",
        "response_tier_label": TIER_LABELS[
            adapter["response_tier"] if adapter else "realtime"],
        "daily_batch_time": batch_time,
        "due": due,
        "summary": "\n".join(summary_lines),
        "identity_packet": build_identity_packet(tenant_id, agent_id),
        "batched": public_runs,
        "truncated": truncated,
        "note": "日询档攒批, 不是实时; 领取后逐条回填结果",
    }


def collect_digest(tenant_id, agent_id):
    """Claim the batch once: batched -> delivered. A second claim
    returns empty, never the same batch twice."""
    _agent_or_404(tenant_id, agent_id)
    now = _now_iso()
    collected = []
    while True:  # claim until empty: no silent 100-row truncation
        rows = storage.list_adapter_runs(
            tenant_id, agent_id=agent_id, status="batched", limit=500)
        if not rows:
            break
        progressed = False
        for row in rows:
            updated = storage.claim_adapter_run(
                tenant_id, row["run_id"], now)
            if updated is not None:
                progressed = True
                collected.append(_public_run(updated))
                _ledger(tenant_id, row["task_id"], "adapter_delivered",
                        agent_id, {"run_id": row["run_id"]}, row["run_id"])
        if not progressed:
            break
    return {"agent_id": agent_id, "collected": collected,
            "claimed": len(collected)}


def submit_result(tenant_id, run_id, body):
    row = storage.get_adapter_run(tenant_id, run_id)
    if row is None:
        raise AdapterError(404, "运行记录不存在或不属于当前租户")
    if row["status"] not in ("batched", "delivered"):
        raise AdapterError(409, "这条运行已经有结果了")
    if not isinstance(body, dict):
        raise AdapterError(400, "请求格式不对")
    result = _clean(body.get("result"), "结果", MAX_PROMPT_CHARS * 2,
                    required=True)
    now = _now_iso()
    if row["status"] == "batched":
        # Direct submit without collect still records delivery.
        _ledger(tenant_id, row["task_id"], "adapter_delivered",
                row["agent_id"], {"run_id": run_id}, run_id)
    updated = storage.complete_adapter_run(tenant_id, run_id, result, now)
    if updated is None:
        raise AdapterError(409, "这条运行已经有结果了")
    _ledger(tenant_id, row["task_id"], "adapter_completed",
            row["agent_id"],
            {"run_id": run_id, "via": "daily_batch",
             "result_preview": result[:500]}, run_id)
    return _public_run(updated)


# --- Event-driven auto-wake for near_realtime adapters ---------------------

_auto_wake_lock = threading.Lock()
_inflight_auto_wakes: set[tuple[str, str, str]] = set()


def _auto_wake_enabled() -> bool:
    raw = os.environ.get("AI_FLEET_ADAPTER_AUTO_WAKE", "0").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _post_adapter_reply(tenant_id, agent_id, task_id, text,
                        sender_agent_id=None, run_id=None):
    """Write a completed near_realtime adapter output back onto the task
    as a normal agent reply so single-chat and group-chat timelines show
    it immediately."""
    if not task_id or not text:
        return None
    task = storage.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        return None
    recipient_id = sender_agent_id if (
        sender_agent_id and sender_agent_id != agent_id
        and storage.get_agent(sender_agent_id, tenant_id=tenant_id)
    ) else None
    if not recipient_id:
        prior = sorted(bus.list_for_task(task_id), key=lambda m: m["created_at"])
        recipient_id = next(
            (m["sender_agent_id"] for m in reversed(prior)
             if m["sender_agent_id"] != agent_id
             and storage.get_agent(m["sender_agent_id"], tenant_id=tenant_id)),
            None,
        )
    if not recipient_id:
        if storage.get_agent("console", tenant_id=tenant_id):
            recipient_id = "console"
        else:
            recipient_id = agent_id
    return bus.send(
        tenant_id=tenant_id,
        sender_agent_id=agent_id,
        recipient_agent_id=recipient_id,
        task_id=task_id,
        event_type="reply",
        payload={"text": text},
        client_idempotency_key=f"adapter-reply:{run_id or uuid.uuid4().hex}",
        trace_id=task.get("trace_id"),
    )


def maybe_auto_invoke(
    tenant_id,
    agent_id,
    *,
    reason,
    prompt,
    task_id=None,
    sender_agent_id=None,
    context="",
    level="normal",
    sync=False,
):
    """Event entry point for official product runners and API auto-wake.

    An explicitly configured Codex-product agent is handled first by the
    official SDK/app-server runner (app.codex_runner); an explicitly
    configured Grok/Cursor agent by its official vendor runner
    (app.vendor_runners). Neither is also run through a chat-completions
    adapter. Otherwise this fires only for a configured near_realtime
    API model member. No path polls an inbox.
    """
    try:
        from app import codex_runner

        configured = codex_runner.is_configured_agent(tenant_id, agent_id)
    except Exception:
        # Fail closed: if Codex configuration cannot be determined, do
        # not impersonate the agent through a chat-completions adapter.
        logger.warning("codex runner configuration check failed", exc_info=True)
        return True
    if configured:
        # A configured Codex-product agent must not fall through to a
        # chat-completions adapter on duplicate events or enqueue errors.
        try:
            codex_runner.maybe_enqueue(
                tenant_id, agent_id, reason=reason, prompt=prompt,
                task_id=task_id, sender_agent_id=sender_agent_id,
                context=context, level=level,
            )
        except Exception:
            logger.warning("codex runner enqueue failed", exc_info=True)
        return True
    try:
        from app import vendor_runners

        vendor = vendor_runners.configured_vendor(tenant_id, agent_id)
    except Exception:
        # Fail closed only when a vendor runner is switched on: if its
        # configuration cannot be determined, do not impersonate the
        # agent through a chat-completions adapter.
        logger.warning("vendor runner configuration check failed",
                       exc_info=True)
        try:
            from app import vendor_runners as _vr

            if _vr.any_runner_enabled():
                return True
        except Exception:
            return True
        vendor = None
    if vendor:
        try:
            vendor_runners.maybe_enqueue(
                vendor, tenant_id, agent_id, reason=reason, prompt=prompt,
                task_id=task_id, sender_agent_id=sender_agent_id,
                context=context, level=level,
            )
        except Exception:
            logger.warning("%s runner enqueue failed", vendor,
                           exc_info=True)
        return True
    # Native product not handled by an official runner above
    # (ChatGPT/Grok Bot have no Hub wake path; Codex/Grok/Cursor
    # runners are explicit opt-in): never fall through to a
    # chat-completions adapter answering in the product's name.
    # Return True (handled) so callers do not retry another path;
    # the task stays visibly unexecuted until the product session
    # calls in or a runner is configured -- honest, not faked.
    _agent = storage.get_agent(agent_id, tenant_id) or {}
    if native_agents.is_native_product(_agent.get("product") or ""):
        logger.info(
            "native product agent %s not runner-configured; "
            "refusing API-adapter impersonation", agent_id)
        return True
    if not _auto_wake_enabled():
        return False
    if level == "notice":
        return False
    if sender_agent_id and sender_agent_id == agent_id:
        return False
    allowed_reasons = ["task_assigned", "group_mention", "message",
                       "group_collab"]
    if os.environ.get("AI_FLEET_AUTO_WAKE_UNMENTIONED", "0").strip().lower() in ("1", "true", "yes", "on"):
        allowed_reasons.append("group_message")
    if reason not in allowed_reasons:
        return False
    prompt_text = (prompt or "").strip()
    if not prompt_text:
        return False
    row = storage.get_agent_adapter(tenant_id, agent_id)
    if row is None or not row["enabled"] or row["response_tier"] != "near_realtime":
        return False
    adapter = _public_adapter(row)
    if adapter["missing_config"]:
        return False
    if not _resolve_key(tenant_id, agent_id, adapter):
        return False
    dedup_key = (tenant_id, agent_id, task_id or f"reason:{reason}")
    with _auto_wake_lock:
        if dedup_key in _inflight_auto_wakes:
            return False
        _inflight_auto_wakes.add(dedup_key)

    def _run():
        try:
            body = {
                "prompt": prompt_text[:MAX_PROMPT_CHARS],
                "task_id": task_id,
                "context": (context or "")[:MAX_TEXT_CHARS],
            }
            run = invoke(tenant_id, agent_id, body)
            if run.get("status") == "completed" and run.get("result") and task_id:
                _post_adapter_reply(
                    tenant_id, agent_id, task_id, run["result"],
                    sender_agent_id=sender_agent_id, run_id=run.get("run_id"),
                )
        except Exception as exc:  # never crash caller or background thread
            logger.warning(
                "auto_invoke failed tenant=%s agent=%s task=%s: %s",
                tenant_id, agent_id, task_id, exc,
            )
        finally:
            with _auto_wake_lock:
                _inflight_auto_wakes.discard(dedup_key)

    if sync:
        _run()
        return True
    # P2: durable queue instead of a fire-and-forget thread, so a Hub
    # restart/release does not lose the wake. The in-memory dedup set
    # above stays as the fast path; the queue's active-dedup index is
    # the durable one. Fall back to the legacy thread if the queue is
    # disabled or enqueue fails -- never drop the wake silently.
    try:
        from app import job_runner
        from app.storage import job_queue

        if job_runner.enabled():
            job_id = job_queue.enqueue(
                "adapter_auto_wake",
                {"tenant_id": tenant_id, "agent_id": agent_id,
                 "prompt": prompt_text, "task_id": task_id,
                 "sender_agent_id": sender_agent_id,
                 "context": context},
                dedup_key=f"adapter-wake:{tenant_id}:{agent_id}:"
                          f"{task_id or reason}")
            if job_id is None:
                with _auto_wake_lock:
                    _inflight_auto_wakes.discard(dedup_key)
                return False
            job_runner.start()
            with _auto_wake_lock:
                _inflight_auto_wakes.discard(dedup_key)
            return True
    except Exception as exc:
        logger.warning("job queue enqueue failed, thread fallback: %s", exc)
    t = threading.Thread(
        target=_run,
        name=f"adapter-wake-{agent_id}",
        daemon=True,
    )
    t.start()
    return True


def _auto_wake_job(payload):
    """job_runner handler for kind=adapter_auto_wake (P2). Raises on
    failure so the queue retries with backoff."""
    tenant_id = payload["tenant_id"]
    agent_id = payload["agent_id"]
    task_id = payload.get("task_id")
    body = {
        "prompt": (payload.get("prompt") or "")[:MAX_PROMPT_CHARS],
        "task_id": task_id,
        "context": (payload.get("context") or "")[:MAX_TEXT_CHARS],
    }
    run = invoke(
        tenant_id, agent_id, body,
        idempotency_key=payload.get("_octopus_job_id"),
    )
    if run.get("status") == "completed" and run.get("result") and task_id:
        _post_adapter_reply(
            tenant_id, agent_id, task_id, run["result"],
            sender_agent_id=payload.get("sender_agent_id"),
            run_id=run.get("run_id"),
        )
    elif run.get("status") not in ("completed", "batched"):
        raise RuntimeError(
            f"adapter run {run.get('run_id')} status={run.get('status')} "
            f"error={run.get('error')}")


def register_job_handlers():
    from app import job_runner

    job_runner.register("adapter_auto_wake", _auto_wake_job)
