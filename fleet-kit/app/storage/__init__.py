"""Module 5 - Storage & Workspace (persistence).

Thin SQLite layer. Every table write goes through here so the PostgreSQL
adapter (planned, plan v0.2.6 §23) can replace this module without touching
the other five modules. No ORM: plain SQL, one connection per call.
"""
import base64
import hashlib
import json
import math
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app import config, delivery_wake
from app.messaging import (clean_surrogates, clean_surrogates_deep,
                           loads_stored_json)
from app.storage import job_queue  # noqa: F401  (P2 split)
from app.storage import pool as _pool
from app.storage.pool import (  # noqa: F401  (re-exported for callers/tests)
    NestedPoolExhausted,
    PoolApiForbidden,
    PoolConnectionReturned,
    PoolExhausted,
    pool_stats,
)

# #malx5y F2: sane caps for agent-reported bubble meta. Unbounded
# huge ints (e.g. 10**400) decode as Infinity in Dart and crash the
# client's whole message list; above the cap we fall back to the
# Hub-derived value. Caps are generous (1M tool steps, 365 days)
# yet far below any client integer limit.
MAX_REPORTED_STEPS = 1_000_000
MAX_REPORTED_DURATION_SECONDS = 31_536_000

def _sanitize_nonfinite(value):
    """Replace non-finite floats (NaN/Inf) with None, recursively.

    #malx5y F3: stored payloads can carry NaN/Inf (JSON ``NaN`` /
    ``1e400`` parse to non-finite floats). Echoed raw, Starlette's
    ``json.dumps(..., allow_nan=False)`` raises and the whole
    message list 500s, even though meta already falls back. Clean
    on read so already-stored rows are covered too. Iterative so
    deeply nested payloads cannot exhaust the call stack here.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if not isinstance(value, (dict, list)):
        return value
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            items = node.items()
        else:
            items = enumerate(node)
        for key, item in items:
            if isinstance(item, float):
                if not math.isfinite(item):
                    node[key] = None
            elif isinstance(item, (dict, list)):
                stack.append(item)
    return value


SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    capabilities TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'Pending',
    created_at TEXT NOT NULL,
    last_seen_at TEXT,
    product TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    -- #qsbm6z: owner switch for agent-to-agent dispatch. Default ON:
    -- same-tenant agents may dispatch to each other unless the owner
    -- turns this off in the app (PATCH /agents/{id}).
    can_dispatch INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER,
    -- #jwwcpv: owner disconnected this agent (keys revoked, offline).
    -- NULL = never disconnected / reconnected since.
    disconnected_at TEXT,
    -- Auto-reconnect ledger: count of watch-loop recoveries, when the
    -- last one landed, and why the connection dropped before it.
    reconnect_count INTEGER NOT NULL DEFAULT 0,
    last_reconnect_at TEXT,
    last_disconnect_reason TEXT,
    last_reconnect_event_id TEXT,
    -- Member self-report (2026-12-18 merged nav): runtime location
    -- ('cloud' resident / 'local') and the member's own model. Octopus
    -- supports no model itself; these are display attributes only,
    -- '' = not reported. Additive: old clients never send them.
    runtime_location TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    model_provider TEXT NOT NULL DEFAULT ''
);
-- Per-episode reconnect dedupe (F1): every counted recovery event id,
-- not just the last one -- a retry of an older episode arriving after
-- a newer episode counted must still not double-count.
CREATE TABLE IF NOT EXISTS agent_reconnect_events (
    agent_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    recorded_at TEXT,
    PRIMARY KEY (agent_id, event_id)
);
-- Agent wake channels (app/wake_notify.py): how the Hub wakes an agent
-- when new work lands. One row per (tenant, agent). webhook_secret is
-- the HMAC signing secret; it is stored to sign deliveries and is never
-- returned by the API. email is registered only until a mail transport
-- exists (last_status then records email_not_configured honestly).
CREATE TABLE IF NOT EXISTS agent_wake_channels (
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    email TEXT,
    webhook_url TEXT,
    webhook_secret TEXT,
    updated_at TEXT NOT NULL,
    last_wake_at TEXT,
    last_status TEXT,
    last_error TEXT,
    PRIMARY KEY (tenant_id, agent_id)
);
-- Owner-device push tokens (app/push_sender.py, Firebase peripheral
-- plugin card C). Independent of agent_wake_channels on purpose:
-- wake wakes agents, this reminds the owner's terminal device.
-- token is a sensitive identifier: never echoed by the API, logs
-- carry only a truncated hash. Dropping this table plus the
-- push_sender module/router removes the plugin; core tables and
-- wake/board/SSE never reference it.
CREATE TABLE IF NOT EXISTS push_device_tokens (
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    token TEXT NOT NULL,
    app_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, device_id)
);
CREATE INDEX IF NOT EXISTS idx_push_device_tokens_user
    ON push_device_tokens(tenant_id, user_id, last_seen_at);
CREATE TABLE IF NOT EXISTS connectors (
    connector_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    vendor TEXT NOT NULL,
    api_type TEXT NOT NULL,
    protocol_version TEXT NOT NULL,
    sdk_version TEXT NOT NULL,
    connector_version TEXT NOT NULL,
    auth_method TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    test_evidence TEXT NOT NULL DEFAULT '',
    known_limits TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    created_at TEXT NOT NULL,
    updated_at TEXT,
    last_checked_at TEXT,
    last_check_status TEXT NOT NULL DEFAULT '',
    last_check_error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    requested_by TEXT NOT NULL DEFAULT '',
    decided_by TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    reviewer_agent_id TEXT
);
CREATE TABLE IF NOT EXISTS approval_grants (
    grant_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    operation TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(tenant_id, requested_by, operation)
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'submitted',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by_agent_id TEXT,
    trace_id TEXT,
    task_class TEXT NOT NULL DEFAULT 'REQUIRED',
    group_id TEXT,
    relayed_from_task_id TEXT,
    failure_reason TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    report_message_id TEXT,
    archived_at TEXT,
    -- #qsbm6z: agent dispatch chain. acceptance_criteria is what the
    -- dispatcher wrote for the assignee; parent_task_id + dispatch_depth
    -- bound A->B->A loops (root agent dispatch = depth 1).
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    parent_task_id TEXT,
    dispatch_depth INTEGER NOT NULL DEFAULT 0
);
-- #qsbm6z: one row per agent dispatch (hub task / batch item / relay /
-- fleet card / remote MCP send_task). Backs the per-agent rate limit;
-- the audit log remains the full who->whom record.
CREATE TABLE IF NOT EXISTS agent_dispatch_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    creator_agent_id TEXT NOT NULL,
    assignee_agent_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    ref_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dispatch_log_creator
    ON agent_dispatch_log (tenant_id, creator_agent_id, created_at);
CREATE TABLE IF NOT EXISTS messages (
    idempotency_key TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    sender_agent_id TEXT NOT NULL,
    recipient_agent_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    context_id TEXT,
    correlation_id TEXT,
    trace_id TEXT,
    protocol TEXT,
    protocol_version TEXT
);
-- Read/unread inbox (#lag7yd): per-message read marks for the owner
-- console, Hub-side so every device agrees. A row = read; deleting
-- the latest row = manually marked unread again.
CREATE TABLE IF NOT EXISTS message_reads (
    tenant_id TEXT NOT NULL,
    reader_agent_id TEXT NOT NULL DEFAULT 'console',
    message_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    read_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, reader_agent_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_message_reads_agent
    ON message_reads (tenant_id, reader_agent_id, agent_id);
CREATE TABLE IF NOT EXISTS message_receipts (
    message_id TEXT NOT NULL,
    recipient_agent_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (message_id, recipient_agent_id)
);
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
-- T14 artifacts: chunked upload with integrity verification.
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    content_type TEXT NOT NULL,
    total_size INTEGER NOT NULL,
    received_size INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    last_chunk_received INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'UPLOADING',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    trace_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_artifacts_task_id ON artifacts(task_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_id ON artifacts(tenant_id);
CREATE TABLE IF NOT EXISTS artifact_chunks (
    chunk_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    is_last INTEGER NOT NULL DEFAULT 0,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(artifact_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_artifact_chunks_artifact_id ON artifact_chunks(artifact_id);
-- Shared file library: tenant-scoped files (app + agents). Bytes live on
-- disk under the Hub data directory (app/shared_files.py), never in git;
-- this table is the metadata. storage_name is the on-disk name (the file
-- id itself, no user-controlled path component ever reaches the disk).
CREATE TABLE IF NOT EXISTS shared_files (
    file_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL CHECK (size >= 0),
    sha256 TEXT NOT NULL,
    storage_name TEXT NOT NULL,
    uploaded_by_kind TEXT NOT NULL DEFAULT 'tenant',
    uploaded_by_agent_id TEXT,
    project_id TEXT,
    source_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shared_files_tenant
    ON shared_files(tenant_id, created_at);
-- Shared memory library (app/memory_store.py, docs/shared-memory.md):
-- three layers in one table, isolation enforced in the service layer.
-- layer: shared (whole tenant reads) / private (owner agent only, the
-- default) / ephemeral (one task's context, archived or destroyed at
-- task end). Every write is signed (author_kind/author_agent_id) with
-- source + verified_at + optional valid_until (expiry is computed, the
-- row is never silently deleted). Every shared-layer write by an
-- agent (create / edit / layer move / rollback / import) lands as
-- status='pending' in the confirmation queue until the tenant
-- confirms it (status='active') or rejects it (status='rejected',
-- or the pre-submit state is restored for an edit). Each update
-- snapshots the prior version into memory_revisions for rollback,
-- and every submit / confirm / reject / delete / undo is journaled
-- in memory_write_ops so an effective write can be undone in chain
-- order and the trace survives the undo (and the delete).
CREATE TABLE IF NOT EXISTS memories (
    memory_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    layer TEXT NOT NULL DEFAULT 'private'
        CHECK (layer IN ('shared', 'private', 'ephemeral')),
    owner_agent_id TEXT,
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    author_kind TEXT NOT NULL DEFAULT 'tenant',
    author_agent_id TEXT,
    important INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'pending', 'archived', 'rejected')),
    task_id TEXT,
    verified_at TEXT NOT NULL,
    valid_until TEXT,
    confirmed_by TEXT,
    confirmed_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memories_tenant_layer
    ON memories(tenant_id, layer, updated_at);
CREATE INDEX IF NOT EXISTS idx_memories_owner
    ON memories(tenant_id, owner_agent_id, layer);
CREATE TABLE IF NOT EXISTS memory_revisions (
    memory_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    layer TEXT NOT NULL,
    -- Status the version held when snapshotted. A pending-era version
    -- was never confirmed, so other agents must not read it through
    -- the history channel after a later version is confirmed.
    -- Default 'pending' fails closed for pre-column snapshots.
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('active', 'pending', 'archived', 'rejected')),
    category TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    editor_kind TEXT NOT NULL DEFAULT 'tenant',
    editor_agent_id TEXT,
    valid_until TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (memory_id, version)
);
-- Write journal for the confirmation queue + undo chain. One row per
-- submit (create/update/rollback/delete) and per decision
-- (confirm/reject/undo). before_json/after_json are full row
-- snapshots (null on create/delete) so undo restores the exact
-- pre-write state, including resurrecting a deleted row with its
-- revisions (kept in before_json under "_revisions"). Snapshots are
-- never returned through the API; the ops view strips them. Rows
-- are append-only except decision/undone markers: undo and delete
-- never remove journal rows, so the trace outlives the entry.
-- group_id ties the submits of one pending streak together (an
-- agent editing its own pending entry twice is one queue item:
-- reject restores the state before the streak, confirm makes the
-- streak effective, undo of the confirmed streak restores the
-- pre-streak state).
CREATE TABLE IF NOT EXISTS memory_write_ops (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    op_id TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    kind TEXT NOT NULL
        CHECK (kind IN ('create', 'update', 'rollback', 'delete',
                        'confirm', 'reject', 'undo')),
    actor_kind TEXT NOT NULL DEFAULT 'tenant',
    actor_agent_id TEXT,
    decision TEXT NOT NULL DEFAULT 'effective'
        CHECK (decision IN ('pending', 'effective', 'rejected',
                            'undone', 'recorded')),
    group_id TEXT,
    undoes_op_id TEXT,
    undone_by_op_id TEXT,
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_write_ops_entry
    ON memory_write_ops(tenant_id, memory_id, seq);
-- T11 A2A push: per-task TaskPushNotificationConfig (Bearer/Basic).
CREATE TABLE IF NOT EXISTS push_configs (
    task_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    url TEXT NOT NULL,
    auth_scheme TEXT NOT NULL,
    credential_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_push_configs_tenant_id ON push_configs (tenant_id);
-- T12 JWS webhook: trust store for webhook signing keys + idempotency.
CREATE TABLE IF NOT EXISTS webhook_keys (
    kid TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    alg TEXT NOT NULL,
    public_key_jwk TEXT NOT NULL,
    status TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webhook_keys_tenant_id ON webhook_keys (tenant_id);
CREATE TABLE IF NOT EXISTS delivered_events (
    event_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    delivered_at TEXT NOT NULL
);
-- T13 Agent Card: trust store for card signing keys + submitted cards.
CREATE TABLE IF NOT EXISTS agent_card_keys (
    kid TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    alg TEXT NOT NULL,
    public_key_jwk TEXT NOT NULL,
    status TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_card_keys_tenant_agent ON agent_card_keys (tenant_id, agent_id);
CREATE TABLE IF NOT EXISTS agent_cards (
    agent_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    card_json TEXT NOT NULL,
    signature TEXT,
    verification_state TEXT NOT NULL,
    reason TEXT,
    verified_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
-- Query-path indexes. Every column below exists in the oldest schema, so
-- creating them on an existing database is safe; IF NOT EXISTS keeps
-- init_db idempotent.
-- GET /audit (actor = ? ORDER BY seq DESC LIMIT ?)
CREATE INDEX IF NOT EXISTS idx_audit_actor_seq ON audit_log (actor, seq);
-- correlate_task (actor = ? AND target = ? ORDER BY seq)
CREATE INDEX IF NOT EXISTS idx_audit_actor_target_seq ON audit_log (actor, target, seq);
-- list_messages (task_id = ? ORDER BY created_at), receipts by message_id
CREATE INDEX IF NOT EXISTS idx_messages_task_created ON messages (task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_messages_sender_task ON messages (sender_agent_id, task_id);
CREATE INDEX IF NOT EXISTS idx_messages_recipient_task ON messages (recipient_agent_id, task_id);
CREATE INDEX IF NOT EXISTS idx_messages_message_id ON messages (message_id);
-- GET /tasks (tenant_id = ? ORDER BY created_at)
CREATE INDEX IF NOT EXISTS idx_tasks_tenant_created ON tasks (tenant_id, created_at);
CREATE TABLE IF NOT EXISTS hub_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    envelope_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    tenant_seq INTEGER NOT NULL,
    UNIQUE (tenant_id, tenant_seq)
);
CREATE INDEX IF NOT EXISTS idx_hub_events_tenant_seq ON hub_events (tenant_id, tenant_seq);
-- Per-tenant event counters (Codex P2, PR #49, round 3). hub_events rows
-- are purged after 7 days, but this table is NEVER purged: if the
-- counter were derived from MAX(tenant_seq) over the surviving rows,
-- a tenant whose rows were all purged would restart at 1 and a client
-- reconnecting with an older cursor would silently miss the new events.
CREATE TABLE IF NOT EXISTS tenant_cursors (
    tenant_id TEXT PRIMARY KEY,
    last_tenant_seq INTEGER NOT NULL DEFAULT 0
);
-- #k0v13z (whitepaper v1.1 §7.3, design §2.4): task-level dispatch
-- idempotency. One row per (tenant, client key); written in the SAME
-- transaction as the task it maps to. Purged after 7 days (same window as
-- message dedup, §6.2); the purge never touches the tasks table.
CREATE TABLE IF NOT EXISTS task_dispatch_keys (
    client_idempotency_key TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, client_idempotency_key)
);
CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    vendor TEXT NOT NULL,
    plan_label TEXT NOT NULL,
    account_ref_hash TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_verification',
    verified_by TEXT NOT NULL DEFAULT '',
    verified_at TEXT,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_sub_active_binding
    ON subscriptions (account_ref_hash) WHERE status = 'valid';
CREATE UNIQUE INDEX IF NOT EXISTS idx_sub_active_agent
    ON subscriptions (tenant_id, agent_id) WHERE status = 'valid';
CREATE INDEX IF NOT EXISTS idx_sub_agent_created
    ON subscriptions (tenant_id, agent_id, created_at);
-- Google sign-in (docs/google-login.md): the app owner's login identity
-- bound to a member's effective subscription row. Metadata only: vendor +
-- SHA-256 of the vendor's stable account id (Google `sub`); never a token,
-- never an email. Rows only change status ('bound' -> 'released').
CREATE TABLE IF NOT EXISTS identity_bindings (
    binding_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    subscription_id TEXT NOT NULL,
    vendor TEXT NOT NULL,
    account_ref_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'bound',
    created_at TEXT NOT NULL,
    released_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_idb_bound_subscription
    ON identity_bindings (subscription_id) WHERE status = 'bound';
CREATE INDEX IF NOT EXISTS idx_idb_member
    ON identity_bindings (tenant_id, agent_id, status);
CREATE INDEX IF NOT EXISTS idx_idb_identity
    ON identity_bindings (vendor, account_ref_hash, status);
-- Workflow v0.1 (workflow-spec-v0.1): one row per run; group_id of every
-- task the run dispatches is run_id. (tenant_id, client_idempotency_key) is
-- unique so a retried create never yields a second run.
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    workflow_version INTEGER NOT NULL,
    goal TEXT NOT NULL,
    bindings TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    status_reason TEXT,
    current_step_index INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT '',
    client_idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_workflow_runs_key
    ON workflow_runs (tenant_id, client_idempotency_key);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_tenant_created
    ON workflow_runs (tenant_id, created_at);
CREATE TABLE IF NOT EXISTS workflow_templates (
    template_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    definition TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, template_id)
);
CREATE TABLE IF NOT EXISTS workflow_steps (
    run_id TEXT NOT NULL,
    step_order INTEGER NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt INTEGER NOT NULL DEFAULT 0,
    current_task_id TEXT,
    task_ids TEXT NOT NULL DEFAULT '[]',
    approval_id TEXT,
    acceptance TEXT NOT NULL DEFAULT '{}',
    artifacts TEXT NOT NULL DEFAULT '[]',
    failure_reason TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, step_order)
);
-- Group chat v0.1 (docs/group-chat-spec-v0.1.md §2). Four tables, only
-- status changes, never physical deletes. The chat timeline and Files
-- rely ONLY on group_chat_tasks, never on tasks.group_id (anyone can put
-- an arbitrary group_id on tasks through /tasks/batch).
CREATE TABLE IF NOT EXISTS group_chats (
    chat_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    pinned_at TEXT,
    created_by TEXT NOT NULL DEFAULT '',
    client_idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_group_chats_key
    ON group_chats (tenant_id, client_idempotency_key);
CREATE INDEX IF NOT EXISTS idx_group_chats_tenant_status
    ON group_chats (tenant_id, status);
CREATE TABLE IF NOT EXISTS group_chat_members (
    chat_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'member',
    added_at TEXT NOT NULL,
    removed_at TEXT,
    PRIMARY KEY (chat_id, agent_id)
);
CREATE TABLE IF NOT EXISTS group_messages (
    group_message_id TEXT PRIMARY KEY,
    chat_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    sender_agent_id TEXT,
    text TEXT NOT NULL,
    mentions TEXT,
    client_idempotency_key TEXT NOT NULL,
    deliveries TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_group_messages_key
    ON group_messages (chat_id, client_idempotency_key);
CREATE INDEX IF NOT EXISTS idx_group_messages_chat_created
    ON group_messages (chat_id, created_at);
CREATE TABLE IF NOT EXISTS group_chat_tasks (
    chat_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    group_message_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (chat_id, task_id)
);
CREATE INDEX IF NOT EXISTS idx_group_chat_tasks_agent
    ON group_chat_tasks (chat_id, agent_id);
-- P0 fleet coordination (octopus.fleet, wired after PR #68). One board per
-- tenant: tasks, attempts, handoff snapshots, the heartbeat status table,
-- questions and action cards, serialised by octopus.fleet.store's JSON
-- codec. `version` is the compare-and-set token: every write is a
-- conditional UPDATE ... WHERE version = <the version that was read>, the
-- same pattern as _conditional_update, so two concurrent writers can never
-- both win (the loser re-reads and re-applies, see app/fleet.py). Each P0
-- Task inside the board keeps its own Task.version, which callers can pass
-- as expected_version when claiming.
CREATE TABLE IF NOT EXISTS fleet_boards (
    tenant_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
-- Action card -> approval link. An action card IS an approval in the
-- existing approvals table (operation fleet.action_card); this row only
-- says which card an approval belongs to, so a hand-made approval with
-- the same operation can never confirm a card.
-- Optional link from a P0 fleet task to the Hub task it tracks: when the
-- P0 task moves (claim, review accepted, void), the Hub task is moved
-- forward along orchestration.VALID_TRANSITIONS to the mapped state.
CREATE TABLE IF NOT EXISTS fleet_task_links (
    tenant_id TEXT NOT NULL,
    fleet_task_id TEXT NOT NULL,
    hub_task_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, fleet_task_id)
);
-- Heartbeat history (Buildathon #b9f7g0 attempt 2): append-only record
-- of every fleet status_table write. The Board keeps only the current
-- row per role (overwritten); this table keeps the sequence so the
-- dispatch timeline can draw heartbeat history. Rows land in the same
-- transaction as the board write (app/fleet.mutate diffs status_table),
-- so history and current row can never disagree. Beats recorded before
-- this table existed are absent and stay absent: the timeline reports
-- that as a gap instead of backfilling invented beats. Retention:
-- latest 1000 rows per (tenant, role), pruned on insert
-- (HEARTBEAT_HISTORY_KEEP_PER_ROLE in storage).
CREATE TABLE IF NOT EXISTS fleet_heartbeat_history (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_id TEXT,
    task_id TEXT,
    lease_expires TEXT,
    progress TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fleet_hb_history_task
    ON fleet_heartbeat_history (tenant_id, task_id, seq);
CREATE INDEX IF NOT EXISTS idx_fleet_hb_history_role
    ON fleet_heartbeat_history (tenant_id, role, seq);
-- Taskflow step 2 (#zp39yv N5+N6, app/named_acks.py): named-mention
-- ack ledger, unique key carries channel so Hub and Crosswalk-mirror
-- post ids never collide; presence is per (tenant, role), separate
-- from the lease heartbeat. Both empty on deploy, no backfill.
CREATE TABLE IF NOT EXISTS named_acks (
    tenant_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    message_ref TEXT NOT NULL,
    named_for TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'open',
    ack_kind TEXT,
    late INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    acked_at TEXT,
    wake_sent_at TEXT,
    reminded_at TEXT,
    escalated_at TEXT,
    PRIMARY KEY (tenant_id, channel, message_ref, named_for)
);
CREATE INDEX IF NOT EXISTS idx_named_acks_open
    ON named_acks (tenant_id, state, created_at);
CREATE TABLE IF NOT EXISTS fleet_presence (
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL,
    state TEXT NOT NULL,
    at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (tenant_id, role)
);
-- Tunnel connect codes (docs/tunnel-connect.md): owner-issued one-time
-- codes an external agent redeems for its own agent key. Only hashes of
-- the code and of the issued key are stored, never plaintext.
CREATE TABLE IF NOT EXISTS connect_codes (
    code_hash TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    name TEXT NOT NULL,
    vendor TEXT NOT NULL DEFAULT '',
    capabilities TEXT NOT NULL DEFAULT '[]',
    scopes TEXT,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS issued_agent_keys (
    key_hash TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    scopes TEXT,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_issued_keys_agent
    ON issued_agent_keys (tenant_id, agent_id, revoked_at);
-- #fnhoki: Nexus proof registrations submitted by a connected agent
-- (restricted fields only; never a key or response body). One row per
-- (tenant, proof file sha256): re-registering the same proof is
-- idempotent. The local proof-file path stays as the demo fallback.
CREATE TABLE IF NOT EXISTS nexus_proof_records (
    tenant_id TEXT NOT NULL,
    proof_hash TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    endpoint_host TEXT NOT NULL DEFAULT '',
    status_code INTEGER,
    latency_ms INTEGER,
    response_sha256 TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    proof_size_bytes INTEGER,
    source_agent_id TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, proof_hash)
);
CREATE TABLE IF NOT EXISTS fleet_action_approvals (
    approval_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, card_id)
);
-- Secret vault (docs/secret-vault.md): AES-256-GCM ciphertext only --
-- nonce + ciphertext + master-key fingerprint, never plaintext.
-- secret_grants is the per-agent read allowlist, tenant-scoped.
CREATE TABLE IF NOT EXISTS secrets (
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    nonce TEXT NOT NULL,
    ciphertext TEXT NOT NULL,
    key_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- Expiry (owner-entered validity): expires_at NULL = never
    -- expires. reminded_* are the three pre-expiry reminder flags
    -- (7d / 3d / 1d before), each claimed at most once per expiry.
    validity_days INTEGER,
    expires_at TEXT,
    reminded_7d INTEGER NOT NULL DEFAULT 0,
    reminded_3d INTEGER NOT NULL DEFAULT 0,
    reminded_1d INTEGER NOT NULL DEFAULT 0,
    -- Audit S3: owner metadata / lifecycle. note+tags are plain
    -- owner labels (tags a JSON list); enabled=0 refuses agent
    -- reads like expiry; last_accessed_* is the last successful
    -- agent take, by agent_id.
    note TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_accessed_at TEXT,
    last_accessed_by TEXT,
    PRIMARY KEY (tenant_id, name)
);
CREATE TABLE IF NOT EXISTS secret_grants (
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    -- Per-member temporary grant: NULL = permanent; past = the
    -- grant no longer lets that member take the secret.
    expires_at TEXT,
    PRIMARY KEY (tenant_id, name, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_secret_grants_agent
    ON secret_grants (tenant_id, agent_id);
CREATE TABLE IF NOT EXISTS secret_vault_meta (
    tenant_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, key)
);
-- Static capability table (#164, same schema as PR #171): the SOLE
-- capability source (muse ruling). agents.capabilities is only a
-- mirror kept in sync for legacy readers; every write path
-- (registration, PATCH, adapter PUT) writes through here.
-- level: primary (擅长) / secondary (能做) / excluded (不接).
CREATE TABLE IF NOT EXISTS capability_table (
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    capability TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'secondary',
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id, capability)
);
CREATE INDEX IF NOT EXISTS idx_capability_table_lookup
    ON capability_table (tenant_id, capability, level);
-- Realtime step 1 (0.1.65): one task ledger chain + delivery ACK/retry.
CREATE TABLE IF NOT EXISTS task_ledger (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    recipient TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_ledger_task ON task_ledger (tenant_id, task_id, seq);
CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    recipient_agent_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    -- Realtime step 2 (0.1.66): wake level urgent/normal/notice. Notice
    -- rows carry status 'notice': ledger-only, never pushed/retried/watched.
    level TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 1,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_retry_at TEXT,
    last_attempt_at TEXT NOT NULL,
    acked_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    -- Item 6 (msg reliability): reply closure state machine, separate
    -- from status. awaiting -> acked -> replied | escalated (late
    -- reply still flips escalated -> replied). sender_agent_id is who
    -- may correct a misjudged reply_state and who gets the escalation
    -- notice. repush/second_channel/escalated _at are once-only CAS
    -- claim stamps for the urgent 20s/40s/60s ladder.
    sender_agent_id TEXT NOT NULL DEFAULT '',
    reply_state TEXT NOT NULL DEFAULT 'awaiting',
    reply_deadline TEXT,
    replied_at TEXT,
    reply_ref_id TEXT NOT NULL DEFAULT '',
    repush_at TEXT,
    second_channel_at TEXT,
    escalated_at TEXT,
    UNIQUE (tenant_id, kind, ref_id, recipient_agent_id)
);
CREATE INDEX IF NOT EXISTS idx_deliveries_due ON deliveries (status, next_retry_at);
-- idx_deliveries_reply_due is created in init_db's migration
-- section only: on a pre-item-6 DB the reply_state column does
-- not exist yet when this SCHEMA script runs (wuse B1).
CREATE INDEX IF NOT EXISTS idx_deliveries_recipient ON deliveries (tenant_id, recipient_agent_id, status);
-- Realtime step 4 (0.1.68): API adapter + identity feeding
-- (app/api_adapter.py). The agent identity (memory summary / static
-- capability table / permissions / task context / response tier)
-- lives in the Hub; secret_name / env_var are references only -- a
-- key value never enters this table.
CREATE TABLE IF NOT EXISTS agent_adapters (
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    response_tier TEXT NOT NULL DEFAULT 'realtime'
        CHECK (response_tier IN ('realtime', 'near_realtime', 'daily')),
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    key_source TEXT NOT NULL DEFAULT 'vault'
        CHECK (key_source IN ('vault', 'env')),
    secret_name TEXT NOT NULL DEFAULT '',
    env_var TEXT NOT NULL DEFAULT '',
    capabilities TEXT NOT NULL DEFAULT '[]',
    permissions TEXT NOT NULL DEFAULT '[]',
    instructions TEXT NOT NULL DEFAULT '',
    memory_summary TEXT NOT NULL DEFAULT '',
    task_context TEXT NOT NULL DEFAULT '',
    daily_batch_time TEXT NOT NULL DEFAULT '09:00',
    price_in_cents_per_1k INTEGER,
    price_out_cents_per_1k INTEGER,
    budget_cap_cents INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id)
);
-- One adapter invocation. near_realtime runs complete synchronously
-- through the provider (cost_entry_id points at the hub_measured cost
-- row); daily runs sit in status=batched until the digest claim marks
-- them delivered, then the result comes back per run.
CREATE TABLE IF NOT EXISTS adapter_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT,
    response_tier TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    result TEXT,
    error TEXT,
    usage TEXT NOT NULL DEFAULT '{}',
    cost_entry_id TEXT,
    cost_cents INTEGER,
    identity_memory_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    delivered_at TEXT,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_adapter_runs_agent
    ON adapter_runs (tenant_id, agent_id, status, created_at);

-- Multi-device physical runners for a logical agent_id (Mac / Windows / Linux).
CREATE TABLE IF NOT EXISTS agent_runners (
    runner_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    agent_id TEXT NOT NULL,
    device_name TEXT NOT NULL DEFAULT '',
    os_name TEXT NOT NULL DEFAULT '',
    workspace_path TEXT NOT NULL DEFAULT '',
    repo TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '',
    commit_sha TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'online',
    is_active INTEGER NOT NULL DEFAULT 1,
    last_seen_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    account_id TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT,
    confirmed_at TEXT,
    device_status TEXT NOT NULL DEFAULT 'active',
    device_token_hash TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (tenant_id, runner_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_runners_tenant_agent
    ON agent_runners(tenant_id, agent_id, is_active, last_seen_at);

-- Anti-crack 4a audit trail: every device decision, unbind, suspend,
-- unfreeze (app/device_limit.py).
CREATE TABLE IF NOT EXISTS device_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    runner_id TEXT NOT NULL,
    event TEXT NOT NULL,
    reason_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_device_events_tenant_agent
    ON device_events(tenant_id, agent_id, id);

-- Structured task handoff snapshots so switching devices preserves code & task context.
CREATE TABLE IF NOT EXISTS task_handoffs (
    handoff_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    task_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    runner_id TEXT,
    device_name TEXT NOT NULL DEFAULT '',
    repo TEXT NOT NULL DEFAULT '',
    branch TEXT NOT NULL DEFAULT '',
    commit_sha TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    next_steps TEXT NOT NULL DEFAULT '',
    artifacts_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_handoffs_task
    ON task_handoffs(tenant_id, task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_task_handoffs_agent
    ON task_handoffs(tenant_id, agent_id, created_at);

-- P3 GitHub native linkage (app/github_link.py, docs/github-link.md):
-- webhook deliveries (idempotency on the GitHub delivery id), PR ->
-- fleet-task links, and repo/branch edit locks with conflict warnings.
-- The webhook secret is env-only and never enters these tables.
CREATE TABLE IF NOT EXISTS github_events (
    delivery_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    action TEXT NOT NULL DEFAULT '',
    repo TEXT NOT NULL DEFAULT '',
    pr_number INTEGER,
    summary_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS github_pr_links (
    tenant_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    pr_number INTEGER NOT NULL,
    fleet_task_id TEXT,
    agent_id TEXT,
    branch TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'open',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, repo, pr_number)
);
CREATE TABLE IF NOT EXISTS repo_locks (
    lock_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    branch TEXT NOT NULL DEFAULT '',
    paths_json TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    released_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_repo_locks_tenant_repo
    ON repo_locks (tenant_id, repo, released_at);

-- Classroom Blackboard: shared facts, rules, and task notices visible to all agents.
-- Custom Projects & per-project Agent member rosters.
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_projects_tenant
    ON projects(tenant_id, archived, updated_at);

CREATE TABLE IF NOT EXISTS project_members (
    project_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    agent_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL,
    PRIMARY KEY (project_id, agent_id)
);
CREATE INDEX IF NOT EXISTS idx_project_members_tenant_agent
    ON project_members(tenant_id, agent_id);

CREATE TABLE IF NOT EXISTS blackboard_posts (
    post_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    author TEXT NOT NULL DEFAULT 'owner',
    kind TEXT NOT NULL DEFAULT 'fact',
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    mentions_json TEXT NOT NULL DEFAULT '[]',
    pinned INTEGER NOT NULL DEFAULT 0,
    task_id TEXT,
    project_id TEXT,
    client_idempotency_key TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_blackboard_tenant_pinned
    ON blackboard_posts(tenant_id, pinned, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_blackboard_tenant_idem
    ON blackboard_posts(tenant_id, client_idempotency_key)
    WHERE client_idempotency_key IS NOT NULL;

-- ChatGPT/Codex official MCP OAuth (app/oauth_mcp.py). Dynamic clients are
-- public clients: no client secret is issued or stored. Authorization codes
-- and access/refresh tokens are stored only as SHA-256 hashes. A token is
-- bound to one tenant + one registered agent + one MCP resource + scopes;
-- tenant/agent API keys never enter these tables.
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id TEXT PRIMARY KEY,
    client_name TEXT NOT NULL DEFAULT '',
    redirect_uris_json TEXT NOT NULL,
    grant_types_json TEXT NOT NULL,
    response_types_json TEXT NOT NULL,
    token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
    scope TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS oauth_authorization_codes (
    code_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    resource TEXT NOT NULL,
    scope TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    code_challenge_method TEXT NOT NULL CHECK (code_challenge_method = 'S256'),
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oauth_codes_expiry
    ON oauth_authorization_codes(expires_at, used_at);
CREATE TABLE IF NOT EXISTS oauth_tokens (
    token_hash TEXT PRIMARY KEY,
    token_type TEXT NOT NULL CHECK (token_type IN ('access', 'refresh')),
    client_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    resource TEXT NOT NULL,
    scope TEXT NOT NULL,
    family_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    last_used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_identity
    ON oauth_tokens(tenant_id, agent_id, token_type, revoked_at, expires_at);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_family
    ON oauth_tokens(family_id, revoked_at);

-- Hub-triggered Codex product runner (app/codex_runner.py). One persistent
-- Codex thread per Octopus task/agent; runs/events are the write-back ledger
-- for streamed app-server notifications and approval state. No Codex or
-- OpenAI credential is stored here.
CREATE TABLE IF NOT EXISTS codex_threads (
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    workspace_path TEXT NOT NULL DEFAULT '',
    sandbox TEXT NOT NULL DEFAULT 'read_only',
    approval_mode TEXT NOT NULL DEFAULT 'deny_all',
    status TEXT NOT NULL DEFAULT 'idle',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id, task_id),
    UNIQUE (tenant_id, thread_id)
);
CREATE TABLE IF NOT EXISTS codex_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    thread_id TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    approval_state TEXT NOT NULL DEFAULT 'none',
    final_response TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_codex_runs_task
    ON codex_runs(tenant_id, agent_id, task_id, created_at);
CREATE TABLE IF NOT EXISTS codex_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_codex_events_run
    ON codex_events(run_id, event_id);

-- Hub-triggered Grok (xAI API) / Cursor (Cloud Agents API) official runners
-- (app/vendor_runners.py). One persistent external thread/agent per Octopus
-- task/agent/vendor; runs/events are the write-back ledger. No vendor API
-- key, MCP bearer, or OAuth token is stored here.
CREATE TABLE IF NOT EXISTS vendor_threads (
    vendor TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'idle',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (vendor, tenant_id, agent_id, task_id),
    UNIQUE (vendor, tenant_id, external_id)
);
CREATE TABLE IF NOT EXISTS vendor_runs (
    run_id TEXT PRIMARY KEY,
    vendor TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    external_id TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    final_response TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_vendor_runs_task
    ON vendor_runs(vendor, tenant_id, agent_id, task_id, created_at);
CREATE TABLE IF NOT EXISTS vendor_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    vendor TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vendor_events_run
    ON vendor_events(run_id, event_id);

"""


