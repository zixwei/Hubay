"""Octopus Hub - Core API (modular monolith, Stage 0 deliverable #1).

Endpoints (all except /health require X-API-Key; /ops/* take the operator key):
  POST /agents              register an agent (manual registration, Pending)
  GET  /agents              list agents
  POST /agents/{id}/approve approve an agent (Pending -> Active; requires card + valid subscription + owner confirmation agent.admit)
  POST /agents/{id}/suspend suspend an agent
  POST /agents/{id}/disconnect owner disconnects a connected agent
                            (keys revoked, offline now, audited; re-approval
                            required before a fresh code can reconnect)
  POST /agents/{id}/connect/cancel owner cancels a Pending connection
                            (old codes/pending admission invalidated, profile
                            reset to Unconnected; Active is refused)
  POST /agents/{id}/subscription        attach/update a subscription declaration (tenant admin)
  POST /agents/{id}/subscription/verify verify a subscription declaration (tenant admin)
  POST /agents/{id}/subscription/revoke revoke a subscription; suspends the member if Active
  GET  /agents/{id}/subscription        read a member's subscription status (tenant admin or self)
  POST /agents/{id}/identity            bind the app owner's login identity (vendor + SHA-256 of
                                        the account id) to the member's effective subscription (tenant admin)
  GET  /agents/{id}/identity            read the member's identity binding (tenant admin or self)
  POST /agents/{id}/identity/release    release the member's identity binding (tenant admin)
  GET  /agents/{id}/wake       read the member's wake channel (tenant admin or self;
                               secret never returned, email_delivery honest)
  PUT  /agents/{id}/wake       register/update wake email and/or webhook (tenant
                               admin or self; null clears a field)
  GET  /push/status            push plugin state (default off, mock sender)
  GET  /crash/status           crash owner gate crash_plugin_enabled (default off)
  POST /push/devices           register/refresh own device push token
                               (no-op while push_plugin_enabled is off;
                               token never echoed)
  GET  /push/devices           list own push devices (metadata only)
  DELETE /push/devices/{id}    unregister own push device
  GET  /identity/bindings               one login identity's bindings in force in this tenant (tenant admin)
  POST /tasks               create a task for an Active agent (agent keys:
                            same-tenant dispatch by default, #qsbm6z;
                            can_dispatch switch + rate/depth caps)
  POST /tasks/{id}/return   assignee returns a dispatched task with a reason
  GET  /tasks               list tasks
  GET  /tasks/{id}          get task status
  PATCH /tasks/{id}         edit title/body, non-terminal only
                            (owner or creator; body appends task.body)
  POST /tasks/{id}/reassign move a non-terminal task to another
                            Active agent (owner or creator; completed
                            tasks use relay)
  GET  /search?q=&types=&limit=
                            global search: tasks (title + body), task
                            messages, group-chat messages and shared
                            files by name (type=file); tenant key sees
                            its tenant, an agent key only tasks it
                            participates in and group chats it is a
                            member of (files mirror GET /files);
                            limit is per type
  POST /tasks/{id}/status   move a task (submitted->working->completed/failed/cancelled;
                            agent keys: assignee, or creator for cancel; 409 on a lost race)
  POST /tasks/{id}/session/started  #y8q360 §7.3: session start derives working (idempotent)
  POST /tasks/{id}/session/ended    #y8q360 §7.3: session end derives completed/failed/
                            cancelled; a normal end records the last message as the report
  POST /tasks/{id}/messages send a message (idempotent on idempotency_key)
  POST /tasks/{id}/messages/{message_id}/receipt
       recipient confirms delivery (formal T01 acceptance; idempotent)
  GET  /tasks/{id}/messages list messages for a task (each carries its receipt, if any)
  GET  /tasks/{id}/correlation T09: messages/receipts/status vs. audit entries
  GET  /capabilities        static capability table + response tier
                            (realtime/near_realtime/daily) per member
  GET  /agents/{id}/hub-identity
                            identity stored in the Hub (memory summary,
                            capabilities, permissions, task context) +
                            assembled identity packet preview
  PUT  /agents/{id}/adapter tenant sets identity/adapter config; key is
                            a vault reference or env var name, never a value
  POST /agents/{id}/invoke  tenant: near_realtime = Hub calls the
                            OpenAI-compatible API as that agent (identity
                            packet fed in, hub_measured cost, result to
                            the task ledger, budget cap stops); daily =
                            batched digest; realtime = refused (push)
  GET  /agents/{id}/digest  daily-tier batched summary + due flag
  POST /agents/{id}/digest/collect
                            claim the batch once (batched -> delivered)
  GET  /adapter/runs        adapter run records (filter agent_id/status)
  POST /adapter/runs/{id}/result
                            post a daily-batch result back per run
  POST /tasks/{task_id}/artifacts
       T14: create an artifact (content-type / task_id / total size fixed)
  POST /tasks/{task_id}/artifacts/{artifact_id}/chunks
       T14: upload one chunk (index from 0 sequential, sha256 + size +
       lastChunk; bytes as base64 "data")
  POST /tasks/{task_id}/artifacts/{artifact_id}/complete
       T14: finalize (COMPLETED only after final chunk + integrity pass)
  GET  /a2a/agents?capability=  internal discovery (tenant scoped,
       merged Agent Card verification state)
  POST /a2a/dispatch        internal dispatch (thin wrapper, same
       gates as POST /tasks)
  GET  /a2a/tasks/{id}/result  internal result (latest task.result)
  POST /a2a/push/{task_id}
       T11: accept an A2A TaskPushNotificationConfig push (auth is the
       per-task config's Authorization scheme, 202 accepted; no JWS)
  POST /webhooks/platform
       T12: platform webhook, body is a JWS compact string (alg allowlist
       exactly [ES256, EdDSA], kid required, ±300s window, event id in
       X-Fleet-Event-Id covered by signature; first 202, replay 200)
  POST /agents/{id}/card
       T13: submit an agent card (detached JWS RFC 7797 over canonical
       JSON; VERIFIED / UNVERIFIED / INVALID; only VERIFIED -> Active)
  GET  /agents/{id}/card/verification
       T13: read the card's verification state
  POST /tasks/{task_id}/approvals
       T15: sandbox approval — policy decision for one operation
       (fs only /workspace/<task_id>, network deny-by-default,
       env never visible, subprocess only allowlisted, resource
       limits owner-set; every denial audited; no runner is not
       a safety pass, default is deny)
  GET  /audit               append-only audit log (hash-chained)
  GET  /audit/verify        tenant admin: is the whole audit chain intact ({"ok"} only)
  GET  /ops/audit/verify    operator: full / incremental verification with checkpoint
  GET  /ops/audit           operator: audit log across tenants (actor filter)
  GET  /health              health check (no auth)
  GET  /workflows           workflow: built-in + this tenant user templates
  GET  /workflows/{id}      workflow v0.1: one template
  POST /workflows/{id}/runs workflow v0.1: start a run (tenant admin; idempotent
                            on client_idempotency_key); step 1 is dispatched via
                            the normal task path with group_id = run id
  GET  /workflow-runs       workflow v0.1: this tenant's runs with per-step state
  GET  /workflow-runs/{id}  workflow v0.1: one run (404 cross-tenant)
  POST /workflow-runs/{id}/reconcile
                            workflow v0.1: re-drive a run (tenant admin;
                            idempotent, never dispatches a step twice)
  POST /group-chats          group chat v0.1: create (tenant admin, or an agent
                            key -- the creator joins automatically; idempotent
                            on client_idempotency_key; members = Active agents)
  GET  /group-chats          group chat v0.1: this tenant's chats (pinned first;
                            an agent key sees only chats it is a member of)
  GET  /group-chats/{id}     group chat v0.1: one chat (404 deleted / cross-tenant
                            / agent key not a member)
  POST /group-chats/{id}/rename | /pin | /unpin   (tenant admin only)
  POST /group-chats/{id}/members              add a member (max 8, tenant only)
  POST /group-chats/{id}/members/{agent_id}/remove  remove (never the last one)
  POST /group-chats/{id}/delete               soft delete (cancel_open_tasks=false)
  POST /group-chats/{id}/messages             fan a message out as ordinary tasks
                            (tenant, or a member agent -- never to the sender)
  GET  /group-chats/{id}/timeline?limit=      merged timeline (default 100, max 500)
  GET  /group-chats/{id}/files                COMPLETED artifacts of the chat's tasks
  GET  /files               shared file library: this tenant's files +
                            usage + limits (tenant key or agent key)
  POST /files?name=<name>   upload one file (raw body; <=25 MiB, type
                            allowlist, tenant quota 500 MiB / 1000 files;
                            over-limit refusals are Chinese, 400/409/413)
  GET  /files/{id}          one file's metadata (404 cross-tenant)
  GET  /files/{id}/download download by id (attachment, nosniff)
  DELETE /files/{id}        delete metadata + bytes (404 cross-tenant)
  PATCH /files/{id}         rename display metadata {name}
                            (404 cross-tenant / non-member project)
  PATCH /blackboard/{id}    edit consensus post title/content/kind
                            (owner or author; 404 cross-tenant)
  DELETE /blackboard/{id}   delete consensus post (owner or author)
  GET  /memories            shared memory library (docs/shared-memory.md):
                            shared layer for the whole tenant, private
                            layer owner-only (default), ephemeral per task;
                            expired marked + sorted last
  POST /memories            write one memory (signed, source + verified_at;
                            every agent shared-layer write -> pending queue
                            until the tenant confirms; secrets refused)
  POST /memories/import   bulk import items/markdown (idempotent by
                            memory_id, falling back to layer+title)
  GET  /memories/export   export visible memories as items + markdown
  GET|PATCH|DELETE /memories/{id}  read / edit (author or tenant) / delete
  POST /memories/{id}/confirm   tenant confirms a pending shared write
                            (idempotent on an already-active entry)
  POST /memories/{id}/reject    tenant rejects a pending shared write
                            (edit restores pre-submit state; create ->
                            status rejected; idempotent)
  POST /memories/{id}/undo      undo latest effective write in chain
                            order (optional {op_id} must name it, else
                            409); tenant any, agent own writes only
  GET  /memories/{id}/ops       write journal trace (tenant/author only,
                            snapshots stripped, never content)
  POST /memories/{id}/archive   archive one ephemeral entry
  POST /memories/archive-task   archive/destroy a task's ephemeral context
  GET  /memories/{id}/revisions version history; POST .../rollback restores
  POST /group-chats/{id}/handoffs             owner-started handoff (relay rules)
  GET  /group-chats/{id}/shared-context       versioned shared context (tenant/member)
  POST /group-chats/{id}/shared-context/ops   append/clear op (idempotency key +
                                              expected_version optimistic lock; 409 stale)
  POST /group-chats/{id}/shared-context/sync  fingerprint incremental sync:
                                              known {entry_id: sha256} -> delta
                                              entries + removed ids; malformed /
                                              stale / ACL-changed cache state
                                              falls back to full sync
  POST /group-chats/{id}/collab-runs          collaboration run: parallel | review
                                              (executors + lead reviewer closes) |
                                              relay (A2A chain) | commander (six-field
                                              card assignments + commander closes) |
                                              review_flow (draft/review/finalize gate);
                                              idempotent on key
  GET  /group-chats/{id}/collab-runs          runs (reconcile-on-read progression)
  GET  /group-chats/{id}/collab-runs/{run_id} one run (reconciles; dispatches due steps)
  POST /group-chats/{id}/collab-runs/{run_id}/advance  explicit reconcile (idempotent)
  GET  /needs-you            owner attention queue: pending approvals >
                             failed deliveries > unacked room finals >
                             unread, plus working-now open tasks (tenant)
  POST /group-chats/{id}/goal  room goal strip text (tenant/member)
  GET  /group-chats/{id}/room-strip  goal + final + relay policy +
                             member states + artifacts gallery
  POST /group-chats/{id}/final  seal [FINAL] consensus (idempotent;
                             different text while sealed is 409)
  GET  /group-chats/{id}/final | /final/export  sealed final / Markdown
  POST /group-chats/{id}/final/ack | /final/unseal  owner ack / unseal
  POST /group-chats/{id}/relay-policy  round cap + stop switch (tenant)
  POST /group-chats/{id}/collab-runs/{run_id}/stop  one-click stop:
                             run stopped, pending steps cancelled, room
                             relay policy stopped (tenant)
  POST /deliveries/{id}/resend  idempotent resend of a failed delivery
                             (tenant; acked/pending are no-ops); every
                             delivery row carries send_state
                             sending|accepted|failed
  GET  /fleet/board          P0 fleet (octopus.fleet): tasks + leases + snapshots,
                            heartbeat table, questions, action cards, in-review list
  POST /fleet/tasks          add a P0 task (tenant admin, or an agent key
                            dispatching a card; optional hub_task_id link)
  POST /fleet/tasks/{id}/claim       claim (agent key; lease 60 min default, max 4 h)
  POST /fleet/heartbeat              heartbeat (agent key; renews the lease it holds)
  POST /fleet/attempts/{id}/release | /deliver | /snapshot | /failure | /fail
  POST /fleet/tasks/{id}/review      accept / return (dispatcher/reviewer only)
  POST /fleet/tasks/{id}/reviewer    落 reviewer (tenant/dispatcher/lead; in_review only)
  POST /fleet/tasks/{id}/complete    验收完成 = review accept (same guard)
  POST /fleet/tasks/{id}/handoff     交接 -> pending_handoff 待接手 (snapshot required)
  POST /fleet/tasks/{id}/transition  validated move: suspended/void/open (挂起/作废/恢复)
  POST /fleet/tasks/{id}/return-expired  租约过期退回待领 (attempt record kept)
  POST /fleet/questions              raise a Q (blocked handling: split, move on)
  POST /fleet/questions/{id}/resolve answer a Q (only the principal it names)
  POST /fleet/action-cards           propose an action card -> an approval
                                     (decided via /approvals/{id}/approve|deny)
  POST /fleet/action-cards/{id}/execute  one-use guard before the action
  GET  /fleet/wakes                  an agent's own fleet.wake rows (five wake reasons only)
  POST /fleet/sweep                  run the no-AI lease/default sweep now (tenant admin)
  GET  /tasks/{id}/ledger            one task ledger chain: dispatched -> claimed ->
                                     delivered -> accepted/rework + ack/retry rows
  GET  /fleet/tasks/{id}/ledger      same chain for a P0 fleet task
  GET  /tasks/{id}/timeline          dispatch timeline: ledger + ACK +
                                     fleet lease/attempts + heartbeat +
                                     audit/cost summaries (Buildathon)
  GET  /fleet/tasks/{id}/timeline    same read model for a fleet task
  GET  /tasks/{id}/audit-page        result + audit page: result events,
                                     attempts, deliveries, chain status,
                                     cost tiers, event export, Nexus proof
  GET  /fleet/tasks/{id}/audit-page  same read model for a fleet task
  GET  /nexus/status                 Nexus proof plug-in status (no secrets)
  POST /nexus/proof                  connected agent registers a Nexus
                                     proof record (restricted fields,
                                     never a key/response body; idempotent)
  GET  /deliveries/mine              my pending deliveries to ACK (agent key)
  GET  /deliveries/watch?wait=&since= long-poll: hang until my next pending
                                     deliveries land (urgent/normal merged,
                                     notice never pushed) or wait times out
                                     empty; replaces high-frequency inbox
                                     polling. Levels: urgent wakes now,
                                     normal batches to heartbeat/watch,
                                     notice is ledger-only
  POST /deliveries/{id}/ack          ACK a delivery (agent key, idempotent)
  POST /deliveries/retry-due         retry due un-ACKed deliveries now (tenant admin)
  POST /secrets                      secret vault (docs/secret-vault.md): create/replace,
                                     optional validity_days starts the expiry timer
                                     a secret (tenant admin; sensitive values write-only,
                                     never returned; optional agent_ids replaces grants;
                                     keep_sensitive_fields=true carries stored sensitive
                                     fields over a structured update left blank, #r9bsit)
  GET  /secrets                      list secret names + grants + expiry countdown
                                     (tenant admin, no values)
  GET  /secrets/expiry/reminders     claim due pre-expiry reminders (7d/3d/1d,
                                     each at most once per expiry; tenant admin)
  GET  /secrets/{name}               redacted detail (tenant admin): allowlisted
                                     non-sensitive fields of a structured value only,
                                     password/unknown fields never echoed (#r9bsit)
  DELETE /secrets/{name}             delete a secret and its grants (tenant admin)
  PUT  /secrets/{name}/grants        replace which agents may read it (tenant admin)
  POST /secrets/rotate               re-encrypt all secrets under the current master
                                     key (tenant admin; master-key rotation)
  GET  /tenants/me/export            full export of own tenant (tenant admin;
                                     secrets metadata only, manifest sha256)
  DELETE /tenants/me                 delete own tenant (tenant admin; explicit
                                     confirmation; receipt discloses retention)
  GET  /agent/secrets                names granted to the calling agent (agent key)
  GET  /agent/secrets/{name}         read one granted secret (agent key; 403 when not
                                     granted or nonexistent; audited by name only)

  POST /webhooks/github     P3 GitHub webhook (HMAC X-Hub-Signature-256,
                            env secret; pull_request/issue_comment/
                            check_run -> group timeline + task ledger,
                            CI failure @responsible, merged PR closes
                            linked in-review fleet task; idempotent)
  POST /github/locks        register repo+branch+paths edit lock
                            (conflicts warned, never blocking)
  GET  /github/locks        live locks (optional ?repo=)
  POST /github/locks/{id}/release  release own lock (tenant: any)
  POST /github/pr-links     link PR -> fleet task / responsible agent

Run:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
import asyncio
import hashlib
import json
import logging
import os
import math
import random
import re
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, JSONResponse,
                               PlainTextResponse, StreamingResponse)
from pydantic import BaseModel, Field, StrictBool, StrictInt, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match

from app import config, dispatch_auto
from app import identity
from app.identity import (
    UNAUTHENTICATED_ACTOR,
    require_agent_auth,
    require_api_key,
    require_operator_auth,
    require_task_auth,
    require_tenant_auth,
)
from app import a2a_push
from app import agent_card
from app import artifacts as artifact_service
from app import sandbox as sandbox_service
from app import jws as jws_lib
from app import observability as audit
from app.observability.denials import DenialLimiter  # noqa: F401  (import surface, move-only)
from app import registry
from app import approvals as approvals_service
from app import mcp_policy
from app import policy_gate
from app.messaging import loads_stored_json
from app.messaging.envelope_schema import EnvelopeError
from app.messaging.bus import bus
from app import orchestration
from app import traffic as traffic_service
from app.observability import metrics as metrics_service
from app import storage as db
from app import events as events_service
from app import outbox as outbox_service
from app import subscriptions
from app import billing as billing_service
from app import entitlement as entitlement_service
from app import workflows as workflow_service
from app import group_chats as group_chat_service
from app import group_collab as group_collab_service
from app import room_ops as room_ops_service
from app import fleet as fleet_service
from app import cards_wiring
from app import ledger as ledger_service
from app import timeline as timeline_service
from app import audit_page as audit_page_service
from app import nexus_proof as nexus_service
from app import shared_files as shared_file_service
from app import secret_vault as vault_service
from app import oauth_hub as oauth_service
from app import search as search_service
from app import memory_store as memory_service
from app import api_adapter as adapter_service
from app import auto_skill
from app import skillpedia as skillpedia_service
from app import skill_installs as skill_install_service
from app import github_link as github_service
from app import wake_notify
from app import thin_client as thin_client_service
from app import delivery_wake
from app import tenant_isolation
from app.storage import pool as _db_pool
from octopus.fleet import FleetError  # importable via app._p0_path (imported by app.fleet)
from octopus.fleet.constants import RESERVED_AGENT_IDS

app = FastAPI(title="Octopus Hub", version="1.0.0-fleet-kit")


def _route_template_label(request):
    """Route template (e.g. /deliveries/{delivery_id}/ack) for hold
    attribution, resolved by matching the app route table ourselves:
    middleware runs before routing, so scope["route"] is always None
    here and falling back to the raw path leaked raw ids into
    /health and grew hold stats per id (B1, 2026-12-19). Unmatched
    paths get one fixed label, never the raw path."""
    # FastAPI >= 0.163 keeps included routers lazy (_IncludedRouter
    # wrappers in app.routes): recurse into original_router.routes
    # applying the include prefix, same walk as
    # app.route_inventory.collect_routes, or moved routes label
    # "(unmatched)".
    def _search(routes, prefix, scope):
        partial = None
        for route in routes:
            if type(route).__name__ == "_IncludedRouter":
                ctx = route.include_context
                child_prefix = prefix + (ctx.prefix or "")
                child_scope = scope
                if ctx.prefix and scope.get("path", "").startswith(ctx.prefix):
                    child_scope = dict(scope)
                    child_scope["path"] = (
                        scope["path"][len(ctx.prefix):] or "/")
                full, child_partial = _search(
                    route.original_router.routes, child_prefix, child_scope)
                if full:
                    return full, partial
                if partial is None:
                    partial = child_partial
                continue
            try:
                match, _child = route.matches(scope)
            except Exception:
                continue
            if match == Match.FULL:
                return prefix + (getattr(route, "path", None)
                                 or "(unmatched)"), partial
            if match == Match.PARTIAL and partial is None:
                # Path matched, method did not (405): template still
                # identifies the route family without leaking ids.
                partial = prefix + (getattr(route, "path", None) or "")
        return None, partial

    full, partial = _search(request.app.routes, "", request.scope)
    return full or partial or "(unmatched)"


@app.middleware("http")
async def _tag_db_route(request, call_next):
    # Borrow hold-time attribution (pool.hold_stats): which route
    # keeps pool connections longest. Path template, never raw ids.
    label = _route_template_label(request)
    token = _db_pool.set_route(f"{request.method} {label}")
    try:
        return await call_next(request)
    finally:
        _db_pool.reset_route(token)

# 远程 Hub 经 Funnel/隧道中继, 大响应中途被掐截断的概率随字节数
# 上升 (2026-12-15 实测: 9KB inbox 截断率最高, 2B 响应从不截断)。
# 响应 gzip 后小一个量级, 截断概率大降。客户端不带 Accept-Encoding
# 时不压 (urllib 脚本不受影响); SSE 流永不压缩, 免得被缓冲。
from starlette.middleware.gzip import GZipMiddleware as _GZipMiddleware


class _HubGZipMiddleware(_GZipMiddleware):
    async def __call__(self, scope, receive, send):
        if scope.get("path", "").endswith("/events/stream"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


# Traffic (ETag/304, polling rate limit, counters) sits INSIDE
# gzip: it must see the identity body; gzip stays outermost so
# 304 empty bodies never gain Content-Encoding (#jty691 D1/D4).
app.add_middleware(traffic_service.TrafficMiddleware)
app.add_middleware(metrics_service.MetricsMiddleware,
                   route_template=traffic_service.route_template)
app.add_middleware(_HubGZipMiddleware, minimum_size=256)
# Request context outermost: request_id/traceparent contextvars
# cover every inner middleware/handler log line (design 3.2/3.3).
app.add_middleware(metrics_service.RequestContextMiddleware)


# These routes mint or authorize credentials. Emergency stop denies them
# based on their side effect, regardless of whether the caller is anonymous,
# tenant, operator, or agent. OAuth revocation remains available for response.
_EMERGENCY_STOP_CREDENTIAL_MINTS = frozenset({
    ("POST", "/connect-codes"),
    ("POST", "/connect/redeem"),
    ("POST", "/oauth/register"),
    ("POST", "/oauth/authorize"),
    ("POST", "/oauth/token"),
    # P2 (#q4hrx1): session creation/exchange are credential mints (M-2 set).
    ("POST", "/auth/session"),
    ("POST", "/auth/session/exchange"),
    ("POST", "/auth/session/rotate"),
    # Login identity (C1-C8): challenge/start/callback/exchange/
    # approve are credential mints; pending list stays readable.
    ("POST", "/auth/login/challenge"),
    ("POST", "/auth/login/exchange"),
    ("POST", "/auth/login/approve"),
})


class _EmergencyStopMiddleware:
    """Emergency stop on REST and MCP surfaces.

    It denies every non-read MCP tool and every agent-credential REST
    write. Credential minting/authorization endpoints are denied by
    side effect regardless of caller type; reads, credential revocation,
    and other tenant/operator recovery actions remain available. /mcp is
    excluded here because its policy gate handles every caller.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        method = (scope.get("method") or "").upper()
        path = (scope.get("path") or "/").rstrip("/") or "/"
        if (scope.get("type") == "http" and method == "GET"
                and ((path.startswith("/oauth/")
                      and path.endswith("/callback"))
                     or (path.startswith("/auth/login/")
                         and path.endswith("/callback")))
                and mcp_policy.emergency_stop_active()):
            # Callback mints a binding; deny before the handler so
            # the one-time state is not consumed. Disconnect
            # (DELETE binding) stays available for response.
            response = JSONResponse(
                {"detail": "emergency_stop",
                 "error": "policy_denied", "tier": mcp_policy.DENY,
                 "reason": "emergency_stop"},
                status_code=403,
                headers={"Cache-Control": "no-store",
                         "Referrer-Policy": "no-referrer"})
            await response(scope, receive, send)
            return
        if (scope.get("type") == "http"
                and method not in ("GET", "HEAD", "OPTIONS")
                and path != "/mcp"
                and mcp_policy.emergency_stop_active()):
            if (method, path) in _EMERGENCY_STOP_CREDENTIAL_MINTS or (
                    method == "POST" and path.startswith("/oauth/")
                    and path.rsplit("/", 1)[-1] in (
                        "start", "paste-token", "refresh")) or (
                    method == "POST" and path.startswith("/auth/login/")
                    and path.endswith("/start")):
                response = JSONResponse(
                    {"detail": "emergency_stop",
                     "error": "policy_denied", "tier": mcp_policy.DENY,
                     "reason": "emergency_stop"},
                    status_code=403)
                await response(scope, receive, send)
                return
            headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                       for k, v in scope.get("headers") or []}
            key = headers.get("x-api-key")
            if not key:
                hdr = headers.get("authorization") or ""
                if hdr.lower().startswith("bearer "):
                    candidate = hdr[7:].strip()
                    if candidate and not candidate.startswith("oct_at_"):
                        key = candidate
            auth = None
            if key:
                try:
                    auth = identity.require_api_key(
                        Request(scope), x_api_key=key)
                except Exception:
                    auth = None  # route auth will refuse it properly
            if auth and auth.get("auth_kind") == "agent":
                try:
                    audit.record(auth["tenant_id"], "mcp.policy.deny",
                                 scope.get("path") or "", {
                                     "tool": scope.get("path"),
                                     "tier": mcp_policy.DENY,
                                     "reason": "emergency_stop",
                                     "principal": {
                                         "kind": "agent",
                                         "agent_id": auth.get("agent_id")},
                                 })
                except Exception:
                    pass
                response = JSONResponse(
                    {"detail": "emergency_stop",
                     "error": "policy_denied", "tier": mcp_policy.DENY,
                     "reason": "emergency_stop"},
                    status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(_EmergencyStopMiddleware)


class _SessionCsrfMiddleware:
    """P2 (#q4hrx1): cookie writes need the CSRF triple; mixed
    cookie+key credentials are refused, never guessed. Key-only
    (agent/tenant API) writes are not browser writes and skip CSRF.
    Login/exchange bootstrap: Origin/Host + custom header required."""

    _BOOTSTRAP = frozenset({("POST", "/auth/session"),
                            ("POST", "/auth/session/exchange")})

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        from app import browser_sessions as _bs

        method = (scope.get("method") or "").upper()
        path = (scope.get("path") or "/").rstrip("/") or "/"
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers") or []}
        # Single normalization pipeline (#381 B-CSRF-DESYNC): parse the
        # raw cookie header(s) once, store in scope; routes/identity
        # read only scope. Ambiguous shapes are refused everywhere.
        cookie, ambiguous = _bs.parse_session_cookie(scope.get("headers"))
        scope["octopus_session_cookie"] = (cookie, ambiguous)
        cookie = cookie or ""
        has_key = bool(headers.get("x-api-key")) or (
            (headers.get("authorization") or "").lower().startswith("bearer "))

        async def deny(detail):
            resp = JSONResponse({"detail": detail}, status_code=403)
            await resp(scope, receive, send)

        # P1 (#szsi4m): CSP reports are public observation only (see
        # tenant_isolation allowlist); a session cookie riding along
        # must not 403 the browser's report. Exact route only.
        if (method, path) == ("POST", "/csp-report"):
            await self.app(scope, receive, send)
            return
        if ambiguous:
            await deny("ambiguous_credentials")
            return
        if cookie and any(path == p or path.startswith(p + "/")
                          for p in _bs.COOKIE_FORBIDDEN_PREFIXES):
            resp = JSONResponse(
                {"detail": "session cookie not accepted here"},
                status_code=401)
            await resp(scope, receive, send)
            return

        if cookie and has_key and (method, path) not in self._BOOTSTRAP:
            await deny("mixed_credentials")
            return
        if method in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        if (method, path) in self._BOOTSTRAP:
            if not headers.get(_bs.CSRF_HEADER) or not _bs.check_origin_host(headers):
                await deny("csrf_check_failed")
                return
            await self.app(scope, receive, send)
            return
        if cookie and not has_key:
            sess = _bs.validate_session(cookie, touch=False)
            if sess is None:
                await self.app(scope, receive, send)  # route auth 401s
                return
            if not _bs.check_csrf(headers, sess):
                await deny("csrf_check_failed")
                return
        await self.app(scope, receive, send)


class _TenantIsolationMiddleware:
    """#a132nv: tenant identity comes only from the authenticated
    principal. A tenant_id query parameter is rejected on every route
    (design default-reject, exception list empty; the budgets tenant
    is a path segment checked against auth with a unified 404).
    Also enforces the per-endpoint kill switch
    (OCTOPUS_DISABLED_ROUTES) so one leaking endpoint can be closed
    without stopping the Hub."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            from urllib.parse import parse_qs

            query = parse_qs(
                scope.get("query_string", b"").decode("latin-1"),
                keep_blank_values=True)
            if any(key.casefold() == "tenant_id" for key in query):
                response = JSONResponse(
                    {"detail": "tenant_id_not_allowed"}, status_code=400)
                await response(scope, receive, send)
                return
            if tenant_isolation.route_disabled(
                    scope.get("method") or "", scope.get("path") or ""):
                response = JSONResponse(
                    {"detail": "endpoint_disabled"}, status_code=503)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

class _OAuthHeadersMiddleware:
    """P3 (#b3lnso) B-HEADERS: oauth no-store/no-referrer converge
    at one outermost layer. Every /oauth response -- handler,
    middleware refusal (emergency stop, tenant isolation, CSRF,
    kill switch), 404, or unhandled 500 -- carries both heads, so
    no error branch can leak them by constructing its own response
    below this layer. Non-oauth paths are untouched."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path") or ""
        if scope.get("type") != "http" or not (
                path == "/oauth" or path.startswith("/oauth/")
                or path == "/auth/login"
                or path.startswith("/auth/login/")):
            await self.app(scope, receive, send)
            return
        started = False

        async def send_with_heads(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
                headers = [
                    (k, v) for k, v in message.get("headers") or []
                    if k.lower() not in (b"cache-control",
                                         b"referrer-policy")]
                headers.append((b"cache-control", b"no-store"))
                headers.append((b"referrer-policy", b"no-referrer"))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_heads)
        except Exception:
            if started:
                raise
            response = JSONResponse(
                {"detail": "internal_error"}, status_code=500,
                headers={"Cache-Control": "no-store",
                         "Referrer-Policy": "no-referrer"})
            await response(scope, receive, send)


# Middleware order (Starlette: last added = outermost), outer -> inner:
# _OAuthHeadersMiddleware (oauth heads on every /oauth response,
# incl. refusals/500 below) -> _TenantIsolationMiddleware
# (tenant_id query 400 + kill switch 503, before any session
# touch) -> _SessionCsrfMiddleware (cookie single parse + CSRF
# triple) -> _EmergencyStopMiddleware -> gzip -> router.
# #381 B-MERGE: both middlewares retained, order pinned by tests
# (kill switch closes session writes 503, ?tenant_id= with session
# cookie 400).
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
AUDITED_DENIALS = {401, 403, 404, 409, 429}


# Path and reason are partly caller-controlled (path parameters); keep the
# individual entries bounded in size.
MAX_LOGGED_TEXT = 256


def _clip(text: str) -> str:
    return text if len(text) <= MAX_LOGGED_TEXT else text[:MAX_LOGGED_TEXT]


def _route_template(request: Request) -> str:
    """Route pattern such as /tasks/{task_id}: a bounded set of values, unlike
    the raw path, so it is safe to count by."""
    route = request.scope.get("route")
    if route is not None and getattr(route, "path", None):
        return route.path
    for candidate in request.app.router.routes:
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return getattr(candidate, "path", "<unmatched>")
    return "<unmatched>"


def _source(request: Request) -> str:
    # The direct peer. Behind a reverse proxy this is the proxy for every
    # client; X-Forwarded-For is not trusted (spoofable). The bound holds
    # either way, only the per-source detail gets coarser.
    return request.client.host if request.client else "unknown"


def _record_denial(request: Request, exc: HTTPException) -> None:
    try:
        _write_denial(request, exc)
    except Exception:
        # The request is refused either way; an audit write failure must
        # not turn a 401/403 into a 500. It is logged, not swallowed.
        logger.exception("failed to audit denied request %s %s", request.method, request.url.path)


def _write_denial(request: Request, exc: HTTPException) -> None:
    auth = getattr(request.state, "auth", None)
    claimed = getattr(request.state, "claimed", None)
    if auth is not None:
        actor, who = auth["tenant_id"], audit.principal(auth)
    elif claimed is not None:
        # A refused agent key: file it under the tenant the key names, so
        # that tenant sees a suspended/unregistered agent still trying.
        actor = claimed["tenant_id"]
        who = {"kind": "refused_agent_key", "agent_id": claimed["agent_id"]}
    else:
        actor, who = UNAUTHENTICATED_ACTOR, {"kind": None, "agent_id": None}
    source = _source(request)
    route = _route_template(request)
    write, summaries = denial_limiter.decide(
        actor=actor,
        principal=who,
        source=source,
        status=exc.status_code,
        route=route,
        # File routes bucket separately so denial summaries never
        # mix hidden-material refusals into agent-visible counts
        # (storage.list_audit hides file-scope summaries from agents).
        scope="files" if route == "/files"
        or route.startswith("/files/") else "other",
    )
    _write_summaries(summaries)
    if not write:
        return
    path = request.url.path
    detail = {
        "status": exc.status_code,
        "method": request.method,
        "path": _clip(path),
        "reason": _clip(exc.detail) if isinstance(exc.detail, str) else "denied",
        "principal": who,
        "source": source,
    }
    if len(path) > MAX_LOGGED_TEXT:
        detail["path_truncated"] = True
    audit.record(actor, "request.denied", _clip(path), detail)


@app.exception_handler(StarletteHTTPException)
async def audited_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if isinstance(exc, HTTPException) and exc.status_code in AUDITED_DENIALS:
        await run_in_threadpool(_record_denial, request, exc)
    # F6r-residual: a detail echoing caller text must never 500 the
    # render on a lone surrogate.
    exc.detail = mcp_policy.clean_surrogates_deep(exc.detail)
    if request.url.path.startswith("/oauth/"):
        # Every OAuth error branch (incl. auth-layer refusals)
        # carries no-store + no-referrer.
        exc.headers = {**(exc.headers or {}),
                       "Cache-Control": "no-store",
                       "Referrer-Policy": "no-referrer"}
    return await http_exception_handler(request, exc)


def _json_safe(value):
    """Validation-error payloads echo caller input; non-finite floats
    (1e999 / Infinity / NaN in a JSON body) are not JSON-serializable
    and used to turn the 422 into a 500 while rendering. Replace them
    (and other non-JSON values) with their text form, recursively."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request,
                                       exc: RequestValidationError):
    # F6r-residual: constrained str fields reject lone surrogates
    # (string_unicode) and the default handler echoes the raw input,
    # so rendering the 422 itself 500d. Degrade the echoed input
    # (surrogates -> U+FFFD, non-finite floats -> text).
    headers = ({"Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer"}
               if request.url.path.startswith("/oauth/") else None)
    return JSONResponse(
        status_code=422,
        content={"detail": mcp_policy.clean_surrogates_deep(
            _json_safe(jsonable_encoder(exc.errors())))},
        headers=headers,
    )


@app.exception_handler(db.PoolExhausted)
async def pool_exhausted_handler(request: Request, exc: db.PoolExhausted):
    # Backpressure (#tm1ktj): PoolExhausted is raised only at borrow
    # time, before this request wrote through that connection (nested
    # borrows roll the outer transaction back), so a bounded 503 with
    # jittered Retry-After is safe for idempotent/retrying clients and
    # replaces the old fd-exhaustion 500 storm.
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "pool_exhausted",
                            "message": "服务繁忙, 请稍后重试"}},
        headers={"Retry-After": str(random.choice((2, 3)))},
    )


@app.exception_handler(sqlite3.OperationalError)
async def sqlite_operational_handler(request: Request,
                                     exc: sqlite3.OperationalError):
    # database is locked/busy: the handler cannot tell whether the
    # failure happened before commit (retryable) or during commit
    # (uncertain state), so it must not blanket-map to retryable 503.
    # Surface a distinct code at 500; pool_exhausted is the retryable
    # backpressure signal.
    msg = str(exc).lower()
    if "locked" in msg or "busy" in msg:
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "db_locked",
                                "message": "数据库忙, 请稍后重试"}},
        )
    return JSONResponse(
        status_code=500,
        content={"detail": {"code": "db_error", "message": "数据库错误"}},
    )


from app.routers import a2a as _a2a_router
from app.routers import health as _health_router
from app.routers import tasks as _tasks_router
from app.routers.a2a import a2a_discover_agents, a2a_dispatch, a2a_push_notification, a2a_task_result  # noqa: F401  (handler import surface, move-only)
from app.routers.health import bootstrap, health  # noqa: F401  (handler import surface, move-only)
from app.routers.tasks import BatchTaskIn, CreateArtifactRequest, MessageIn, ReceiptIn, RelayTaskIn, ReturnTaskIn, SessionEndedIn, StatusIn, TaskAssignIn, TaskBatchIn, TaskIn, TaskPatchIn, UploadChunkRequest, _advance_workflow, _archive_one, _assert_direct_console_send, _audit_derived, _audit_page_payload, _audit_task_create, _decode_timeline_cursor, _delete_one, _encode_timeline_cursor, _is_task_participant, _participant_agent_ids, _rest_confirm, _session_auth, _strip_audit_chain_fields, _task_for_edit, _timeline_entry_key, _timeline_payload, _validate_task_project, _with_participants, _with_participants_batch, archive_task, assign_task, batch_archive_tasks, batch_delete_tasks, complete_task_artifact, copy_task, create_batch, create_task, create_task_artifact, delete_task, edit_task, fleet_task_audit_page, fleet_task_ledger, fleet_task_timeline, get_task, list_messages, list_task_artifacts, list_tasks, read_task_artifact, receipt_message, relay_task, request_sandbox_approval, retry_task, return_task, send_message, session_ended, session_started, set_task_status, task_audit_page, task_correlation, task_counts, task_ledger, task_timeline, unarchive_task, upload_task_artifact_chunk  # noqa: F401  (model/helper import surface, move-only)

app.include_router(_health_router.router)
app.include_router(_tasks_router.router)
app.include_router(_a2a_router.router)


from app import oauth_mcp as _oauth_mcp_mod
from app import pwa as _pwa_mod
from app import remote_mcp as _remote_mcp_mod
from app import runners as _runners_mod

app.include_router(_pwa_mod.router)
app.include_router(_runners_mod.router)
app.include_router(_oauth_mcp_mod.router)
app.include_router(_remote_mcp_mod.router)

from app import blackboard as _blackboard_mod

app.include_router(_blackboard_mod.router)
from app import projects as _projects_mod
app.include_router(_projects_mod.router)
from app import home_workbench as _home_workbench_mod
app.include_router(_home_workbench_mod.router)

# P1 #szsi4m: install security headers outermost, after all routes
# and middleware are registered (see app/security_headers.py).
_security_headers.install_security_headers(app)
