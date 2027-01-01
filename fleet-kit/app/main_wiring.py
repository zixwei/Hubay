app.add_middleware(_SessionCsrfMiddleware)
app.add_middleware(_TenantIsolationMiddleware)
# P7 (#x892lb): old embedded-Hub clients must not sync-write into
# the cloud Hub: a sync write from a too-old client gets 426
# before routing/auth (inside the oauth-headers layer only).
app.add_middleware(thin_client_service.ThinClientGateMiddleware)
# 1a entitlement gate (app/entitlement.py): per-request
# subscription decision, default off until public beta.
app.add_middleware(entitlement_service.EntitlementGateMiddleware)


# P1 #szsi4m: security headers are installed OUTERMOST at the end
# of this module (install_security_headers wraps the whole built
# middleware stack, outside ServerErrorMiddleware) so error
# handlers, static files, API errors and unhandled-500 responses
# all carry them without swallowing downstream exceptions.
# CSP starts report-only; the only switch (OCTOPUS_CSP_MODE)
# toggles CSP mode, core headers stay on.
from app import security_headers as _security_headers

app.add_middleware(_OAuthHeadersMiddleware)
from app.routers import admin as _admin_router
from app.routers import adapters as _adapters_router
from app.routers import csp_report as _csp_report_router
from app.routers.csp_report import _csp_report_store  # noqa: F401  (test import surface, move-only)
from app.routers import dispatch_score as _dispatch_score_router
from app.routers import entitlement as _entitlement_router
from app.routers import inbox as _inbox_router
from app.routers import needs_you as _needs_you_router
from app.routers import plugins as _plugins_router
from app.routers import push_tokens as _push_tokens_router
from app.routers import identity_bindings as _identity_bindings_router
from app.routers import internal as _internal_router
from app.routers import connect_codes as _connect_codes_router
from app.routers import import_package as _import_package_router
from app.routers import approval_grants as _approval_grants_router
from app.routers import agent_secrets as _agent_secrets_router
from app.routers import nexus as _nexus_router
from app.routers import tenants as _tenants_router
from app.routers import events as _events_router
from app.routers import webhooks as _webhooks_router
from app.routers import github as _github_router
from app.routers import billing as _billing_router
from app.routers import workflows as _workflows_router
from app.routers import files as _files_router
from app.routers.files import WebMaterialIn, _file_call, _require_file_project, _visible_file_row  # noqa: F401  (model/helper import surface, move-only)
from app.routers import memories as _memories_router
from app.routers import skills as _skills_router
from app.routers import approvals as _approvals_router
from app.routers import ops as _ops_router
from app.routers.ops import AUDIT_PAGE_MAX  # noqa: F401  (constant import surface, move-only)
from app.denial_flush import _flush_denials, _write_summaries, denial_limiter  # noqa: F401  (shared helper, move-only)
from app.routers import fleet as _fleet_router
from app.routers import group_chats as _group_chats_router
from app.routers.group_chats import GROUP_KEY_PATTERN, GroupChatDeleteIn, GroupChatIn, GroupChatMemberIn, GroupChatRenameIn, GroupCollabAssignmentIn, GroupCollabRunIn, GroupContextOpIn, GroupContextSyncIn, GroupHandoffIn, GroupMessageDeleteIn, GroupMessageEditIn, GroupMessageIn, RoomFinalIn, RoomGoalIn, RoomRelayPolicyIn, _collab_wake, _group_call, _group_mark_row, _group_mark_upsert, _group_marks_table, _group_message_author_only, _group_message_checked, _group_pin_checked, _stored_task_body  # noqa: F401  (model/helper import surface, move-only)
from app.routers import oauth as _oauth_router
from app.routers import auth as _auth_router
from app.routers import deliveries as _deliveries_router
from app.routers.deliveries import ReplyStateIn, _watch_batch, watch_deliveries  # noqa: F401  (model/helper import surface, move-only)
from app.routers import secrets as _secrets_router
from app.routers.secrets import SecretExpiryIn, SecretGrantsIn, SecretIn, SecretRenameIn, _agent_id_list, _is_lead_agent  # noqa: F401  (model/helper import surface, move-only)
from app.routers import agents as _agents_router
from app.dispatch_gates import _assert_member_can_accept, _resolve_wake_level  # noqa: F401  (shared helper, move-only)
from app.routers.agents import AgentIn, AgentOrderIn, AgentProfileIn, ApproveAgentBody, HeartbeatIn, IdentityBindIn, IsolatedWakeIn, SubscriptionIn, SubscriptionRevokeIn, SubscriptionVerifyIn, WakeChannelIn, _admit_denied, _console_envelope, _effective_or_latest_subscription, _wake_channel_auth, _with_response_tier  # noqa: F401  (model/helper import surface, move-only)
from app.task_lookup import _get_task_for_tenant  # noqa: F401  (shared helper, move-only)
from app.rest_burn import _rest_burn  # noqa: F401  (shared helper, move-only)
from app.routers.fleet import ATTEMPT_ID_PATTERN, FLEET_ID_PATTERN, FleetActionCardIn, FleetAmendIn, FleetCategoryIn, FleetClaimIn, FleetCriterionIn, FleetDeliverIn, FleetExecuteIn, FleetFailureIn, FleetHandoffIn, FleetHeartbeatIn, FleetInstructionIn, FleetNonGoalIn, FleetQuestionIn, FleetReasonIn, FleetResolveIn, FleetReviewIn, FleetReviewerIn, FleetSnapshotIn, FleetTaskIn, FleetTransitionIn, _fleet_audit, _fleet_call, _named_call, _require_fleet_agent  # noqa: F401  (model/helper import surface, move-only)
from app.routers.auth import _LOGIN_HEADERS, _login_body, _login_error, _login_owner, _login_session, _mint_session, _session_response  # noqa: F401  (helper import surface, move-only)
from app.routers.approvals import ApprovalDecisionBody, ApprovalRequestBody, _advance_fleet_action_card, _advance_workflow_approval, _decide_approval_route  # noqa: F401  (model/helper import surface, move-only)
from app.routers.oauth import OAuthPasteIn, OAuthSecretRollbackIn, OAuthSecretSwitchIn, OAuthStartIn, _OAUTH_NO_STORE, _oauth_audit_hook, _oauth_http  # noqa: F401  (model/helper import surface, move-only)
from app.routers.skills import AutoSkillIn, SkillInstallIn, _agent_in_tenant_or_404  # noqa: F401  (model/helper import surface, move-only)
from app.routers.workflows import WorkflowRunIn  # noqa: F401  (model import surface, move-only)
from app.routers.billing import CheckoutIn  # noqa: F401  (model import surface, move-only)
from app.routers.github import GithubLockIn, GithubPrLinkIn, _github_call  # noqa: F401  (model/helper import surface, move-only)
from app.routers.webhooks import ALLOWED_JWS_ALGS, JWS_TIME_WINDOW_SECONDS  # noqa: F401  (constant import surface, move-only)
from app.iso_time import _parse_iso_ts  # noqa: F401  (shared helper, move-only)
from app.vault_errors import _VAULT_ERROR_STATUS, _vault_http  # noqa: F401  (shared helper, move-only)
from app.routers.connect_codes import ConnectCodeIn, ConnectRedeemIn  # noqa: F401  (model import surface, move-only)
from app.routers.identity_bindings import ACCOUNT_REF_HASH_PATTERN, _check_identity_ref  # noqa: F401  (shared helper, move-only)
from app.routers import search as _search_router
from app.routers import tenant_key as _tenant_key_router
from app.routers import audit_s3_connectors as _s3c
from app.routers import audit_s3_perms as _s3p
from app.routers import audit_s3_secrets as _s3s
from app.routers import audit_s3_thirdparty as _s3t