# Envelope fields persisted for T09 (audit record correlation). Fixed list,
# so the column names interpolated into ALTER TABLE are never user input.
MESSAGE_TRACE_COLUMNS = (
    "context_id", "correlation_id", "trace_id", "protocol", "protocol_version",
)


def connect():
    """Borrow a pooled connection (#tm1ktj).

    Use as ``with connect() as conn:`` (exit commits/rolls back and
    returns the connection to the pool) or call ``conn.close()`` to
    return it. Using it after return raises PoolConnectionReturned.
    Raises PoolExhausted when the bounded pool stays contended past
    the borrow wait budget; that happens before any write through
    this connection, so callers may retry.
    """
    return _pool.connect(config.DATABASE_PATH)


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        # Ledger removal (owner-confirmed): budget/cost tables are
        # dropped, not retained. Idempotent on fresh and stock DBs.
        for _ledger_table in ("budgets", "metering_records",
                              "budget_events", "cost_ledger",
                              "agent_cost_profiles"):
            conn.execute(f"DROP TABLE IF EXISTS {_ledger_table}")
        connect_code_cols = {
            r[1] for r in conn.execute(
                "PRAGMA table_info(connect_codes)").fetchall()
        }
        if "revoked_at" not in connect_code_cols:
            conn.execute("ALTER TABLE connect_codes ADD COLUMN revoked_at TEXT")
        # Secret expiry columns for databases created before validity
        # tracking existed; existing rows keep NULL expiry (never
        # expires) until the owner sets a validity on the next write.
        secret_cols = {
            r[1]
            for r in conn.execute("PRAGMA table_info(secrets)").fetchall()
        }
        for _col, _ddl in (
            ("validity_days",
             "ALTER TABLE secrets ADD COLUMN validity_days INTEGER"),
            ("expires_at",
             "ALTER TABLE secrets ADD COLUMN expires_at TEXT"),
            ("reminded_7d",
             "ALTER TABLE secrets ADD COLUMN reminded_7d "
             "INTEGER NOT NULL DEFAULT 0"),
            ("reminded_3d",
             "ALTER TABLE secrets ADD COLUMN reminded_3d "
             "INTEGER NOT NULL DEFAULT 0"),
            ("reminded_1d",
             "ALTER TABLE secrets ADD COLUMN reminded_1d "
             "INTEGER NOT NULL DEFAULT 0"),
            # Audit S3 secret lifecycle columns on stock DBs;
            # existing rows read as enabled.
            ("note",
             "ALTER TABLE secrets ADD COLUMN note "
             "TEXT NOT NULL DEFAULT ''"),
            ("tags",
             "ALTER TABLE secrets ADD COLUMN tags "
             "TEXT NOT NULL DEFAULT '[]'"),
            ("enabled",
             "ALTER TABLE secrets ADD COLUMN enabled "
             "INTEGER NOT NULL DEFAULT 1"),
            ("last_accessed_at",
             "ALTER TABLE secrets ADD COLUMN last_accessed_at TEXT"),
            ("last_accessed_by",
             "ALTER TABLE secrets ADD COLUMN last_accessed_by TEXT"),
        ):
            if _col not in secret_cols:
                conn.execute(_ddl)
        _grant_cols = {
            r[1]
            for r in conn.execute(
                "PRAGMA table_info(secret_grants)").fetchall()
        }
        if _grant_cols and "expires_at" not in _grant_cols:
            conn.execute(
                "ALTER TABLE secret_grants ADD COLUMN expires_at TEXT")
        # Audit S3 connectors: edit/health columns on stock DBs.
        connector_cols = {
            r[1]
            for r in conn.execute("PRAGMA table_info(connectors)").fetchall()
        }
        for _col, _ddl in (
            ("updated_at",
             "ALTER TABLE connectors ADD COLUMN updated_at TEXT"),
            ("last_checked_at",
             "ALTER TABLE connectors ADD COLUMN last_checked_at TEXT"),
            ("last_check_status",
             "ALTER TABLE connectors ADD COLUMN last_check_status "
             "TEXT NOT NULL DEFAULT ''"),
            ("last_check_error",
             "ALTER TABLE connectors ADD COLUMN last_check_error "
             "TEXT NOT NULL DEFAULT ''"),
        ):
            if connector_cols and _col not in connector_cols:
                conn.execute(_ddl)
        # agent_runners shipped briefly with a global runner_id PRIMARY KEY;
        # runner ids are only unique per tenant, so rebuild with the
        # composite (tenant_id, runner_id) key when the old shape is found.
        runner_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = 'agent_runners'"
        ).fetchone()
        if runner_sql_row and "runner_id TEXT PRIMARY KEY" in (runner_sql_row[0] or ""):
            conn.executescript(
                """
                ALTER TABLE agent_runners RENAME TO agent_runners_old_pk;
                CREATE TABLE agent_runners (
                    runner_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    agent_id TEXT NOT NULL,
                    device_name TEXT NOT NULL DEFAULT '',
                    os_name TEXT NOT NULL DEFAULT '',
                    workspace_path TEXT NOT NULL DEFAULT '',
                    repo TEXT NOT NULL DEFAULT '',
                    branch TEXT NOT NULL DEFAULT '',
                    commit_sha TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'online',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    last_seen_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, runner_id)
                );
                INSERT OR IGNORE INTO agent_runners
                    SELECT * FROM agent_runners_old_pk;
                DROP TABLE agent_runners_old_pk;
                CREATE INDEX IF NOT EXISTS idx_agent_runners_tenant_agent
                    ON agent_runners(tenant_id, agent_id, is_active, last_seen_at);
                """
            )
        # Anti-crack 4a columns on pre-existing agent_runners.
        _runner_cols = {
            r[1] for r in conn.execute(
                "PRAGMA table_info(agent_runners)").fetchall()
        }
        for _col, _ddl in (
            ("account_id",
             "ALTER TABLE agent_runners ADD COLUMN account_id "
             "TEXT NOT NULL DEFAULT ''"),
            ("first_seen_at",
             "ALTER TABLE agent_runners ADD COLUMN first_seen_at TEXT"),
            ("confirmed_at",
             "ALTER TABLE agent_runners ADD COLUMN confirmed_at TEXT"),
            ("device_status",
             "ALTER TABLE agent_runners ADD COLUMN device_status "
             "TEXT NOT NULL DEFAULT 'active'"),
            ("device_token_hash",
             "ALTER TABLE agent_runners ADD COLUMN device_token_hash "
             "TEXT NOT NULL DEFAULT ''"),
        ):
            if _col not in _runner_cols:
                conn.execute(_ddl)
        # Legacy exemption (muse定版): explicit runner list only,
        # expiring DEVICE_LEGACY_EXEMPT_UNTIL (default 2027-01-21);
        # unlisted or expired legacy runners are not grandfathered.
        conn.execute(
            "UPDATE agent_runners SET first_seen_at=created_at "
            "WHERE first_seen_at IS NULL")
        _today = datetime.now(timezone.utc).date().isoformat()
        if config.DEVICE_LEGACY_EXEMPT_RUNNERS and \
                _today <= config.DEVICE_LEGACY_EXEMPT_UNTIL:
            _marks = ",".join(
                "?" * len(config.DEVICE_LEGACY_EXEMPT_RUNNERS))
            conn.execute(
                "UPDATE agent_runners SET confirmed_at=created_at, "
                "account_id=tenant_id WHERE confirmed_at IS NULL AND "
                "device_status='active' AND device_token_hash='' AND "
                f"runner_id IN ({_marks})",
                tuple(config.DEVICE_LEGACY_EXEMPT_RUNNERS))
        # Migrate older 6-column agents tables (no tenant_id).
        cols = {
            r[1] for r in conn.execute("PRAGMA table_info(agents)").fetchall()
        }
        if "tenant_id" not in cols:
            # Legacy rows belong to the tenant this deployment was running
            # as (AI_FLEET_TENANT), which is also the tenant their tasks
            # already carry; the literal 'default' would orphan them when
            # AI_FLEET_TENANT is set to something else. Fail closed on a
            # malformed tenant id instead of writing it into every row.
            from app.identity import valid_tenant_id

            tenant_id = config.DEFAULT_TENANT
            if not valid_tenant_id(tenant_id):
                raise RuntimeError(
                    f"cannot migrate agents: AI_FLEET_TENANT {tenant_id!r} is not a valid tenant id"
                )
            conn.execute(
                "ALTER TABLE agents ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'"
            )
            # Every existing row is a legacy row at this point (the column
            # was just added), so this touches nothing created later.
            conn.execute("UPDATE agents SET tenant_id = ?", (tenant_id,))
        # S1C02: agents carry the last heartbeat time; presence is derived
        # from it (online iff seen within ONLINE_THRESHOLD_SECONDS).
        if "last_seen_at" not in cols:
            conn.execute("ALTER TABLE agents ADD COLUMN last_seen_at TEXT")
        # Agent self-reported product (e.g. Muse / Cue) shown as a
        # subtitle next to the user-given name; '' = unknown, no subtitle.
        if "product" not in cols:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN product TEXT NOT NULL DEFAULT ''"
            )
        # Owner-set duty/role shown next to the member name (e.g. 总协调).
        # '' = not set; the app falls back to its local role map.
        if "role" not in cols:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN role TEXT NOT NULL DEFAULT ''"
            )
        # #qsbm6z: dispatch switch, default ON for existing members.
        if "can_dispatch" not in cols:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN can_dispatch "
                "INTEGER NOT NULL DEFAULT 1"
            )
        # #yta086 owner drag-reorder: NULL = never ordered (falls back to
        # created_at, after every explicitly ordered row).
        if "sort_order" not in cols:
            conn.execute("ALTER TABLE agents ADD COLUMN sort_order INTEGER")
        for _col, _ddl in (
            ("reconnect_count",
             "ALTER TABLE agents ADD COLUMN reconnect_count "
             "INTEGER NOT NULL DEFAULT 0"),
            ("last_reconnect_at",
             "ALTER TABLE agents ADD COLUMN last_reconnect_at TEXT"),
            ("last_disconnect_reason",
             "ALTER TABLE agents ADD COLUMN last_disconnect_reason TEXT"),
            ("last_reconnect_event_id",
             "ALTER TABLE agents ADD COLUMN last_reconnect_event_id TEXT"),
        ):
            if _col not in cols:
                conn.execute(_ddl)
        # Seed per-episode dedupe from the last-event column written by
        # the previous shape, so an in-flight retry of that episode
        # still dedupes after upgrade.
        conn.execute(
            "INSERT OR IGNORE INTO agent_reconnect_events "
            "(agent_id, event_id, recorded_at) "
            "SELECT agent_id, last_reconnect_event_id, last_reconnect_at "
            "FROM agents WHERE last_reconnect_event_id IS NOT NULL"
        )
        if "disconnected_at" not in cols:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN disconnected_at TEXT"
            )
        for _col in ("runtime_location", "model_name", "model_provider"):
            if _col not in cols:
                conn.execute(
                    f"ALTER TABLE agents ADD COLUMN {_col} "
                    "TEXT NOT NULL DEFAULT ''"
                )
        # Migrate older tasks tables (no creator column). NULL = created
        # with a tenant/admin credential.
        task_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()
        }
        if "created_by_agent_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN created_by_agent_id TEXT")
        # T09: tasks carry the trace every message on them defaults to.
        if "trace_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN trace_id TEXT")
        # T10: task class fixed at creation (REQUIRED / NON_ESSENTIAL).
        # Existing rows predate classes; REQUIRED preserves their behaviour.
        if "task_class" not in task_cols:
            conn.execute(
                "ALTER TABLE tasks ADD COLUMN task_class TEXT NOT NULL DEFAULT 'REQUIRED'"
            )
        # S1C10: fan-out batch group. NULL = created by single POST /tasks.
        if "group_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN group_id TEXT")
        # S1C11: relay chain. NULL = not created by a relay; otherwise the
        # task_id of the completed source task this task relays from.
        if "relayed_from_task_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN relayed_from_task_id TEXT")
        # S1C12: minimal retry primitive. failure_reason is free text and
        # holds the most recent failure reason (NULL = not failed / cleared
        # on retry; the reason stays in the audit history). attempt_count
        # counts retries performed (0 at creation, +1 per successful retry).
        if "failure_reason" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN failure_reason TEXT")
        if "attempt_count" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0")
        # #y8q360 (§7.3 lifecycle auto-start): a normally-ended session
        # records its last message as the task's report.
        if "report_message_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN report_message_id TEXT")
        # #wff3cu: archive marker. NULL = not archived; archiving never
        # changes status, it only moves the task out of the active list.
        if "archived_at" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN archived_at TEXT")
        # #qsbm6z: dispatch chain fields (see SCHEMA comment).
        if "acceptance_criteria" not in task_cols:
            conn.execute(
                "ALTER TABLE tasks ADD COLUMN acceptance_criteria "
                "TEXT NOT NULL DEFAULT ''"
            )
        if "parent_task_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN parent_task_id TEXT")
        if "dispatch_depth" not in task_cols:
            conn.execute(
                "ALTER TABLE tasks ADD COLUMN dispatch_depth "
                "INTEGER NOT NULL DEFAULT 0"
            )
        if "project_id" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN project_id TEXT")
        project_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()
        }
        if project_cols and "sort_order" not in project_cols:
            # Owner drag-reorder of project pills: NULL = never ordered
            # (falls back to created_at, after explicitly ordered rows).
            conn.execute("ALTER TABLE projects ADD COLUMN sort_order INTEGER")
        sf_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(shared_files)").fetchall()
        }
        if sf_cols and "project_id" not in sf_cols:
            conn.execute("ALTER TABLE shared_files ADD COLUMN project_id TEXT")
        if sf_cols and "source_url" not in sf_cols:
            conn.execute(
                "ALTER TABLE shared_files ADD COLUMN source_url "
                "TEXT NOT NULL DEFAULT ''")
        bb_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(blackboard_posts)").fetchall()
        }
        if bb_cols and "project_id" not in bb_cols:
            conn.execute("ALTER TABLE blackboard_posts ADD COLUMN project_id TEXT")
        # T09: persist the envelope's correlation fields (they used to be
        # built and then dropped). Rows from before the migration keep
        # NULL and are reported as unattributed, never back-filled.
        msg_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(messages)").fetchall()
        }
        for col in MESSAGE_TRACE_COLUMNS:
            if col not in msg_cols:
                conn.execute(f"ALTER TABLE messages ADD COLUMN {col} TEXT")
        # Workflow review (spec §3): a workflow.step.review approval names
        # the one reviewer agent that may decide it. NULL = none (every
        # other approval, and rows from before the migration).
        run_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(workflow_runs)").fetchall()
        }
        if run_cols and "definition" not in run_cols:
            conn.execute(
                "ALTER TABLE workflow_runs ADD COLUMN definition TEXT NOT NULL DEFAULT ''"
            )
        approval_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(approvals)").fetchall()
        }
        if "reviewer_agent_id" not in approval_cols:
            conn.execute("ALTER TABLE approvals ADD COLUMN reviewer_agent_id TEXT")
        # Audit S3 perms: approval lifecycle columns (revoke/withdraw/
        # needs_info/expired statuses reuse `status`; decision_reason is
        # kept apart from the request `reason` -- double-reason).
        for _col, _ddl in (
            ("decision_reason", "TEXT NOT NULL DEFAULT ''"),
            ("assigned_to", "TEXT NOT NULL DEFAULT ''"),
            ("expires_at", "TEXT"),
            ("last_reminded_at", "TEXT"),
            ("reminder_count", "INTEGER NOT NULL DEFAULT 0"),
            ("updated_at", "TEXT"),
        ):
            if _col not in approval_cols:
                conn.execute(f"ALTER TABLE approvals ADD COLUMN {_col} {_ddl}")
        grant_cols = {
            r[1] for r in conn.execute(
                "PRAGMA table_info(approval_grants)").fetchall()
        }
        for _col, _ddl in (
            ("expires_at", "TEXT"),
            ("target_scope", "TEXT NOT NULL DEFAULT ''"),
            ("max_uses", "INTEGER"),
            ("used_count", "INTEGER NOT NULL DEFAULT 0"),
            ("paused", "INTEGER NOT NULL DEFAULT 0"),
            ("updated_at", "TEXT"),
        ):
            if grant_cols and _col not in grant_cols:
                conn.execute(
                    f"ALTER TABLE approval_grants ADD COLUMN {_col} {_ddl}")
        # Pooled connections forbid executescript inside a transaction
        # (implicit commit); flush the migration writes above first.
        conn.commit()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS approval_comments (
                comment_id TEXT PRIMARY KEY,
                approval_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'comment',
                body TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_approval_comments_appr
                ON approval_comments (approval_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_tenant_pk_approval_comments
                ON approval_comments (tenant_id, comment_id);
            """
        )
        # Agent group access: group_messages records which member sent a
        # message. NULL = sent with the tenant key (the owner / console),
        # which is also what every pre-migration row keeps.
        group_message_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(group_messages)").fetchall()
        }
        if "sender_agent_id" not in group_message_cols:
            conn.execute("ALTER TABLE group_messages ADD COLUMN sender_agent_id TEXT")
        # Shared memory revisions record the status the version held
        # when snapshotted, so pending-era (never confirmed) versions
        # stay hidden from other agents. Snapshots from before the
        # column keep the 'pending' default: unknown status fails
        # closed, never published through the history channel.
        revision_cols = {
            r[1] for r in conn.execute(
                "PRAGMA table_info(memory_revisions)").fetchall()
        }
        # Realtime step 2: deliveries gain the wake level column.
        delivery_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(deliveries)").fetchall()
        }
        if delivery_cols and "level" not in delivery_cols:
            conn.execute(
                "ALTER TABLE deliveries ADD COLUMN level TEXT "
                "NOT NULL DEFAULT 'normal'"
            )
        # Item 6: reply closure columns on pre-existing deliveries.
        for _col, _ddl in (
                ("sender_agent_id",
                 "TEXT NOT NULL DEFAULT ''"),
                ("reply_state", "TEXT NOT NULL DEFAULT 'awaiting'"),
                ("reply_deadline", "TEXT"),
                ("replied_at", "TEXT"),
                ("reply_ref_id", "TEXT NOT NULL DEFAULT ''"),
                ("repush_at", "TEXT"),
                ("second_channel_at", "TEXT"),
                ("escalated_at", "TEXT")):
            if delivery_cols and _col not in delivery_cols:
                conn.execute(
                    f"ALTER TABLE deliveries ADD COLUMN {_col} {_ddl}")
        if delivery_cols:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_deliveries_reply_due "
                "ON deliveries (level, reply_state, reply_deadline)")
            # Stock rows predate reply closure (deadline NULL, not
            # notice): an already-acked row is not still awaiting.
            # Pending stock rows stay awaiting but carry no deadline,
            # so sweep/health exclude them (no permanent虚高).
            conn.execute(
                "UPDATE deliveries SET reply_state = 'acked' "
                "WHERE reply_deadline IS NULL AND level != 'notice' "
                "AND status = 'acked' AND reply_state = 'awaiting'")
        # Capability sole-source backfill: agents registered before the
        # table existed keep their tags, once, as secondary entries.
        try:
            for a in conn.execute(
                    "SELECT tenant_id, agent_id, capabilities, created_at "
                    "FROM agents").fetchall():
                have = conn.execute(
                    "SELECT COUNT(*) AS n FROM capability_table "
                    "WHERE tenant_id = ? AND agent_id = ?",
                    (a["tenant_id"], a["agent_id"])).fetchone()["n"]
                if have:
                    continue
                caps = loads_stored_json(a["capabilities"], [], str)
                for cap in caps if isinstance(caps, list) else []:
                    cap = str(cap).strip()
                    if cap:
                        conn.execute(
                            "INSERT OR IGNORE INTO capability_table "
                            "(tenant_id, agent_id, capability, level, note, "
                            "updated_at) VALUES (?, ?, ?, 'secondary', '', ?)",
                            (a["tenant_id"], a["agent_id"], cap,
                             a["created_at"] or ""))
        except Exception:  # noqa: BLE001 -- backfill must not block boot
            pass
        if revision_cols and "status" not in revision_cols:
            conn.execute(
                "ALTER TABLE memory_revisions ADD COLUMN status TEXT "
                "NOT NULL DEFAULT 'pending'"
            )
        # Confirmation queue: 'rejected' joins the status CHECK on
        # memories / memory_revisions. SQLite cannot alter a CHECK,
        # so rebuild each table whose stored DDL predates it. Column
        # lists are explicit (never SELECT *) so a rebuild cannot
        # silently reshuffle fields.
        for _table, _cols, _ddl in (
            ("memories",
             "memory_id, tenant_id, layer, owner_agent_id, category, "
             "title, content, source, author_kind, author_agent_id, "
             "important, status, task_id, verified_at, valid_until, "
             "confirmed_by, confirmed_at, version, created_at, "
             "updated_at",
             """CREATE TABLE memories_new (
                    memory_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    layer TEXT NOT NULL DEFAULT 'private'
                        CHECK (layer IN ('shared', 'private',
                                         'ephemeral')),
                    owner_agent_id TEXT,
                    category TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    author_kind TEXT NOT NULL DEFAULT 'tenant',
                    author_agent_id TEXT,
                    important INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'pending',
                                           'archived', 'rejected')),
                    task_id TEXT,
                    verified_at TEXT NOT NULL,
                    valid_until TEXT,
                    confirmed_by TEXT,
                    confirmed_at TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""),
            ("memory_revisions",
             "memory_id, tenant_id, version, layer, status, category, "
             "title, content, source, editor_kind, editor_agent_id, "
             "valid_until, created_at",
             """CREATE TABLE memory_revisions_new (
                    memory_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    layer TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('active', 'pending',
                                           'archived', 'rejected')),
                    category TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    editor_kind TEXT NOT NULL DEFAULT 'tenant',
                    editor_agent_id TEXT,
                    valid_until TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (memory_id, version)
                )"""),
        ):
            _sql_row = conn.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE type = 'table' AND name = ?", (_table,)).fetchone()
            if _sql_row and "'rejected'" not in (_sql_row[0] or ""):
                conn.execute(_ddl)
                conn.execute(
                    f"INSERT INTO {_table}_new ({_cols}) "
                    f"SELECT {_cols} FROM {_table}")
                conn.execute(f"DROP TABLE {_table}")
                conn.execute(
                    f"ALTER TABLE {_table}_new RENAME TO {_table}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_tenant_layer "
            "ON memories(tenant_id, layer, updated_at)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_owner "
            "ON memories(tenant_id, owner_agent_id, layer)")
        # #a132nv tenant isolation: agent-key scopes ride the connect
        # code into the issued key. NULL = legacy key issued before
        # scopes existed; every new issuance stores an explicit set.
        for _table in ("connect_codes", "issued_agent_keys"):
            _cols = {r[1] for r in conn.execute(
                f"PRAGMA table_info({_table})").fetchall()}
            if _cols and "scopes" not in _cols:
                conn.execute(f"ALTER TABLE {_table} ADD COLUMN scopes TEXT")
        # #a132nv: (tenant_id, id) composite uniqueness on every
        # tenant-owned table, enumerated from the schema itself so a
        # new table gets it without a hand-maintained list; and
        # orphan rows (NULL/blank/malformed tenant_id, same format
        # identity enforces at auth) fail the boot closed instead of
        # serving tenant-less data.
        from app.tenant_isolation import TENANT_ID_RE as _tenant_re

        _orphan_tables = []
        for (_tname,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'").fetchall():
            _info = conn.execute(
                f'PRAGMA table_info("{_tname}")').fetchall()
            _cols = {r[1] for r in _info}
            if "tenant_id" not in _cols:
                continue
            _pk = [r[1] for r in _info if r[5]]
            if _pk and "tenant_id" not in _pk:
                _idx_cols = ", ".join(
                    f'"{c}"' for c in ["tenant_id"] + _pk)
                conn.execute(
                    f'CREATE UNIQUE INDEX IF NOT EXISTS '
                    f'"idx_tenant_pk_{_tname}" ON "{_tname}" ({_idx_cols})')
            _tenant_values = [r[0] for r in conn.execute(
                f'SELECT DISTINCT tenant_id FROM "{_tname}"').fetchall()]
            if any(not isinstance(v, str) or not _tenant_re.match(v)
                   for v in _tenant_values):
                _orphan_tables.append(_tname)
        if _orphan_tables:
            raise RuntimeError(
                "tenant isolation: orphan rows without tenant_id in "
                + ", ".join(sorted(_orphan_tables))
                + "; refusing to start (fail closed)")
        conn.commit()


def _replace_capabilities_in_txn(conn, tenant_id, agent_id, entries, now):
    """Replace one agent's capability_table rows and mirror the
    primary/secondary names into agents.capabilities, same txn.
    entries: [(capability, level, note)]."""
    conn.execute(
        "DELETE FROM capability_table WHERE tenant_id = ? AND agent_id = ?",
        (tenant_id, agent_id))
    for capability, level, note in entries:
        conn.execute(
            "INSERT INTO capability_table (tenant_id, agent_id, "
            "capability, level, note, updated_at) VALUES (?,?,?,?,?,?)",
            (tenant_id, agent_id, capability, level, note, now))
    names = [c for c, level, _ in entries if level != "excluded"]
    conn.execute(
        "UPDATE agents SET capabilities = ? "
        "WHERE agent_id = ? AND tenant_id = ?",
        (json.dumps(names, ensure_ascii=False), agent_id, tenant_id))
    return names


def replace_capabilities(tenant_id, agent_id, entries, now):
    with connect() as conn:
        names = _replace_capabilities_in_txn(
            conn, tenant_id, agent_id, entries, now)
        conn.commit()
        return names


def capability_rows(tenant_id, agent_id=None):
    sql = ("SELECT * FROM capability_table WHERE tenant_id = ?")
    params = [tenant_id]
    if agent_id is not None:
        sql += " AND agent_id = ?"
        params.append(agent_id)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def capability_names_map(tenant_id):
    """agent_id -> [capability names] from the sole source, primary
    first then secondary; excluded never listed as a capability."""
    order = {"primary": 0, "secondary": 1}
    grouped = {}
    for row in capability_rows(tenant_id):
        if row["level"] == "excluded":
            continue
        grouped.setdefault(row["agent_id"], []).append(row)
    return {
        agent_id: [r["capability"] for r in sorted(
            rows, key=lambda r: (order.get(r["level"], 9),
                                 r["capability"].casefold()))]
        for agent_id, rows in grouped.items()
    }


def insert_agent(agent_id, tenant_id, name, endpoint, capabilities, status, created_at):
    with connect() as conn:
        conn.execute(
            "INSERT INTO agents (agent_id, tenant_id, name, endpoint, capabilities, status, created_at) VALUES (?,?,?,?,?,?,?)",
            (agent_id, tenant_id, name, endpoint, json.dumps(capabilities), status, created_at),
        )
        _replace_capabilities_in_txn(
            conn, tenant_id, agent_id,
            [(str(c).strip(), "secondary", "") for c in capabilities
             if str(c).strip()],
            created_at)
        conn.commit()


def get_agent(agent_id, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            row = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ?", (agent_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ? AND tenant_id = ?",
                (agent_id, tenant_id),
            ).fetchone()
    return dict(row) if row else None


_AGENT_ORDER = ("ORDER BY (sort_order IS NULL), sort_order, "
                "created_at, agent_id")


def list_agents(tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            rows = conn.execute(
                f"SELECT * FROM agents {_AGENT_ORDER}").fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM agents WHERE tenant_id = ? {_AGENT_ORDER}",
                (tenant_id,),
            ).fetchall()
    return [dict(r) for r in rows]


def set_agent_order(tenant_id, agent_ids):
    """Persist the owner's member order (#yta086): listed agents get
    sort_order 0..n-1 in the given sequence, in one transaction, with an
    agent.reordered hub event so other clients refresh. Agents not listed
    keep their previous sort_order. Returns the tenant's full ordered id
    list, or None when any listed id is not an agent of this tenant
    (nothing is written then -- a stale/foreign id must not half-apply)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        known = {r[0] for r in conn.execute(
            "SELECT agent_id FROM agents WHERE tenant_id = ?",
            (tenant_id,)).fetchall()}
        if any(a not in known for a in agent_ids):
            return None
        for i, agent_id in enumerate(agent_ids):
            conn.execute(
                "UPDATE agents SET sort_order = ? "
                "WHERE agent_id = ? AND tenant_id = ?",
                (i, agent_id, tenant_id))
        from app.messaging import build_envelope

        envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id="console",
            recipient_agent_id="console",
            task_id="agents-order",
            event_type="agent.reordered",
            payload={"agent_ids": list(agent_ids)},
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id="agents-order",
            event_type="agent.reordered", envelope=envelope,
        )
        conn.commit()
    return [r["agent_id"] for r in list_agents(tenant_id=tenant_id)]


def _revoke_unused_connect_codes(conn, tenant_id, agent_id, revoked_at):
    """Revoke every unspent reconnect code inside the caller's transaction."""
    cur = conn.execute(
        "UPDATE connect_codes SET revoked_at=? WHERE tenant_id=? AND agent_id=?"
        " AND used_at IS NULL AND revoked_at IS NULL",
        (revoked_at, tenant_id, agent_id),
    )
    return cur.rowcount


def set_agent_status(agent_id, status, tenant_id=None):
    """Set an agent's status, emitting agent.status.changed in the same
    transaction when it actually changes.

    The status change is a CAS (Codex P2, PR #49 round 3): the UPDATE
    is conditional on the status read at the top of the attempt, and a
    lost race (rowcount 0) retries in a fresh transaction, up to 3
    attempts. Without this, overlapping approve/suspend calls could
    both read the same `from` status before either wrote, so the later
    event reported a stale `from` -- or emitted no event at all when
    the stale read already equalled the requested status, even though
    it overwrote the other request's state. With the retry, every
    emitted event reflects the transition actually committed.
    Returns True when the agent ends in `status` (including an idempotent
    no-op re-approve), False only when the agent does not exist in the
    tenant (or contention never settles within 3 attempts)."""
    for _attempt in range(3):
        with connect() as conn:
            # Read the pre-change status inside this same block so
            # "from" is exact and so a no-op call (status unchanged) can
            # be detected before deciding whether to emit anything.
            if tenant_id is None:
                before_row = conn.execute(
                    "SELECT status, tenant_id FROM agents WHERE agent_id = ?", (agent_id,)
                ).fetchone()
            else:
                before_row = conn.execute(
                    "SELECT status, tenant_id FROM agents WHERE agent_id = ? AND tenant_id = ?",
                    (agent_id, tenant_id),
                ).fetchone()
            if before_row is None:
                return False
            from_status = before_row["status"]
            if from_status == status:
                if status == "Suspended":
                    _revoke_unused_connect_codes(
                        conn, tenant_id or before_row["tenant_id"], agent_id,
                        now_iso(),
                    )
                    conn.commit()
                return True
            if tenant_id is None:
                cur = conn.execute(
                    "UPDATE agents SET status = ? WHERE agent_id = ? AND status = ?",
                    (status, agent_id, from_status),
                )
            else:
                cur = conn.execute(
                    "UPDATE agents SET status = ? WHERE agent_id = ? AND tenant_id = ? AND status = ?",
                    (status, agent_id, tenant_id, from_status),
                )
            if cur.rowcount == 0:
                # Another writer changed the status between our read and
                # our update: retry with a fresh read (new transaction).
                continue
            # agent.status.changed, same transaction, and only when the
            # status actually changed -- a no-op call (e.g. a seed
            # re-run or a repeated approve on an already-Active agent)
            # must not fabricate a from==to event.
            from app.messaging import build_envelope

            event_tenant_id = tenant_id or before_row["tenant_id"]
            if status == "Suspended":
                _revoke_unused_connect_codes(
                    conn, event_tenant_id, agent_id, now_iso())
            agent_envelope = build_envelope(
                tenant_id=event_tenant_id,
                sender_agent_id="console",
                recipient_agent_id="console",
                task_id=agent_id,
                event_type="agent.status.changed",
                payload={"agent_id": agent_id, "from": from_status, "to": status},
            )
            insert_hub_event(
                conn, tenant_id=event_tenant_id, task_id=agent_id,
                event_type="agent.status.changed", envelope=agent_envelope,
            )
            conn.commit()
            return True
    return False


def update_agent_profile(agent_id, tenant_id, name, role, capabilities=None,
                         can_dispatch=None):
    """Owner edits a member's display name / duty. agent_id and product
    never change here, so the agent's key and connection stay valid.
    Emits agent.updated in the same transaction when something actually
    changes. Returns False only when the agent is not in the tenant."""
    with connect() as conn:
        before = conn.execute(
            "SELECT name, role, capabilities, can_dispatch FROM agents WHERE agent_id = ? AND tenant_id = ?",
            (agent_id, tenant_id),
        ).fetchone()
        if before is None:
            return False
        import json as _json
        new_caps = (before["capabilities"] if capabilities is None
                    else _json.dumps(capabilities, ensure_ascii=False))
        new_can_dispatch = (
            before["can_dispatch"] if can_dispatch is None
            else (1 if can_dispatch else 0))
        if (before["name"] == name and before["role"] == role
                and before["capabilities"] == new_caps
                and before["can_dispatch"] == new_can_dispatch):
            return True
        conn.execute(
            "UPDATE agents SET name = ?, role = ?, capabilities = ?,"
            " can_dispatch = ?"
            " WHERE agent_id = ? AND tenant_id = ?",
            (name, role, new_caps, new_can_dispatch, agent_id, tenant_id),
        )
        if capabilities is not None:
            # Sole source: PATCH writes the table; the column above is
            # only its mirror (same transaction). Preserve owner
            # level/note by name and keep excluded rows the name list
            # does not mention -- the edit dialog always sends the
            # visible names, and a rename must not wipe metadata.
            from app.messaging import now_iso as _now_iso
            prior = {
                r["capability"]: (r["level"], r["note"])
                for r in conn.execute(
                    "SELECT capability, level, note FROM capability_table "
                    "WHERE tenant_id = ? AND agent_id = ?",
                    (tenant_id, agent_id)).fetchall()}
            entries = [(c, *prior.get(c, ("secondary", "")))
                       for c in capabilities]
            entries += [(c, level, note)
                        for c, (level, note) in prior.items()
                        if level == "excluded" and c not in capabilities]
            _replace_capabilities_in_txn(
                conn, tenant_id, agent_id, entries, _now_iso())
        from app.messaging import build_envelope

        envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id="console",
            recipient_agent_id="console",
            task_id=agent_id,
            event_type="agent.updated",
            payload={"agent_id": agent_id, "name": name, "role": role,
                         "capabilities": _json.loads(new_caps),
                         "can_dispatch": bool(new_can_dispatch)},
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id=agent_id,
            event_type="agent.updated", envelope=envelope,
        )
        conn.commit()
        return True


