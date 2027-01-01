"""SCHEMA SQL part 2 of 3, moved verbatim from app/storage/__init__.py.

Concatenated in order by app.storage as SCHEMA; do not reorder.
"""
SCHEMA_PART_2 = """CREATE TABLE IF NOT EXISTS agent_cards (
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
"""
