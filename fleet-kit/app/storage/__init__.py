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


# SCHEMA SQL moved verbatim to storage/schema_part{1,2,3}.py
# (big-file split); concatenated in order, byte-identical.
from app.storage.schema_part1 import SCHEMA_PART_1
from app.storage.schema_part2 import SCHEMA_PART_2
from app.storage.schema_part3 import SCHEMA_PART_3

SCHEMA = SCHEMA_PART_1 + SCHEMA_PART_2 + SCHEMA_PART_3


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


from app.storage.schema import init_db  # noqa: F401,E402
from app.storage.agents_capabilities import (  # noqa: F401,E402
    _replace_capabilities_in_txn,
    replace_capabilities,
    capability_rows,
    capability_names_map,
    insert_agent,
    get_agent,
    _AGENT_ORDER,
    list_agents,
    set_agent_order,
    _revoke_unused_connect_codes,
    set_agent_status,
    update_agent_profile,
)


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


# --- Task core + agent heartbeat storage rows (split to storage/task_core.py) ---
from app.storage.task_core import (  # noqa: F401,E402
    record_agent_heartbeat,
    set_agent_last_seen,
    _LEDGER_STATUS_EVENT,
    _ledger_status_event,
    set_task_status_atomic,
    complete_task_with_report,
    set_task_failure_reason,
    clear_failure_reason_and_bump_attempts,
    get_dispatch_task_id,
    purge_task_dispatch_keys_older_than,
    _insert_message_row,
    insert_task,
    get_task,
    set_task_status,
    set_task_archived,
    delete_task,
    TERMINAL_TASK_STATUSES,
    update_task_fields,
    reassign_task,
    _encode_task_cursor,
    _resolve_task_cursor,
    _task_filter,
    _EPOCH,
    _TZ_COMPACT,
    _TZ_HOUR,
    _iso_epoch_us,
    _EPOCH_US_NORM_SQL,
    _EPOCH_US_SQL,
    _EPOCH_US_DIGITS_SQL,
    list_tasks,
    count_tasks_filtered,
    count_active_tasks,
)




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
# --- Task message + receipt storage rows (split to storage/messages.py) ---
from app.storage.messages import (  # noqa: F401,E402
    ThirdPartyParticipantError,
    insert_message,
    get_message_by_key,
    get_message_by_id,
    record_receipt,
    get_receipt,
    list_messages,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()






# --- Global search storage rows (split to storage/global_search.py) ---
from app.storage.global_search import (  # noqa: F401,E402
    _message_text_expr,
    _task_participant_clause,
    search_tasks,
    search_task_messages,
    search_group_messages,
)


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
    disconnect_agent, delete_agent,
    cancel_pending_connection,
    revoke_issued_agent_keys,
    redeem_connect_code,
)