# --- #c98gun subscription admission (split to storage/subscriptions.py) ---
from app.storage.subscriptions import (  # noqa: F401,E402
    SUBSCRIPTION_FLIPPABLE_FROM,
    _sub_parse_ts,
    _latest_subscription_row,
    _valid_subscription_row,
    _effective_or_latest_row,
    _subscription_row_by_id,
    _write_agent_status_event,
    _hash_bound_elsewhere,
    is_subscription_hash_bound,
    _admission_refusal,
    get_subscription,
    list_subscriptions,
    list_tenant_ids,
    upsert_subscription_declaration,
    verify_subscription,
    transition_subscription_status,
    suspend_agent_if_unrecorded,
    _consume_approval_in_txn,
    approve_agent_with_subscription,
    subscription_summary_for_agent,
    subscription_status_for_agent,
)


# --- Approvals (split to storage/approvals.py) ---
from app.storage.approvals import (  # noqa: F401,E402
    insert_approval,
    insert_approval_in_txn,
    get_approval,
    list_approvals,
    approval_counts,
    insert_approval_grant,
    list_approval_grants,
    get_approval_grant,
    delete_approval_grant,
    transition_approval_status,
    update_approval_fields,
    expire_pending_approvals,
    search_approvals,
    insert_approval_comment,
    list_approval_comments,
    get_approval_grant_by_id,
    update_approval_grant,
    consume_standing_grant_use,
    list_agent_key_scopes,
    update_agent_key_scopes,
    _bulk_decide_pending_approvals,
    void_pending_approvals,
    bulk_grant_pending_approvals,
    set_approval_decision,
    consume_approval,
    unconsume_approval,
)


