"""SCHEMA SQL part 3 of 3, moved verbatim from app/storage/__init__.py.

Concatenated in order by app.storage as SCHEMA; do not reorder.
"""
SCHEMA_PART_3 = """-- Realtime step 1 (0.1.65): one task ledger chain + delivery ACK/retry.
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