app.include_router(_admin_router.router)
app.include_router(_csp_report_router.router)
app.include_router(_inbox_router.router)
app.include_router(_needs_you_router.router)
app.include_router(_dispatch_score_router.router)
app.include_router(_entitlement_router.router)
app.include_router(_identity_bindings_router.router)
app.include_router(_internal_router.router)
app.include_router(_connect_codes_router.router)
app.include_router(_import_package_router.router)
app.include_router(_approval_grants_router.router)
app.include_router(_agent_secrets_router.router)
app.include_router(_nexus_router.router)
app.include_router(_tenants_router.router)
app.include_router(_events_router.router)
app.include_router(_webhooks_router.router)
app.include_router(_github_router.router)
app.include_router(_billing_router.router)
app.include_router(_workflows_router.router)
app.include_router(_files_router.router)
app.include_router(_memories_router.router)
app.include_router(_skills_router.router)
app.include_router(_approvals_router.router)
app.include_router(_ops_router.router)
app.include_router(_fleet_router.router)
app.include_router(_group_chats_router.router)
app.include_router(_oauth_router.router)
app.include_router(_auth_router.router)
app.include_router(_deliveries_router.router)
app.include_router(_secrets_router.router)
app.include_router(_agents_router.router)
app.include_router(_search_router.router)
app.include_router(_tenant_key_router.router)
app.include_router(_adapters_router.router)
app.include_router(_plugins_router.router)
app.include_router(_push_tokens_router.router)
app.include_router(_s3c.router)
app.include_router(_s3p.router)
app.include_router(_s3s.router)
app.include_router(_s3t.router)
logger = logging.getLogger("agent_fleet_hub")