def record_agent_heartbeat(agent_id, last_seen_at, tenant_id=None,
                           reconnected=False, disconnect_reason=None,
                           reconnect_event_id=None, runtime_location=None,
                           model_name=None, model_provider=None):
    """One heartbeat write. A reconnect recovery increments the ledger
    exactly once per disconnect event: the client retries the recovery
    report until it lands, carrying the same event id, and only an id
    not already in agent_reconnect_events counts -- retries cannot
    double-count (even after a newer episode) and a failed first
    report is not lost. A legacy report with no event id always counts
    (pre-idempotency clients); it cannot be deduped. tenant_id=None
    scopes by agent_id alone (the PK), same as a plain heartbeat --
    never a silent no-op (M3)."""
    with connect() as conn:
        if reconnected:
            scope = "agent_id = ?" + (" AND tenant_id = ?" if tenant_id else "")
            scope_params = [agent_id] + ([tenant_id] if tenant_id else [])
            exists = conn.execute(
                f"SELECT 1 FROM agents WHERE {scope}", scope_params
            ).fetchone()
            if not exists:
                return False
            if reconnect_event_id:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS agent_reconnect_events ("
                    "agent_id TEXT NOT NULL, event_id TEXT NOT NULL, "
                    "recorded_at TEXT, PRIMARY KEY (agent_id, event_id))"
                )
                seen = conn.execute(
                    "INSERT OR IGNORE INTO agent_reconnect_events "
                    "(agent_id, event_id, recorded_at) VALUES (?, ?, ?)",
                    (agent_id, reconnect_event_id, last_seen_at),
                )
                if seen.rowcount == 0:
                    # Duplicate retry of an already-counted event:
                    # still a heartbeat, just no second increment.
                    cur = conn.execute(
                        f"UPDATE agents SET last_seen_at = ? WHERE {scope}",
                        [last_seen_at] + scope_params,
                    )
                    conn.commit()
                    return cur.rowcount > 0
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ?, "
                "reconnect_count = reconnect_count + 1, "
                "last_reconnect_at = ?, "
                "last_disconnect_reason = COALESCE(?, last_disconnect_reason), "
                "last_reconnect_event_id = "
                "COALESCE(?, last_reconnect_event_id) "
                f"WHERE {scope}",
                [last_seen_at, last_seen_at, disconnect_reason,
                 reconnect_event_id] + scope_params,
            )
        elif tenant_id is None:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ?",
                (last_seen_at, agent_id),
            )
        else:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? "
                "WHERE agent_id = ? AND tenant_id = ?",
                (last_seen_at, agent_id, tenant_id),
            )
        # Member self-report rides the heartbeat; only fields actually
        # sent change, empty/invalid values never clear a prior report.
        _sets, _params = [], []
        if runtime_location in ("cloud", "local"):
            _sets.append("runtime_location = ?")
            _params.append(runtime_location)
        for _col, _val in (("model_name", model_name),
                           ("model_provider", model_provider)):
            if isinstance(_val, str) and _val.strip():
                _sets.append(f"{_col} = ?")
                _params.append(_val.strip()[:120])
        if _sets and cur.rowcount > 0:
            _scope = "agent_id = ?" + (" AND tenant_id = ?" if tenant_id else "")
            conn.execute(
                f"UPDATE agents SET {', '.join(_sets)} WHERE {_scope}",
                _params + [agent_id] + ([tenant_id] if tenant_id else []),
            )
        conn.commit()
        return cur.rowcount > 0


