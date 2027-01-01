MODES = ("parallel", "review", "relay", "commander", "review_flow")


def _is_context_entry(item):
    # Entries are consumed as e["text"] (len/join); a stored dict
    # without a str text is element poison, filtered at loads.
    return isinstance(item, dict) and isinstance(item.get("text"), str)
GOAL_MAX_LENGTH = 4000
INSTRUCTION_MAX_LENGTH = 2000
CONTEXT_TEXT_MAX_LENGTH = 4000
CONTEXT_MAX_ENTRIES = 100
CONTEXT_MAX_CHARS = 32000
OUTCOME_TEXT_MAX_LENGTH = 4000
TERMINAL = ("completed", "failed", "cancelled")
logger = logging.getLogger("agent_fleet_hub.group_collab")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS group_shared_context (
    chat_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    entries_json TEXT NOT NULL DEFAULT '[]',
    updated_by TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS group_shared_context_ops (
    chat_id TEXT NOT NULL,
    client_idempotency_key TEXT NOT NULL,
    op TEXT NOT NULL,
    result_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (chat_id, client_idempotency_key)
);
CREATE TABLE IF NOT EXISTS group_collab_runs (
    run_id TEXT PRIMARY KEY,
    chat_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    goal TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    client_idempotency_key TEXT NOT NULL,
    created_by TEXT,
    failure_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (chat_id, client_idempotency_key)
);
CREATE TABLE IF NOT EXISTS group_collab_confirmations (
    fingerprint TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    instance TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS group_collab_steps (
    run_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    role TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    instruction TEXT,
    dispatch_claimed_at TEXT,
    PRIMARY KEY (run_id, step_index)
);
"""


def _ensure(conn):
    conn.executescript(_SCHEMA)
    # Databases created by the first head lack failure_reason.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(group_collab_runs)")}
    if "failure_reason" not in cols:
        try:
            conn.execute(
                "ALTER TABLE group_collab_runs ADD COLUMN failure_reason TEXT")
        except sqlite3.OperationalError:
            pass  # concurrent reconcile migrated first
    # Dispatch claim stamp (stop/reconcile race fix): a step is claimed
    # pending -> dispatching before its task is created, so a stop
    # landing mid-dispatch can cancel the claim and the finalize CAS
    # then refuses to resurrect the step.
    step_cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(group_collab_steps)")}
    if "dispatch_claimed_at" not in step_cols:
        try:
            conn.execute(
                "ALTER TABLE group_collab_steps "
                "ADD COLUMN dispatch_claimed_at TEXT")
        except sqlite3.OperationalError:
            pass  # concurrent reconcile migrated first


def _chat(tenant_id, chat_id, auth):
    return gc._get_chat_or_404(tenant_id, chat_id, gc._acting_agent_id(auth))


