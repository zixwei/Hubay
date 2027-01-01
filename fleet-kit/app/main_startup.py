_PROBE_TASK = None

from app.cards_runtime import _CARDS_CONFIRM, _CARDS_HEALTH  # noqa: F401  (shared singleton, move-only)


def _migrate_old_kid_secrets():
    """Key-per-tenant migration entry (production wiring): at Hub
    startup, re-encrypt every old-kid secret row onto its tenant
    key and log the full-table old-kid count before/after plus
    failed tenant/name (never values). A vault failure must not
    take startup down; rows stay dual-readable and the next start
    (or POST /secrets/rotate) retries."""
    try:
        result = vault_service.reencrypt_old_kids()
    except Exception:
        logger.exception(
            "secret vault old-kid migration failed at startup; "
            "rows remain dual-readable, will retry next start")
        return None
    if result["old_kid_before"] or result["failed"]:
        logger.info(
            "secret vault old-kid migration: before=%d after=%d "
            "tenants=%s failed=%s",
            result["old_kid_before"], result["old_kid_after"],
            result["tenants"], result["failed"])
    return result


@app.on_event("startup")
def startup():
    # Refuse to start on a malformed key configuration (e.g. a tenant id that
    # collides with a reserved system actor, or a weak/reused operator key).
    problems = identity.validate_key_config()
    if problems:
        raise RuntimeError("invalid key configuration: " + "; ".join(problems))
    db.init_db()
    _migrate_old_kid_secrets()
    with db.connect() as _conn:
        thin_client_service.ensure_tables(_conn)
    # Internal-messaging approval backlog void (owner 2026-12-19:
    # internal communication never needs approval). Rows requested
    # before the exemption are stale; deny them in bulk so the
    # approvals page does not carry thousands of dead items.
    try:
        _voided = approvals_service.void_pending_internal_messaging()
    except Exception:
        # Cleanup must never take Hub startup down (wuse M1, PR #354);
        # the backlog simply stays pending for the next start.
        logger.exception(
            "internal-messaging approval void failed at startup")
        _voided = 0
    if _voided:
        logger.info("voided %d stale internal-messaging approvals",
                    _voided)
    # P2: persistent job queue worker (adapter auto-wake etc.);
    # recovers expired leases from before a restart/release.
    from app import job_runner as _job_runner

    adapter_service.register_job_handlers()
    from app import codex_runner as _codex_runner

    _codex_runner.register_job_handlers()
    from app import vendor_runners as _vendor_runners

    _vendor_runners.register_job_handlers()
    _job_runner.start()
    # #c98gun: log (never refuse) Active members without a valid
    # subscription. The periodic review is NOT started here -- no running
    # event loop in this sync hook (D1); see _start_subscription_review.
    subscriptions.warn_active_agents_without_subscription()
    # #yrqyzz Stage 1 (Hub side): hub_events retention is 7 days (design
    # §1.4); sweep once at startup, same cadence the rest of the schema
    # bootstraps at. Only deletes outbox rows -- messages/audit untouched.
    db.purge_hub_events_older_than(days=7)
    # #k0v13z: dispatch keys share the 7-day window (design §2.4); only
    # key rows are deleted, never tasks.
    db.purge_task_dispatch_keys_older_than(days=7)
    # NOTE (D1): the in-process forwarder is NOT started here. This sync
    # hook runs in a threadpool thread with no running event loop, so
    # create_task() here could never execute (the task was never
    # awaited and live push was dead). It is started by the async
    # _start_event_forwarder handler below, which runs in the loop.


_FORWARDER_TASK: asyncio.Task | None = None


@app.on_event("startup")
async def _raise_threadpool_limit():
    """Sync endpoints share anyio's threadpool (default 40 tokens).
    Fleet polling saturates it: /health alone took 7.7s queued behind
    sync handlers while pool connections sat idle (2026-12-19).
    Raise to AI_FLEET_THREADPOOL_TOKENS (default 128), capped at the
    DB pool borrow capacity (size + queue_max): sync handlers borrow
    pool connections, so tokens above capacity convert graceful
    threadpool queueing into PoolExhausted under burst (#337 B2)."""
    import os as _os

    import anyio

    try:
        requested = int(_os.environ.get("AI_FLEET_THREADPOOL_TOKENS", "128"))
    except ValueError:
        requested = 128
    tokens = _db_pool.clamp_threadpool_tokens(requested)
    anyio.to_thread.current_default_thread_limiter().total_tokens = tokens


@app.on_event("startup")
async def _start_event_forwarder():
    """Start (or restart) the single in-process hub_events forwarder.

    Runs in the event loop, so asyncio.create_task() actually schedules
    the loop (D1). Restart-on-startup keeps the tail cursor fresh: a
    forwarder started against an earlier database (e.g. a previous
    TestClient portal's tmp DB) tails a seq cursor the current database
    will never reach, so the old task is cancelled first. In production
    (one uvicorn worker, one startup) this is just a plain start.
    """
    global _FORWARDER_TASK
    if _FORWARDER_TASK is not None and not _FORWARDER_TASK.done():
        _FORWARDER_TASK.cancel()
    _FORWARDER_TASK = asyncio.create_task(events_service.forwarder_loop())