def set_agent_last_seen(agent_id, last_seen_at, tenant_id=None):
    with connect() as conn:
        if tenant_id is None:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ?",
                (last_seen_at, agent_id),
            )
        else:
            cur = conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE agent_id = ? AND tenant_id = ?",
                (last_seen_at, agent_id, tenant_id),
            )
        conn.commit()
        return cur.rowcount > 0


_LEDGER_STATUS_EVENT = {
    "working": "claimed", "completed": "delivered", "failed": "failed",
    "cancelled": "cancelled", "submitted": "rework",
}


def _ledger_status_event(conn, *, tenant_id, task_id, from_status, to_status,
                         actor, assignee, reason=None, updated_at=None):
    """One ledger row per hub status move, in the CAS transaction.
    Starting work ACKs the dispatch; a rework (failed -> submitted)
    opens a fresh delivery the assignee must ACK again."""
    event_type = _LEDGER_STATUS_EVENT.get(to_status, to_status)
    insert_ledger_in_txn(
        conn, tenant_id=tenant_id, task_id=task_id, event_type=event_type,
        actor=actor, recipient=assignee,
        detail={"from": from_status, "to": to_status,
                **({"reason": reason} if reason else {})},
        created_at=updated_at)
    if to_status == "working":
        ack_deliveries_for_task_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=assignee,
            kinds=("dispatch", "fleet_dispatch", "fleet_wake"),
            now=updated_at)
    elif to_status == "submitted" and from_status == "failed":
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=assignee, kind="dispatch",
            ref_id=f"{task_id}:rework:{updated_at}", created_at=updated_at)


def set_task_status_atomic(
    task_id, from_status, to_status, updated_at, acting_agent_id=None,
    reason=None,
):
    """CAS status update. Returns True if a row moved.

    #k0v13z (design §2.3): the push must carry the result, so the
    task.status.changed payload gains `reason` (to=failed, when a reason
    was given) and `report_message_id` (to=completed, when the task agent
    has a message). Both are written/read inside THIS CAS transaction:
    failure_reason is set by the same UPDATE (no second connection), and
    a completion records the task agent's own latest message as the
    report with the same subquery complete_task_with_report uses (#cj8ni3),
    so the manual and the session-derived completed paths emit the same
    payload shape. A retry (failed -> submitted) clears the reason and
    counts the attempt in the same UPDATE as well (S1C12 semantics
    unchanged). Fields are omitted, never null placeholders.
    F6r-residual: reason is surrogate-cleaned before the bind, so a
    granted cancel/return cannot fail on the codec and burn its grant.
    """
    reason = clean_surrogates(reason)
    acting_agent_id = clean_surrogates(acting_agent_id)
    task_id = clean_surrogates(task_id)
    from_status = clean_surrogates(from_status)
    to_status = clean_surrogates(to_status)
    updated_at = clean_surrogates(updated_at)
    with connect() as conn:
        if to_status in ("failed", "cancelled"):
            # #qsbm6z: a returned dispatch lands as cancelled with the
            # assignee's reason in failure_reason (same column, same CAS).
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "failure_reason = COALESCE(?, failure_reason) "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, reason, task_id, from_status),
            )
        elif to_status == "completed":
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "report_message_id = (SELECT m.message_id FROM messages m "
                "WHERE m.task_id = tasks.task_id AND m.sender_agent_id = tasks.agent_id "
                "ORDER BY m.rowid DESC LIMIT 1) "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        elif from_status == "failed" and to_status == "submitted":
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ?, "
                "failure_reason = NULL, attempt_count = attempt_count + 1 "
                "WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        else:
            cur = conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ? AND status = ?",
                (to_status, updated_at, task_id, from_status),
            )
        moved = cur.rowcount > 0
        if moved:
            # #yrqyzz: task.status.changed outbox row in the same CAS
            # transaction (legacy issue 2), only when the CAS actually
            # won. #k0v13z: reason / report_message_id are read back from
            # the row this transaction just wrote.
            row = conn.execute(
                "SELECT tenant_id, agent_id, trace_id, failure_reason, "
                "report_message_id FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            from app.messaging import build_envelope

            payload = {
                "task_id": task_id,
                "from": from_status,
                "to": to_status,
                "agent_id": row["agent_id"],
            }
            if to_status in ("failed", "cancelled") and row["failure_reason"] is not None:
                payload["reason"] = row["failure_reason"]
            if to_status == "completed" and row["report_message_id"] is not None:
                payload["report_message_id"] = row["report_message_id"]
            envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id=acting_agent_id or "console",
                recipient_agent_id=row["agent_id"],
                task_id=task_id,
                event_type="task.status.changed",
                payload=payload,
                trace_id=row["trace_id"],
            )
            insert_hub_event(
                conn,
                tenant_id=row["tenant_id"],
                task_id=task_id,
                event_type="task.status.changed",
                envelope=envelope,
            )
            _ledger_status_event(
                conn, tenant_id=row["tenant_id"], task_id=task_id,
                from_status=from_status, to_status=to_status,
                actor=acting_agent_id or "console",
                assignee=row["agent_id"], reason=reason,
                updated_at=updated_at)
        conn.commit()
        if moved:
            _notify_list_view_write(row["tenant_id"])
        return moved


