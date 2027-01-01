"""SCHEMA SQL part 1 of 3, moved verbatim from app/storage/__init__.py.

Concatenated in order by app.storage as SCHEMA; do not reorder.
"""
SCHEMA_PART_1 = """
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
"""