# #yahj8m B1 wiring: JSON log formatter installed (sanitize in
# formatter), alert sender = audit system.notice record + wake
# attempt, background probe loop reports all four checks.
metrics_service.install_json_logging()


def _alert_wake_targets():
    """Real operator wake targets: the configured fleet lead agent
    per tenant (AI_FLEET_FLEET_LEAD_AGENT {tenant: agent_id}).
    No agents live in sys:operator, so waking there was a dead leg
    (always no_channel). Malformed config = no targets, fail
    closed, never a guessed recipient."""
    raw = os.environ.get(fleet_service.LEAD_AGENT_ENV, "")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return []
    if not isinstance(parsed, dict):
        return []
    targets = []
    for tenant_id, agent_id in sorted(parsed.items()):
        if (isinstance(tenant_id, str) and tenant_id.strip()
                and isinstance(agent_id, str) and agent_id.strip()):
            targets.append((tenant_id.strip(),
                            agent_id.strip().lower()))
    return targets


def _alert_sender(rule, severity, detail):
    """Alert exit (design: Hub system.notice + wake). Success =
    system.notice audit record stored AND at least one real lead
    wake queued/coalesced. Audit-only (no_channel / downgraded /
    batched / ignored / no configured lead) is failure: the dedup
    window is not committed and health degrades, never a silent
    audit line nobody is woken by. Per-target outcomes counted."""
    try:
        audit.record("sys:operator", "system.notice", str(rule)[:128],
                     {"severity": str(severity),
                      "detail": metrics_service.sanitize_log_text(detail)})
    except Exception:
        logger.exception("alert system.notice record failed")
        return False
    targets = _alert_wake_targets()
    if not targets:
        metrics_service.REGISTRY.inc(
            "hub_alert_wake_total",
            {"channel": "wake", "result": "fail"})
        logger.warning(
            "alert wake: no fleet lead configured (%s unset/empty)",
            fleet_service.LEAD_AGENT_ENV)
        return False
    woken = False
    for tenant_id, agent_id in targets:
        try:
            result = wake_notify.notify(
                tenant_id, agent_id, "fleet_urgent",
                sender_agent_id="system", level="urgent")
        except Exception:
            logger.exception("alert wake attempt failed")
            result = "ignored"
        ok = result in ("queued", "coalesced")
        woken = woken or ok
        metrics_service.REGISTRY.inc(
            "hub_alert_wake_total",
            {"channel": "wake", "result": "ok" if ok else "fail"})
    return woken


metrics_service.ALERTS.sender = _alert_sender
_AUDIT_CHECKPOINT = {"seq": 0, "hash": None}


def _sync_fleet_metrics():
    """#yahj8m impl C: five protocol metrics, aggregated across
    every tenant board (operator gauge, no identity labels).
    Runs on the probe tick, never on the /ops/metrics path."""
    rows = []
    for tenant_id in db.list_fleet_board_tenants():
        board = fleet_service.read_board(tenant_id)
        for task in board.tasks.values():
            rows.append({
                "status": task.status.value,
                "attempts": [
                    {"started_at": a.started_at,
                     "ended_at": a.ended_at}
                    for a in task.attempts],
                "events": [
                    {"verb": e.verb, "at": e.at}
                    for e in task.events],
            })
    values = metrics_service.compute_fleet_metrics(
        rows, traffic_service.COUNTERS.snapshot())
    metrics_service.sync_fleet_metrics(values)
    return values