def complete_task_with_report(task_id, agent_id, from_status, updated_at):
    """Complete a task and record its latest message as the report, atomically.

    A single UPDATE statement: the report is the latest message as of the
    moment the status moves, because the subquery runs inside the same
    statement as the CAS. A message landing between a separate SELECT and
    the CAS can no longer be missed (#y8q360 rework, issue 3). Returns
    True if a row moved. No messages yet leaves report_message_id NULL.

    The report is the task agent's own latest message (#cj8ni3): a message
    from anyone else (e.g. a dispatcher note landing after the agent's
    final reply) is not the report, so the subquery filters by
    sender_agent_id.

    #yrqyzz: a normal session end is also a status change, so the same
    transaction writes the task.status.changed outbox row when the UPDATE
    moved a row (D6 -- without this, the most common lifecycle transition
    never reaches subscribers). Sender/recipient are the task's agent
    (the session that just ended belongs to it), matching
    set_task_status_atomic's payload shape.
    """
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tasks SET status = 'completed', "
            "report_message_id = (SELECT message_id FROM messages "
            "WHERE task_id = ? AND sender_agent_id = ? ORDER BY rowid DESC LIMIT 1), "
            "updated_at = ? WHERE task_id = ? AND status = ?",
            (task_id, agent_id, updated_at, task_id, from_status),
        )
        if cur.rowcount > 0:
            row = conn.execute(
                "SELECT tenant_id, trace_id, report_message_id FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            from app.messaging import build_envelope

            payload = {
                "task_id": task_id,
                "from": from_status,
                "to": "completed",
                "agent_id": agent_id,
            }
            # #k0v13z (design §2.3): the report computed by the UPDATE
            # above rides the push; omitted when the agent sent nothing.
            if row["report_message_id"] is not None:
                payload["report_message_id"] = row["report_message_id"]
            envelope = build_envelope(
                tenant_id=row["tenant_id"],
                sender_agent_id=agent_id,
                recipient_agent_id=agent_id,
                task_id=task_id,
                event_type="task.status.changed",
                payload=payload,
                trace_id=row["trace_id"],
            )
            insert_hub_event(
                conn,
                tenant_id=row["tenant_id"],
                task_id=task_id,
                event_type="task.status.changed",
                envelope=envelope,
            )
            _ledger_status_event(
                conn, tenant_id=row["tenant_id"], task_id=task_id,
                from_status=from_status, to_status="completed",
                actor=agent_id, assignee=agent_id, updated_at=updated_at)
        conn.commit()
        if cur.rowcount > 0:
            _notify_list_view_write(row["tenant_id"])
        return cur.rowcount > 0


def set_task_failure_reason(task_id, reason):
    """Record the most recent failure reason for a task."""
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET failure_reason = ? WHERE task_id = ?",
            (reason, task_id),
        )
        conn.commit()


def clear_failure_reason_and_bump_attempts(task_id):
    """Clear the failure reason and count one performed retry."""
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET failure_reason = NULL, attempt_count = attempt_count + 1 WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()


def get_dispatch_task_id(tenant_id, client_idempotency_key, max_age_days=7):
    """#k0v13z (design §2.4): task id a dispatch key maps to in THIS tenant,
    or None. Scoped by tenant first, so another tenant's identical key is
    never found (no existence leak, T08). Rows older than the 7-day window
    count as absent even before the startup purge removes them."""
    cutoff = _iso_days_ago(max_age_days)
    with connect() as conn:
        row = conn.execute(
            "SELECT task_id FROM task_dispatch_keys "
            "WHERE tenant_id = ? AND client_idempotency_key = ? AND created_at >= ?",
            (tenant_id, client_idempotency_key, cutoff),
        ).fetchone()
        return row["task_id"] if row else None


def purge_task_dispatch_keys_older_than(days: int = 7) -> int:
    """#k0v13z: startup sweep of expired dispatch keys. Only deletes key
    rows; the tasks they pointed at are untouched. Returns rows deleted."""
    cutoff = _iso_days_ago(days)
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM task_dispatch_keys WHERE created_at < ?", (cutoff,)
        )
        conn.commit()
        return cur.rowcount


def _insert_message_row(conn, envelope):
    """INSERT one message + its task.message outbox row on an ALREADY-OPEN
    connection (no commit). Shared by insert_message and the atomic
    dispatch path in insert_task, so both write the same row shape.
    Raises sqlite3.IntegrityError on a duplicate idempotency key."""
    # Normalization layer: direct/republish callers bypassing
    # build_envelope still cannot persist a raw surrogate; cleaning
    # in place keeps the caller's returned message renderable.
    envelope.update(clean_surrogates_deep(envelope))
    conn.execute(
        "INSERT INTO messages (idempotency_key, message_id, event_id, task_id, tenant_id, sender_agent_id, recipient_agent_id, event_type, payload, created_at, context_id, correlation_id, trace_id, protocol, protocol_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            envelope["idempotency_key"],
            envelope["message_id"],
            envelope["event_id"],
            envelope["task_id"],
            envelope["tenant_id"],
            envelope["sender_agent_id"],
            envelope["recipient_agent_id"],
            envelope["event_type"],
            json.dumps(envelope["payload"]),
            envelope["created_at"],
            envelope.get("context_id"),
            envelope.get("correlation_id"),
            envelope.get("trace_id"),
            envelope.get("protocol"),
            envelope.get("protocol_version"),
        ),
    )
    # #yrqyzz: task.message outbox row, same transaction, only on
    # the newly-stored branch (legacy issue 2; design §1.4/§2.4 --
    # stored=False duplicates must never produce a second event).
    insert_hub_event(
        conn,
        tenant_id=envelope["tenant_id"],
        task_id=envelope["task_id"],
        event_type="task.message",
        envelope=envelope,
    )


def insert_task(
    task_id, tenant_id, agent_id, title, status, created_at, updated_at,
    created_by_agent_id=None, trace_id=None, task_class="REQUIRED",
    group_id=None, relayed_from_task_id=None,
    dispatch_key=None, body_envelope=None, level="normal",
    acceptance_criteria="", parent_task_id=None, dispatch_depth=0,
    project_id=None,
):
    """Insert a task and its task.created outbox row in one transaction.

    #k0v13z (whitepaper v1.1 §7.3, design §2.2/§2.4): atomic dispatch.
    When dispatch_key is given, the (tenant_id, dispatch_key) row is
    written FIRST in the same transaction; if the key is already taken by
    a live row, nothing is written and the existing task id is returned
    with stored=False (a retried dispatch, not a new one). When
    body_envelope is given, the task body message and its task.message
    outbox row are written in the same transaction, after task.created,
    so subscribers see created before message. All rows land or none do.

    Returns (task_id, stored). Existing callers ignore the return value.
    """
    with connect() as conn:
        if dispatch_key is not None:
            # An expired row for this key is a new dispatch (7-day window).
            conn.execute(
                "DELETE FROM task_dispatch_keys WHERE tenant_id = ? "
                "AND client_idempotency_key = ? AND created_at < ?",
                (tenant_id, dispatch_key, _iso_days_ago(7)),
            )
            try:
                conn.execute(
                    "INSERT INTO task_dispatch_keys (client_idempotency_key, tenant_id, task_id, created_at) VALUES (?,?,?,?)",
                    (dispatch_key, tenant_id, task_id, created_at),
                )
            except sqlite3.IntegrityError:
                # Lost a race with a concurrent retry of the same dispatch.
                conn.rollback()
                row = conn.execute(
                    "SELECT task_id FROM task_dispatch_keys "
                    "WHERE tenant_id = ? AND client_idempotency_key = ?",
                    (tenant_id, dispatch_key),
                ).fetchone()
                return row["task_id"], False
        conn.execute(
            "INSERT INTO tasks (task_id, tenant_id, agent_id, title, status, created_at, updated_at, created_by_agent_id, trace_id, task_class, group_id, relayed_from_task_id, acceptance_criteria, parent_task_id, dispatch_depth, project_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, tenant_id, agent_id, title, status, created_at, updated_at,
             created_by_agent_id, trace_id, task_class, group_id,
             relayed_from_task_id, acceptance_criteria or "",
             parent_task_id, int(dispatch_depth or 0), project_id),
        )
        # #yrqyzz: task.created in the same transaction as the INSERT
        # (design §1.4; legacy issue 2). Sender = created_by_agent_id when
        # given, else "console" (legacy issue 3; covers operator/tenant-key
        # creation and the un-created-by-agent batch/root-task case).
        from app.messaging import build_envelope

        created_envelope = build_envelope(
            tenant_id=tenant_id,
            sender_agent_id=created_by_agent_id or "console",
            recipient_agent_id=agent_id,
            task_id=task_id,
            event_type="task.created",
            payload={
                "task_id": task_id,
                "agent_id": agent_id,
                "title": title,
                "relayed_from_task_id": relayed_from_task_id,
            },
            trace_id=trace_id,
        )
        insert_hub_event(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="task.created", envelope=created_envelope,
        )
        # #yrqyzz: task.relayed rides the SAME transaction/connection when
        # this task was created by a relay (legacy issue 2 ruling: "共用
        # insert_task 那一次事务", not a second write from the route).
        if relayed_from_task_id is not None:
            relayed_envelope = build_envelope(
                tenant_id=tenant_id,
                sender_agent_id=created_by_agent_id or "console",
                recipient_agent_id=agent_id,
                task_id=relayed_from_task_id,
                event_type="task.relayed",
                payload={
                    "relayed_from": relayed_from_task_id,
                    "new_task_id": task_id,
                    "new_agent_id": agent_id,
                },
                trace_id=trace_id,
            )
            insert_hub_event(
                conn, tenant_id=tenant_id, task_id=relayed_from_task_id,
                event_type="task.relayed", envelope=relayed_envelope,
            )
        # Realtime step 1: dispatch lands in the task ledger and opens a
        # pending delivery the assignee must ACK, same transaction.
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="dispatched",
            actor=created_by_agent_id or "console", recipient=agent_id,
            detail={"title": title, "relayed_from_task_id": relayed_from_task_id,
                    "level": normalize_level(level)},
            idempotency_key=f"dispatch:{tenant_id}:{task_id}",
            created_at=created_at)
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=agent_id, kind="dispatch", ref_id=task_id,
            created_at=created_at, level=level)
        # #k0v13z: the task body rides the same transaction (design §2.2).
        if body_envelope is not None:
            _insert_message_row(conn, body_envelope)
        conn.commit()
        return task_id, True


