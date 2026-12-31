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

from app.storage import *  # noqa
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


# --- Agent + capabilities storage rows (split to storage/agents_capabilities.py) ---