_REVIEW_TASK: asyncio.Task | None = None


@app.on_event("startup")
async def _start_subscription_review():
    """#c98gun D5: start (or restart) the subscription review loop. Same
    shape as _start_event_forwarder: runs in the event loop so
    create_task() actually schedules it; a task left over from an earlier
    startup (e.g. a previous TestClient portal) is cancelled first. The
    loop reviews once immediately, then every
    AI_FLEET_SUBSCRIPTION_REVIEW_INTERVAL_HOURS."""
    global _REVIEW_TASK
    if _REVIEW_TASK is not None and not _REVIEW_TASK.done():
        _REVIEW_TASK.cancel()
    _REVIEW_TASK = asyncio.create_task(subscriptions.review_loop())


_ENTITLEMENT_SYNC_TASK: asyncio.Task | None = None


@app.on_event("startup")
async def _start_entitlement_sync():
    """1b: Neon->Hub entitlement pull every minute + daily reconcile.
    Idle when Neon is unconfigured (local records only). Same restart
    shape as _start_subscription_review."""
    global _ENTITLEMENT_SYNC_TASK
    if _ENTITLEMENT_SYNC_TASK is not None and not _ENTITLEMENT_SYNC_TASK.done():
        _ENTITLEMENT_SYNC_TASK.cancel()
    _ENTITLEMENT_SYNC_TASK = asyncio.create_task(
        entitlement_service.sync_loop())


_FLEET_SWEEP_TASK: asyncio.Task | None = None


@app.on_event("startup")
async def _start_fleet_sweep():
    """P0 fleet: start (or restart) the no-AI sweep loop (lease expiry ->
    holder lost + task back to open; due defaults of reversible questions;
    lost action-card decisions). Same shape as _start_event_forwarder. It
    only runs inside the Hub process; no external scheduler is configured."""
    global _FLEET_SWEEP_TASK
    if _FLEET_SWEEP_TASK is not None and not _FLEET_SWEEP_TASK.done():
        _FLEET_SWEEP_TASK.cancel()
    _FLEET_SWEEP_TASK = asyncio.create_task(fleet_service.sweep_loop())


_CARDS_CONFIRM_TASK: asyncio.Task | None = None


@app.on_event("startup")
async def _start_cards_confirm():
    """#dr55ju: 4h reminders / 24h timeout tick loop, same restart
    shape as _start_fleet_sweep. Interval via
    AI_FLEET_CARDS_CONFIRM_INTERVAL_SECONDS (300s default)."""
    global _CARDS_CONFIRM_TASK
    if _CARDS_CONFIRM_TASK is not None and not _CARDS_CONFIRM_TASK.done():
        _CARDS_CONFIRM_TASK.cancel()
    _CARDS_CONFIRM_TASK = asyncio.create_task(_CARDS_CONFIRM.confirm_loop())


@app.on_event("startup")
async def _start_probes():
    """#yahj8m B1: background probe loop (same restart shape)."""
    global _PROBE_TASK
    if _PROBE_TASK is not None and not _PROBE_TASK.done():
        _PROBE_TASK.cancel()
    _PROBE_TASK = asyncio.create_task(_probe_loop())


_OAUTH_REFRESH_TASK: asyncio.Task | None = None


async def _oauth_refresh_loop():
    """B-WIRE: Hub-side pre-renewal scheduler. refresh_due is
    sync (transport), so it runs in a thread; failures surface
    in its result list, never crash the loop."""
    import os as _os
    interval = float(_os.environ.get(
        "OAUTH_REFRESH_DUE_INTERVAL_SECONDS", "300"))
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(
                oauth_service.refresh_due,
                audit_hook=_oauth_audit_hook("oauth.refresh"),
                replay_audit_hook=_oauth_audit_hook(
                    "oauth.refresh_replay_revoked"))
        except Exception:
            pass  # next tick retries; bindings keep their status


@app.on_event("startup")
async def _start_oauth_refresh():
    global _OAUTH_REFRESH_TASK
    if _OAUTH_REFRESH_TASK is not None \
            and not _OAUTH_REFRESH_TASK.done():
        _OAUTH_REFRESH_TASK.cancel()
    _OAUTH_REFRESH_TASK = asyncio.create_task(_oauth_refresh_loop())


@app.on_event("shutdown")
def shutdown():
    # Close the current denial window so its counts reach the audit log.
    _flush_denials(force=True)


# T09 / whitepaper §8.3 "security anomalies": requests our code refuses are
# audited. Only fastapi.HTTPException raised by this app counts; Starlette's
# own 404/405 for unknown routes are not recorded (scanner noise). 429 is the
# brute-force backoff (app/identity/attempts.py); like every denial it goes
# through denial_limiter, so a guessing flood cannot grow the log either.