def get_task(task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    return clean_surrogates_deep(dict(row)) if row else None


def set_task_status(task_id, status, updated_at):
    with connect() as conn:
        row = conn.execute(
            "SELECT tenant_id FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        cur = conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?",
            (status, updated_at, task_id),
        )
        conn.commit()
        if cur.rowcount > 0 and row is not None:
            _notify_list_view_write(row["tenant_id"])


def set_task_archived(task_id, archived_at):
    """#wff3cu: archive/unarchive. archived_at=None restores."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE tasks SET archived_at = ? WHERE task_id = ?",
            (archived_at, task_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_task(task_id):
    """#wff3cu: hard-delete a task and its messages/deliveries/reads.
    The audit log keeps the record; returns False when absent."""
    with connect() as conn:
        row = conn.execute(
            "SELECT tenant_id FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        cur = conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))
        if cur.rowcount == 0:
            conn.rollback()
            return False
        for table in ("messages", "deliveries", "message_reads",
                      "task_dispatch_keys", "group_chat_tasks"):
            cols = {r[1] for r in conn.execute(
                f"PRAGMA table_info({table})").fetchall()}
            if "task_id" in cols:
                conn.execute(
                    f"DELETE FROM {table} WHERE task_id = ?", (task_id,))
        conn.commit()
        if row is not None:
            _notify_list_view_write(row["tenant_id"])
        return True


TERMINAL_TASK_STATUSES = ("completed", "failed", "cancelled")


def update_task_fields(tenant_id, task_id, fields):
    """Edit a non-terminal, unarchived task (tenant-scoped). Fixed
    column allowlist; CAS on archived/terminal so a concurrent
    finish cannot be overwritten. The body is a task.body message,
    appended by the caller, never a column.
    Returns (task, None) or (None, 'not_found'|'terminal')."""
    allowed = {"title", "acceptance_criteria", "agent_id"}
    changes = {k: v for k, v in fields.items() if k in allowed}
    if not changes:
        return None, "not_found"
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (task_id, tenant_id)).fetchone()
        if row is None:
            return None, "not_found"
        if row["archived_at"] or \
                str(row["status"]).lower() in TERMINAL_TASK_STATUSES:
            return None, "terminal"
        sets = ", ".join(f"{k} = ?" for k in changes)
        cur = conn.execute(
            f"UPDATE tasks SET {sets}, updated_at = ?"
            " WHERE task_id = ? AND tenant_id = ?"
            " AND archived_at IS NULL"
            " AND LOWER(status) NOT IN"
            " ('completed','failed','cancelled')",
            tuple(changes.values()) + (now_iso(), task_id, tenant_id))
        moved = cur.rowcount
        conn.commit()
        if moved:
            _notify_list_view_write(tenant_id)
    if not moved:
        return None, "terminal"
    return get_task(task_id), None

def reassign_task(tenant_id, task_id, new_agent_id, *, actor="",
                  reason="", level="normal"):
    """Move a non-terminal task to another agent in the same
    transaction: agent_id flips, status resets to submitted (the new
    assignee has not started), a 'reassigned' ledger row and a fresh
    dispatch delivery for the new assignee land together.
    Returns (task, previous_agent_id) or (None, 'not_found'|
    'terminal'|'same_agent')."""
    now = now_iso()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (task_id, tenant_id)).fetchone()
        if row is None:
            return None, "not_found"
        if str(row["status"]).lower() in TERMINAL_TASK_STATUSES:
            return None, "terminal"
        previous = row["agent_id"]
        if previous == new_agent_id:
            return None, "same_agent"
        cur = conn.execute(
            "UPDATE tasks SET agent_id = ?, status = 'submitted', "
            "updated_at = ? WHERE task_id = ? AND tenant_id = ? "
            "AND LOWER(status) NOT IN ('completed','failed','cancelled')",
            (new_agent_id, now, task_id, tenant_id))
        if cur.rowcount == 0:
            conn.rollback()
            return None, "terminal"
        insert_ledger_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            event_type="reassigned", actor=actor or "console",
            recipient=new_agent_id,
            detail={"from_agent_id": previous,
                    "to_agent_id": new_agent_id,
                    "reason": reason or ""},
            created_at=now)
        create_delivery_in_txn(
            conn, tenant_id=tenant_id, task_id=task_id,
            recipient_agent_id=new_agent_id, kind="dispatch",
            ref_id=f"{task_id}:reassign:{now}", created_at=now,
            level=level, sender_agent_id=actor or "console")
        conn.commit()
        _notify_list_view_write(tenant_id)
    return get_task(task_id), previous


def _encode_task_cursor(created_at, rowid):
    raw = json.dumps([created_at, int(rowid)], separators=(",", ":")).encode()
    return "v1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _resolve_task_cursor(conn, tenant_id, cursor):
    """Composite (created_at,rowid) cursor: carries its sort keys, so
    deleting the cursor row cannot silently truncate paging (B3/B4).
    Legacy bare task_id resolves tenant-scoped; unknown/garbage raises
    ValueError (API maps to 422, truncation stays visible)."""
    if isinstance(cursor, str) and cursor.startswith("v1."):
        try:
            raw = base64.urlsafe_b64decode(cursor[3:] + "=" * (-len(cursor[3:]) % 4))
            created_at, rowid = json.loads(raw)
            if not isinstance(created_at, str) or not isinstance(rowid, int) \
                    or not -(2**63) <= rowid < 2**63:
                raise ValueError
            return created_at, rowid
        except Exception:
            raise ValueError("invalid cursor") from None
    if tenant_id:
        row = conn.execute(
            "SELECT created_at, rowid FROM tasks WHERE task_id = ? AND tenant_id = ?",
            (cursor, tenant_id)).fetchone()
    else:
        row = conn.execute(
            "SELECT created_at, rowid FROM tasks WHERE task_id = ?",
            (cursor,)).fetchone()
    if row is None:
        raise ValueError("invalid cursor")
    return row["created_at"], row["rowid"]


def _task_filter(tenant_id, group_id, participant_agent_id, project_id,
                 before_task_id, conn, query=None):
    conditions, params = [], []
    if tenant_id:
        conditions.append("tenant_id = ?"); params.append(tenant_id)
    if group_id is not None:
        conditions.append("group_id = ?"); params.append(group_id)
    if project_id is not None:
        conditions.append("project_id = ?"); params.append(project_id)
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("tasks"))
        params.extend([participant_agent_id] * 6)
    if query:
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append("(title LIKE ? ESCAPE '\\' OR acceptance_criteria LIKE ? ESCAPE '\\' OR agent_id LIKE ? ESCAPE '\\')")
        params.extend([like] * 3)
    if before_task_id is not None:
        created_at, rowid = _resolve_task_cursor(conn, tenant_id, before_task_id)
        conditions.append("(created_at < ? OR (created_at = ? AND rowid < ?))")
        params.extend([created_at, created_at, rowid])
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    return where, params


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


_TZ_COMPACT = re.compile(r"([+-]\d{2})(\d{2})$")
_TZ_HOUR = re.compile(r"([+-]\d{2})$")


def _iso_epoch_us(value):
    """Exact integer epoch microseconds for a stored ISO timestamp.

    Same normalization caliber as traffic._parse_instant_us (B3):
    surrounding whitespace, space separator, z/Z, +HHMM and +HH
    offsets parse by instant; naive reads as UTC. Unparseable
    -> None (row excluded from incremental pages, as before).
    Integer microseconds: float julianday() quantizes ~40us-1ms
    and cannot parse +HHMM/+HH/space-padded forms at all (NULL),
    which silently dropped rows (B2/B3 root family).
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1:] in ("z", "Z"):
        text = text[:-1] + "+00:00"
    elif len(text) > 10:
        text = _TZ_COMPACT.sub(r"\1:\2", text)
        text = _TZ_HOUR.sub(r"\1:00", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    delta = parsed.astimezone(timezone.utc) - _EPOCH
    return (delta.days * 86400 + delta.seconds) * 1_000_000 \
        + delta.microseconds


# B4: epoch-microsecond value computed in SQL (see list_tasks)
# so incremental pages are bounded by LIMIT in the database,
# never fetched whole into Python. SQL caliber mirrors
# _iso_epoch_us: trim, z/Z, +HHMM, +HH normalization, then
# strftime('%s') seconds (tz-aware, naive=UTC) plus exact
# fractional microseconds. Unparseable -> NULL -> excluded.
_EPOCH_US_NORM_SQL = """
CASE
  WHEN substr(trim(updated_at), -1) IN ('z', 'Z')
    THEN substr(trim(updated_at), 1,
                length(trim(updated_at)) - 1) || '+00:00'
  WHEN length(trim(updated_at)) > 10
       AND trim(updated_at) GLOB '*[+-][0-9][0-9][0-9][0-9]'
    THEN substr(trim(updated_at), 1,
                length(trim(updated_at)) - 2) || ':' ||
         substr(trim(updated_at), -2)
  WHEN length(trim(updated_at)) > 10
       AND trim(updated_at) GLOB '*[+-][0-9][0-9]'
    THEN trim(updated_at) || ':00'
  ELSE trim(updated_at)
END
"""
_EPOCH_US_SQL = """
CASE WHEN strftime('%s', _norm) IS NULL THEN NULL ELSE
  CAST(strftime('%s', _norm) AS INTEGER) * 1000000 +
  CASE WHEN instr(_norm, '.') = 0 THEN 0 ELSE
    CAST(substr(_frac, 1, _digits) AS INTEGER) *
    CASE _digits WHEN 0 THEN 0 WHEN 1 THEN 100000
      WHEN 2 THEN 10000 WHEN 3 THEN 1000 WHEN 4 THEN 100
      WHEN 5 THEN 10 ELSE 1 END
  END
END
"""
_EPOCH_US_DIGITS_SQL = """
CASE
  WHEN substr(_frac, 1, 1) NOT GLOB '[0-9]' THEN 0
  WHEN substr(_frac, 2, 1) NOT GLOB '[0-9]' THEN 1
  WHEN substr(_frac, 3, 1) NOT GLOB '[0-9]' THEN 2
  WHEN substr(_frac, 4, 1) NOT GLOB '[0-9]' THEN 3
  WHEN substr(_frac, 5, 1) NOT GLOB '[0-9]' THEN 4
  WHEN substr(_frac, 6, 1) NOT GLOB '[0-9]' THEN 5
  ELSE 6
END
"""


def list_tasks(tenant_id=None, group_id=None, participant_agent_id=None, project_id=None, limit=200, before_task_id=None, with_cursor=False, updated_after=None, query=None):
    with connect() as conn:
        where, params = _task_filter(tenant_id, group_id, participant_agent_id,
                                     project_id, before_task_id, conn, query=query)
        if updated_after is not None:
            # #jty691 M2/B2/B4: (epoch_us, task_id) composite,
            # ascending; same-instant rows neither dropped nor
            # repeated, microsecond differences included. The
            # exact integer comparison, sort and LIMIT all run
            # in SQL: Python receives at most lim rows however
            # old the cursor is (no unbounded fetchall).
            first = updated_after[0]
            cursor_us = first if isinstance(first, int) \
                and not isinstance(first, bool) \
                else _iso_epoch_us(first)
            if cursor_us is None:
                raise ValueError("invalid updated_after cursor")
            lim = max(1, min(int(limit or 50), 1000))
            # Nested selects build _norm -> _frac -> _digits ->
            # _epoch_us in SQL; final LIMIT bounds rows fetched.
            sql = (
                "SELECT * FROM ("
                "SELECT *, "
                f"({_EPOCH_US_SQL}) AS _epoch_us FROM ("
                "SELECT *, "
                f"({_EPOCH_US_DIGITS_SQL}) AS _digits FROM ("
                "SELECT *, "
                "substr(_norm, instr(_norm, '.') + 1) AS _frac "
                "FROM ("
                "SELECT *, rowid AS _rowid, "
                f"({_EPOCH_US_NORM_SQL}) AS _norm "
                f"FROM tasks{where})))) "
                "WHERE _epoch_us IS NOT NULL AND "
                "(_epoch_us > ? OR "
                "(_epoch_us = ? AND task_id > ?)) "
                "ORDER BY _epoch_us, task_id LIMIT ?")
            rows = conn.execute(
                sql,
                tuple(params) + (cursor_us, cursor_us,
                                 updated_after[1], lim)).fetchall()
        elif limit is None:
            rows = conn.execute(
                f"SELECT *, rowid AS _rowid FROM tasks{where} ORDER BY created_at, rowid",
                tuple(params)).fetchall()
        else:
            limit = max(1, min(int(limit), 1000))
            rows = conn.execute(
                f"SELECT * FROM (SELECT *, rowid AS _rowid FROM tasks{where} "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?) "
                "ORDER BY created_at, _rowid",
                tuple(params) + (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        rowid = d.pop("_rowid", None)
        for _helper in ("_norm", "_frac", "_digits", "_epoch_us"):
            d.pop(_helper, None)
        if with_cursor:
            d["_cursor"] = _encode_task_cursor(d.get("created_at"), rowid)
        out.append(clean_surrogates_deep(d))
    return out


def count_tasks_filtered(tenant_id=None, group_id=None,
                         participant_agent_id=None, project_id=None,
                         before_task_id=None, query=None):
    """Total for GET /tasks contract; before cursor counts remaining."""
    with connect() as conn:
        where, params = _task_filter(tenant_id, group_id, participant_agent_id,
                                     project_id, before_task_id, conn, query=query)
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM tasks{where}", tuple(params)).fetchone()
    return int(row["n"])

def count_active_tasks(tenant_id=None, participant_agent_id=None):
    """Badge count without shipping the task list (latency fix).

    Same visibility口径 as list_tasks: tenant scope, plus the
    participant clause for agent credentials. Counts the whole
    table (list_tasks is capped at the most recent 200, so the
    old client-side badge undercounted beyond that). Active =
    unarchived submitted/working, matching the app badge.
    """
    conditions = ["archived_at IS NULL",
                  "status IN ('submitted', 'working')"]
    params = []
    if tenant_id:
        conditions.append("tenant_id = ?")
        params.append(tenant_id)
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("tasks"))
        params.extend([participant_agent_id] * 6)
    where = " WHERE " + " AND ".join(conditions)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT status, COUNT(*) AS count FROM tasks{where} "
            "GROUP BY status",
            tuple(params),
        ).fetchall()
    counts = {r["status"]: r["count"] for r in rows}
    return {
        "active": counts.get("submitted", 0) + counts.get("working", 0),
        "submitted": counts.get("submitted", 0),
        "working": counts.get("working", 0),
    }


def now_iso() -> str:
    from app.messaging import now_iso as _now_iso
    return _now_iso()


# --- Group chat v0.1 (split to storage/group_chats.py) ---
from app.storage.group_chats import (  # noqa: F401,E402
    GROUP_CHAT_COLUMNS,
    _group_chat_row,
    _group_message_row,
    _list_view_hooks,
    register_list_view_hook,
    _notify_list_view_write,
    insert_group_chat,
    get_group_chat,
    get_group_chat_by_key,
    list_group_chats,
    update_group_chat,
    list_group_chat_members,
    add_group_chat_member,
    remove_group_chat_member,
    insert_group_message,
    get_group_message,
    get_group_message_by_key,
    list_group_messages,
    update_group_message_deliveries,
    insert_group_chat_task,
    get_group_chat_task,
    is_group_chat_task,
    is_group_chat_task_member,
    list_group_chat_tasks,
    list_group_chat_members_for,
    list_group_chat_tasks_for,
    get_agents_for,
    get_tasks_for,
    list_assignee_reply_messages_for,
    parse_message_payload,
    last_group_entries_for,
    find_open_group_chat_task,
)
class ThirdPartyParticipantError(Exception):
    pass


def insert_message(envelope, direct_guard_agent_id=None):
    """Insert a message. Returns True if inserted, False if the
    idempotency key already exists (duplicate delivery).

    A row stored under the key's legacy (pre-encoding) form is the same
    message: its key is moved to the encoded form in place (same row, same
    message_id) and False is returned, so the caller fetches that row."""
    from app.messaging import legacy_form_of_key

    envelope.update(clean_surrogates_deep(envelope))
    key = envelope["idempotency_key"]
    legacy = legacy_form_of_key(key)
    with connect() as conn:
        if direct_guard_agent_id is not None:
            conn.execute("BEGIN IMMEDIATE")
            dup = conn.execute(
                "SELECT 1 FROM messages WHERE idempotency_key IN (?, ?)",
                (key, legacy)).fetchone()
            if dup:
                conn.rollback()
                return False
            rows = conn.execute(
                "SELECT sender_agent_id, recipient_agent_id FROM messages"
                " WHERE task_id = ?", (envelope["task_id"],)).fetchall()
            parties = {envelope["recipient_agent_id"]}
            for row in rows:
                parties.add(row[0]); parties.add(row[1])
            trow = conn.execute(
                "SELECT agent_id, created_by_agent_id FROM tasks"
                " WHERE task_id = ?", (envelope["task_id"],)).fetchone()
            if trow:
                parties.add(trow[0]); parties.add(trow[1])
            parties = {i for i in parties if i}
            if not parties <= {"console", direct_guard_agent_id}:
                conn.rollback()
                raise ThirdPartyParticipantError(
                    "task has third-party participants")
        if legacy != key:
            try:
                cur = conn.execute(
                    "UPDATE messages SET idempotency_key = ? WHERE idempotency_key = ?",
                    (key, legacy),
                )
            except sqlite3.IntegrityError:
                # Both forms exist; the row under the encoded key is the original.
                return False
            if cur.rowcount > 0:
                conn.commit()
                return False
        try:
            _insert_message_row(conn, envelope)
            # Realtime step 1: a stored message is a push the recipient
            # ACKs (receipt or delivery ACK); ledger keeps the chain.
            insert_ledger_in_txn(
                conn, tenant_id=envelope["tenant_id"],
                task_id=envelope["task_id"], event_type="message",
                actor=envelope["sender_agent_id"],
                recipient=envelope["recipient_agent_id"],
                detail={"message_id": envelope["message_id"],
                        "message_event_type": envelope["event_type"],
                        "level": normalize_level(envelope.get("level"))},
                idempotency_key=f"message:{envelope['message_id']}",
                created_at=envelope.get("created_at"))
            # Replying is proof of receipt: implicitly ACK the sender's
            # pending deliveries on this task so retries stop (owner
            # 2026-12-14 ledger noise after replies).
            if envelope["sender_agent_id"] not in (None, "", "console"):
                ack_deliveries_for_task_in_txn(
                    conn, tenant_id=envelope["tenant_id"],
                    task_id=envelope["task_id"],
                    recipient_agent_id=envelope["sender_agent_id"],
                    via="reply")
            if envelope["recipient_agent_id"] != envelope["sender_agent_id"]:
                create_delivery_in_txn(
                    conn, tenant_id=envelope["tenant_id"],
                    task_id=envelope["task_id"],
                    recipient_agent_id=envelope["recipient_agent_id"],
                    kind="message", ref_id=envelope["message_id"],
                    created_at=envelope.get("created_at"),
                    level=envelope.get("level") or "normal",
                    sender_agent_id=envelope.get("sender_agent_id") or "")
            conn.commit()
            _notify_list_view_write(envelope["tenant_id"])
            return True
        except sqlite3.IntegrityError:
            return False


def get_message_by_key(idempotency_key):
    """Exact key first, then its legacy (pre-encoding) form, so a row stored
    before key components were percent-encoded is still found."""
    from app.messaging import legacy_form_of_key

    legacy = legacy_form_of_key(idempotency_key)
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM messages WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if not row and legacy != idempotency_key:
            row = conn.execute(
                "SELECT * FROM messages WHERE idempotency_key = ?",
                (legacy,),
            ).fetchone()
    if not row:
        return None
    d = clean_surrogates_deep(dict(row))
    d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
    return d


def get_message_by_id(message_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM messages WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    if not row:
        return None
    d = clean_surrogates_deep(dict(row))
    d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
    return d


def record_receipt(message_id, recipient_agent_id, tenant_id, received_at):
    """Record a delivery receipt. Returns True if recorded, False if this
    recipient already receipted the message (duplicate receipt is a no-op,
    same at-least-once rule as duplicate deliveries)."""
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO message_receipts VALUES (?,?,?,?)",
                (message_id, recipient_agent_id, tenant_id, received_at),
            )
            # A receipt IS the delivery ACK for that message (idempotent:
            # this whole block only runs for the first receipt).
            msg = conn.execute(
                "SELECT task_id FROM messages WHERE message_id = ?",
                (message_id,)).fetchone()
            if msg is not None:
                did = delivery_id_for(tenant_id, "message", message_id,
                                      recipient_agent_id)
                conn.execute(
                    "UPDATE deliveries SET status = 'acked', acked_at = ?, "
                    "next_retry_at = NULL, updated_at = ? "
                    "WHERE delivery_id = ? AND status != 'acked'",
                    (received_at, received_at, did))
                insert_ledger_in_txn(
                    conn, tenant_id=tenant_id, task_id=msg["task_id"],
                    event_type="ack", actor=recipient_agent_id,
                    recipient=recipient_agent_id,
                    detail={"delivery_id": did, "kind": "message",
                            "ref_id": message_id, "via": "receipt"},
                    idempotency_key=f"ack:{did}", created_at=received_at)
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def get_receipt(message_id):
    with connect() as conn:
        # Pin the selection rule: schema allows one row per recipient,
        # so a multi-recipient message resolves to the lowest
        # recipient_agent_id, matching list_messages (#337 B1).
        row = conn.execute(
            "SELECT * FROM message_receipts WHERE message_id = ? "
            "ORDER BY recipient_agent_id LIMIT 1",
            (message_id,),
        ).fetchone()
    return dict(row) if row else None


