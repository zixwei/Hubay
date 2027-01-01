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

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation below app creation lives in main_*.py part files
# beside this facade and is exec'd into this namespace in order
# (same pattern as group_chats.py): shared globals, middleware and
# router registration order, private-name access and monkeypatching
# of app.main.* are unchanged, import surface unchanged. Packaging
# copies fleet-kit/app recursively, parts ship beside facade.
_PART_FILES = (
    "main_middleware.py",
    "main_wiring.py",
    "main_startup.py",
    "main_handlers.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