def _probe_tick():
    """One probe round (threadpool): db/audit_chain/outbox/sse.
    Failures report down/degraded and fire deduped alerts; a probe
    error is itself a degraded check, never silent ok."""
    probes = metrics_service.PROBES
    # db
    try:
        pool = db.pool_stats()
        down = isinstance(pool, dict) and bool(pool.get("error"))
        probes.report("db", "down" if down else "ok",
                      "pool error" if down else "")
        waiting = pool.get("waiting") if isinstance(pool, dict) else None
        if isinstance(waiting, (int, float)) \
                and not isinstance(waiting, bool):
            metrics_service.REGISTRY.set_gauge(
                "hub_db_pool_waiting", waiting)
    except Exception:
        probes.report("db", "down", "pool_stats failed")
    # audit_chain: incremental verify from kept checkpoint anchor
    try:
        result = audit.verify_chain(
            after_seq=_AUDIT_CHECKPOINT["seq"],
            anchor_hash=_AUDIT_CHECKPOINT["hash"])
        if result.get("ok"):
            _AUDIT_CHECKPOINT["seq"] = result.get("head_seq") or 0
            _AUDIT_CHECKPOINT["hash"] = result.get("head_hash")
            probes.report("audit_chain", "ok")
            metrics_service.REGISTRY.set_gauge(
                "hub_audit_head_seq", _AUDIT_CHECKPOINT["seq"])
            metrics_service.REGISTRY.inc(
                "hub_audit_verify_total", {"result": "ok"})
        else:
            probes.report("audit_chain", "down",
                          "chain verify failed")
            metrics_service.REGISTRY.inc(
                "hub_audit_verify_total", {"result": "fail"})
            metrics_service.ALERTS.fire(
                "audit_chain", "p0", "audit chain verify failed")
    except Exception:
        probes.report("audit_chain", "degraded", "verify error")
        metrics_service.ALERTS.fire(
            "audit_chain", "p1", "audit chain verify error")
    # outbox + sse from forwarder status
    try:
        status = events_service.forwarder_status()
        head = db.get_max_hub_event_seq()
        pending = max(0, (head or 0) - (status.get("last_seen_seq") or 0))
        metrics_service.REGISTRY.set_gauge("hub_outbox_pending", pending)
        metrics_service.REGISTRY.set_gauge(
            "hub_sse_connections", status.get("subscribers") or 0)
        metrics_service.REGISTRY.set_gauge(
            "hub_events_unknown_schema_version_total",
            events_service.unknown_version_skipped_count())
        metrics_service.sync_envelope_counters()
        stale = status.get("last_poll_age_seconds")
        if pending > 1000:
            probes.report("outbox", "degraded",
                          f"backlog {pending} over 1000")
            metrics_service.ALERTS.fire(
                "outbox_backlog", "p1", f"pending={pending}")
        elif stale is not None and stale > 60:
            probes.report("outbox", "degraded", "forwarder stale")
            metrics_service.ALERTS.fire(
                "outbox_stale", "p1", f"stale={int(stale)}s")
        else:
            probes.report("outbox", "ok")
        if status.get("last_error"):
            probes.report("sse", "degraded", "forwarder poll error")
        else:
            probes.report("sse", "ok")
    except Exception:
        probes.report("outbox", "degraded", "probe error")
        probes.report("sse", "degraded", "probe error")
    # fleet five metrics: best-effort, never degrades a probe
    try:
        _sync_fleet_metrics()
    except Exception:
        logger.exception("fleet metrics sync failed")


async def _probe_loop():
    interval = 15.0
    try:
        interval = float(os.environ.get(
            "AI_FLEET_PROBE_INTERVAL_SECONDS", "15"))
    except ValueError:
        interval = 15.0
    while True:
        try:
            await run_in_threadpool(_probe_tick)
        except Exception:
            logger.exception("probe tick failed")
        await asyncio.sleep(max(1.0, interval))