def list_messages(task_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT rowid AS seq, * FROM messages WHERE task_id = ? ORDER BY created_at, rowid",
            (task_id,),
        ).fetchall()
        # Receipts in one query on the same connection: the old
        # per-message get_receipt borrowed a pool connection per row
        # (Hub hemostasis round 4, GET /tasks/{id}/messages was the
        # top borrow route after round 2).
        receipts = {}
        ids = [r["message_id"] for r in rows]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for rr in conn.execute(
                    f"SELECT * FROM message_receipts "
                    f"WHERE message_id IN ({marks}) "
                    f"ORDER BY message_id, recipient_agent_id", chunk):
                # First-wins: multi-recipient rows resolve to the
                # lowest recipient_agent_id, as get_receipt does;
                # last-wins flipped the observable choice (#337 B1).
                receipts.setdefault(rr["message_id"], dict(rr))
    out = []
    first_at = None
    agent_steps = 0
    for r in rows:
        # F6r-residual: tolerate already-stored poison (a surrogate
        # message persisted before this fix) instead of 500ing the
        # whole list on render.
        d = clean_surrogates_deep(dict(r))
        d["payload"] = _sanitize_nonfinite(
            clean_surrogates_deep(loads_stored_json(
                d["payload"], {"_unparseable_payload": True})))
        # Delivery receipt, if the recipient has confirmed receipt.
        d["receipt"] = receipts.get(d["message_id"])
        # Reply meta for the bubble footer (owner 2026-12-14: steps /
        # duration must be real, not "未知"): steps = agent messages
        # in this task up to and including this one; duration =
        # seconds from the task's first message to this one. An
        # agent-reported payload steps/duration_seconds wins.
        try:
            created = datetime.fromisoformat(
                str(d["created_at"]).replace("Z", "+00:00"))
            if created.tzinfo is None:
                # Agent envelopes may carry naive ISO times; treat as
                # UTC so mixed rows never crash the whole list.
                created = created.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            created = None
        if first_at is None:
            first_at = created
        if d.get("sender_agent_id") not in (None, "", "console"):
            agent_steps += 1
        duration = None
        if created is not None and first_at is not None:
            duration = max(0, int((created - first_at).total_seconds()))
        payload = d["payload"] if isinstance(d["payload"], dict) else {}
        # #malx5y: label provenance. Hub-derived steps are agent
        # message count, not tool steps, and Hub-derived duration is
        # elapsed time including waiting; only agent-reported payload
        # values may be shown as 步骤/用时.
        steps = payload.get("steps")
        steps_source = "reported"
        if not isinstance(steps, int) or isinstance(steps, bool) \
                or steps > MAX_REPORTED_STEPS:
            steps = agent_steps
            steps_source = "messages"
        steps = max(0, steps)
        reported = payload.get("duration_seconds")
        duration_source = "elapsed"
        # Non-finite floats (NaN/Inf, incl. JSON NaN/1e400) must fall
        # back to elapsed: int() on them raises and would brick the
        # whole message list. Ints are always finite; isfinite() on a
        # huge int itself raises OverflowError, so only floats check.
        # Huge ints above the cap also fall back (F2): emitted raw
        # they decode as Infinity in Dart and crash the client list.
        if isinstance(reported, (int, float)) and not isinstance(
                reported, bool) and (
                isinstance(reported, int) or math.isfinite(reported)) \
                and reported <= MAX_REPORTED_DURATION_SECONDS:
            duration = max(0, int(reported))
            duration_source = "reported"
        d["meta"] = {"steps": steps, "duration_seconds": duration,
                     "steps_source": steps_source,
                     "duration_source": duration_source}
        out.append(d)
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()






# --- Global search (GET /search) -------------------------------------------
#
# Read-only LIKE search across tasks (title + task.body text), task
# messages and group-chat messages. Isolation mirrors the read routes:
# tenant key = whole tenant; agent key = tasks it participates in
# (assignee / creator / message sender or recipient, same rule as
# list_tasks) and group chats it is a current member of. Deleted group
# chats (status != 'active') never surface. Message text is read from
# the payload's text-like fields only, so a query never matches JSON
# keys or ids inside the payload. LIKE wildcards in the query are
# escaped by the caller (app.search) and matched literally with
# ESCAPE '\'; Chinese substrings match as-is.

def _message_text_expr(alias):
    parts = []
    for field in ("text", "body", "summary", "message"):
        extract = f"json_extract({alias}.payload, '$.{field}')"
        parts.append(f"CASE WHEN typeof({extract}) = 'text' THEN {extract} END")
    return (f"CASE WHEN json_valid({alias}.payload) "
            f"THEN COALESCE({', '.join(parts)}) END")


def _task_participant_clause(alias):
    # Group-mapped tasks: current members only (removed members lose
    # access except own assigned copy); other tasks: assignee,
    # creator, or message party. 6 placeholders, same agent id.
    return (
        f"(({alias}.agent_id = ? AND EXISTS (SELECT 1 FROM group_chat_tasks gct0"
        f" WHERE gct0.task_id = {alias}.task_id))"
        f" OR (EXISTS (SELECT 1 FROM group_chat_tasks gct"
        f" JOIN group_chat_members gcm ON gcm.chat_id = gct.chat_id"
        f" WHERE gct.task_id = {alias}.task_id AND gcm.agent_id = ?"
        " AND gcm.status = 'member'))"
        f" OR (NOT EXISTS (SELECT 1 FROM group_chat_tasks gct2"
        f" WHERE gct2.task_id = {alias}.task_id)"
        f" AND ({alias}.agent_id = ? OR {alias}.created_by_agent_id = ?"
        f" OR EXISTS (SELECT 1 FROM messages pm"
        f" WHERE pm.task_id = {alias}.task_id"
        " AND (pm.sender_agent_id = ? OR pm.recipient_agent_id = ?)))))"
    )


def search_tasks(tenant_id, pattern, participant_agent_id=None, limit=20):
    """Tasks whose title or task.body text matches `pattern` (a LIKE
    pattern with ESCAPE '\\'). body_text is the earliest body, or the
    earliest matching body when the match is in a later appended body,
    so the snippet can show the hit."""
    text = _message_text_expr("m")
    conditions = [
        "t.tenant_id = ?",
        # A group message fans out to one dispatch task per member with
        # the message text in title + body; those copies are searched
        # once as group_message, not once per member as tasks. Handoff
        # tasks are real work and stay. Replies on dispatch tasks still
        # surface under task_message.
        "NOT EXISTS (SELECT 1 FROM group_chat_tasks gct"
        " WHERE gct.task_id = t.task_id AND gct.kind = 'dispatch')",
        "(t.title LIKE ? ESCAPE '\\' OR EXISTS ("
        "SELECT 1 FROM messages m WHERE m.task_id = t.task_id"
        " AND m.tenant_id = t.tenant_id AND m.event_type = 'task.body'"
        f" AND {text} LIKE ? ESCAPE '\\'))",
    ]
    params = [pattern, tenant_id, pattern, pattern]
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("t"))
        params.extend([participant_agent_id] * 6)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT t.task_id, t.title, t.status, t.agent_id,"
            " t.created_by_agent_id, t.created_at, t.updated_at,"
            f" (SELECT {text} FROM messages m"
            "  WHERE m.task_id = t.task_id AND m.tenant_id = t.tenant_id"
            "  AND m.event_type = 'task.body'"
            f"  ORDER BY ({text} LIKE ? ESCAPE '\\') DESC,"
            "  m.created_at, m.rowid LIMIT 1) AS body_text"
            f" FROM tasks t WHERE {' AND '.join(conditions)}"
            " ORDER BY t.updated_at DESC, t.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


# --- Secret vault rows (split to storage/secrets.py) ---
from app.storage.secrets import (  # noqa: F401,E402
    _SECRET_META_COLS,
    SECRET_EXPIRY_KEEP,
    upsert_secret,
    get_secret,
    list_secrets,
    list_secret_key_ids,
    delete_secret,
    rename_secret,
    get_secret_vault_meta,
    get_secrets_snapshot,
    transact_secrets,
    set_secret_grants,
    list_secret_grants,
    list_all_secret_grants,
    list_granted_secrets,
    get_granted_secret,
    update_secret_ciphertext,
    SECRET_REMINDER_COLUMNS,
    update_secret_expiry,
    claim_secret_expiry_reminders,
    update_secret_metadata,
    set_secret_enabled,
    list_secret_grants_detailed,
    list_all_secret_grants_detailed,
    set_secret_grant_expiry,
    remove_secret_grant,
    touch_secret_access,
)


def search_task_messages(tenant_id, pattern, participant_agent_id=None,
                         limit=20):
    """Task messages (task.body excluded: the body is searched as part
    of its task, so it never shows up twice) whose text matches."""
    text = _message_text_expr("m")
    conditions = [
        "m.tenant_id = ?",
        "t.tenant_id = ?",
        "m.event_type != 'task.body'",
        f"{text} LIKE ? ESCAPE '\\'",
    ]
    params = [tenant_id, tenant_id, pattern]
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("t"))
        params.extend([participant_agent_id] * 6)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT m.message_id, m.task_id, m.event_type,"
            " m.sender_agent_id, m.recipient_agent_id, m.created_at,"
            f" {text} AS text, t.title AS task_title, t.status AS task_status"
            " FROM messages m JOIN tasks t ON t.task_id = m.task_id"
            f" WHERE {' AND '.join(conditions)}"
            " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


def search_group_messages(tenant_id, pattern, member_agent_id=None,
                          limit=20):
    """Group-chat messages in active chats of this tenant; an agent key
    only sees chats it is a current member of (same rule as list/get)."""
    conditions = [
        "gm.tenant_id = ?",
        "gc.tenant_id = ?",
        "gc.status = 'active'",
        "gm.text LIKE ? ESCAPE '\\'",
    ]
    params = [tenant_id, tenant_id, pattern]
    if member_agent_id is not None:
        conditions.append(
            "EXISTS (SELECT 1 FROM group_chat_members gcm"
            " WHERE gcm.chat_id = gm.chat_id AND gcm.agent_id = ?"
            " AND gcm.status = 'member')"
        )
        params.append(member_agent_id)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT gm.group_message_id, gm.chat_id, gm.sender_agent_id,"
            " gm.text, gm.created_at, gc.name AS chat_name"
            " FROM group_messages gm"
            " JOIN group_chats gc ON gc.chat_id = gm.chat_id"
            f" WHERE {' AND '.join(conditions)}"
            " ORDER BY gm.created_at DESC, gm.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


# --- Memories/adapters/runners/handoffs/inbox (split to storage/memories_tail.py) ---
from app.storage.memories_tail import (  # noqa: F401,E402
    _MEMORY_COLUMNS,
    _ADAPTER_COLUMNS,
    _HIGH_PRIORITY_EVENTS,
    insert_memory,
    get_memory,
    memory_owner_tenant,
    list_memories,
    update_memory_row,
    delete_memory,
    insert_memory_revision,
    list_memory_revisions,
    get_memory_revision,
    insert_memory_op,
    list_memory_ops,
    update_memory_op,
    upsert_agent_adapter,
    get_agent_adapter,
    list_agent_adapters,
    insert_adapter_run,
    get_adapter_run,
    list_adapter_runs,
    update_adapter_run,
    complete_adapter_run,
    claim_adapter_run,
    _runner_row_to_dict,
    upsert_agent_runner,
    get_agent_runner,
    list_agent_runners,
    touch_agent_runner,
    _handoff_row_to_dict,
    insert_task_handoff,
    list_task_handoffs,
    inbox_unread,
    inbox_mark_read,
    inbox_mark_unread,
)


# --- Blackboard + projects (split to storage/blackboard_projects.py) ---
from app.storage.blackboard_projects import (  # noqa: F401,E402
    _blackboard_row_to_dict,
    get_blackboard_post,
    get_blackboard_by_idempotency_key,
    count_pinned_blackboard_posts,
    list_active_tasks,
    set_task_project,
    _insert_blackboard_event,
    insert_blackboard_post,
    list_blackboard_posts,
    set_blackboard_pinned,
    update_blackboard_post,
    delete_blackboard_post,
    _hydrate_project,
    create_project,
    existing_agent_ids,
    list_projects,
    set_project_order,
    get_project,
    update_project,
    delete_project,
)


# --- Workflow rows (split to storage/workflows.py) ---
from app.storage.workflows import (  # noqa: F401,E402
    WORKFLOW_RUN_COLUMNS,
    WORKFLOW_STEP_COLUMNS,
    insert_workflow_run,
    insert_workflow_template,
    get_workflow_template,
    list_workflow_templates,
    delete_workflow_template,
    get_workflow_run,
    delete_workflow_run,
    get_workflow_run_by_key,
    list_workflow_runs,
    get_workflow_step,
    list_workflow_steps,
    _conditional_update,
    update_workflow_run,
    update_workflow_step,
)


# --- Task ledger + delivery ACK (split to storage/ledger_delivery.py) ---
from app.storage.ledger_delivery import (  # noqa: F401,E402
    _ledger_now,
    ack_retry_base_seconds,
    ack_max_attempts,
    ack_backoff_seconds,
    _plus_seconds,
    insert_ledger_in_txn,
    record_ledger,
    list_task_ledger,
    delivery_id_for,
    WAKE_LEVELS,
    normalize_level,
    REPLY_DEADLINE_SECONDS,
    REPLY_STATES,
    create_delivery_in_txn,
    create_delivery,
    get_delivery,
    _INT64_MIN,
    _INT64_MAX,
    _int64_cursor,
    list_deliveries,
    count_deliveries_filtered,
    prune_deliveries,
    watch_deliveries,
    count_pending_deliveries,
    ack_delivery,
    ack_deliveries_for_task_in_txn,
    due_deliveries,
    mark_delivery_retry,
    mark_delivery_undelivered,
    mark_replied_for_task,
    correct_reply_state,
    urgent_reply_candidates,
    delivery_cursor_gone,
    delivery_health,
    dual_run_reconcile,
    claim_delivery_stage,
    escalate_delivery,
)

# --- Connectors (split to storage/connectors.py) ---
from app.storage.connectors import (  # noqa: F401,E402
    _insert_tenant_level_hub_event,
    insert_connector,
    get_connector,
    list_connectors,
    set_connector_status,
    CONNECTOR_EDITABLE_COLUMNS,
    search_connectors,
    update_connector,
    delete_connector,
    record_connector_check,
)

# --- Identity binding rows (split to storage/identity.py) ---
from app.storage.identity import (  # noqa: F401,E402
    IDENTITY_VENDORS,
    _effective_valid_row,
    _binding_status,
    _latest_bound_binding,
    bind_login_identity,
    get_login_identity_binding,
    list_login_identity_bindings,
    release_login_identity,
)

# --- Artifacts (split to storage/artifacts.py) ---
from app.storage.artifacts import (  # noqa: F401,E402
    insert_artifact,
    get_artifact,
    list_artifacts_for_task,
    insert_artifact_chunk,
    list_artifact_chunks,
    set_artifact_status_cas,
)

# --- T13 Agent Card (split to storage/agent_card.py) ---
from app.storage.agent_card import (  # noqa: F401,E402
    insert_agent_card_key,
    get_agent_card_key,
    revoke_agent_card_key,
    list_agent_card_keys,
    insert_agent_card,
    get_agent_card,
    set_agent_card_state,
)

# --- Push/webhook rows (split to storage/push_webhook.py) ---
from app.storage.push_webhook import (  # noqa: F401,E402
    insert_push_config,
    get_push_config,
    delete_push_config,
    insert_webhook_key,
    get_webhook_key,
    revoke_webhook_key,
    list_webhook_keys,
    insert_delivered_event,
    get_delivered_event,
)


# --- Fleet board rows (split to storage/fleet_board.py) ---
from app.storage.fleet_board import (  # noqa: F401,E402
    get_fleet_board,
    list_fleet_board_tenants,
    save_fleet_board,
    HEARTBEAT_HISTORY_KEEP_PER_ROLE,
    insert_heartbeat_history_in_txn,
    list_heartbeat_history,
    insert_fleet_action_approval,
    get_fleet_action_approval,
    list_fleet_action_approvals,
    consume_approval_in_txn,
    insert_fleet_task_link,
    list_fleet_task_links,
    get_fleet_task_link_for_hub,
    get_fleet_task_link_for_fleet,
    get_fleet_action_approval_by_card,
)


# --- Shared file rows (split to storage/shared_files_rows.py) ---
from app.storage.shared_files_rows import (  # noqa: F401,E402
    SharedFileQuotaError,
    shared_files_usage,
    insert_shared_file,
    get_shared_file,
    list_shared_files,
    search_shared_files,
    rename_shared_file,
    delete_shared_file,
)

# --- Audit log rows (split to storage/audit_rows.py) ---
from app.storage.audit_rows import (  # noqa: F401,E402
    audit_head,
    _parse_audit_detail,
    get_audit_entry,
    list_audit_from_seq,
    append_audit,
    append_audit_transaction,
    last_audit_hash,
    _agent_audit_visibility,
    list_audit_for_target,
    list_audit,
)

# --- Hub events (split to storage/hub_events.py) ---
from app.storage.hub_events import (  # noqa: F401,E402
    insert_hub_event,
    insert_hub_event_standalone,
    get_max_hub_event_seq,
    list_hub_events_after,
    hub_event_seq_is_outside_retention,
    purge_hub_events_older_than,
    _iso_days_ago,
)


# --- Agent wake channels (split to storage/wake_channels.py) ---
from app.storage.wake_channels import (  # noqa: F401,E402
    get_wake_channel,
    upsert_wake_channel,
    record_wake_result,
)


# --- Tunnel connect codes + issued agent keys (split to storage/connect_codes.py) ---
from app.storage.connect_codes import (  # noqa: F401,E402
    create_connect_code,
    find_issued_agent_key,
    has_issued_agent_key,
    record_dispatch_log,
    count_recent_dispatches,
    register_nexus_proof,
    latest_nexus_proof,
    disconnect_agent,
    cancel_pending_connection,
    revoke_issued_agent_keys,
    redeem_connect_code,
)
