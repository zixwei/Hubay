"""Task routes (main.py split, move-only).

Moved verbatim from app/main.py: the /tasks segment (32 routes
plus 3 /fleet/tasks/{id}/ledger|timeline|audit-page read
aliases) with Task*/BatchTaskIn/RelayTaskIn/StatusIn/
ReturnTaskIn/SessionEndedIn/MessageIn/ReceiptIn/
CreateArtifactRequest/UploadChunkRequest models and
_rest_confirm/_validate_task_project/_audit_task_create/
participant/timeline/audit-page/session/_advance_workflow
helpers (main.py re-exports models and helpers).
_CARDS_CONFIRM singleton was extracted to app/cards_runtime.py
(single source, main.py imports the same object). Services
imported under the same aliases main.py uses, so the existing
monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
import logging
import os
from datetime import datetime, timedelta, timezone
import re
import uuid

from fastapi import APIRouter
from fastapi import Body, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app import api_adapter as adapter_service
from app import artifacts as artifact_service
from app import audit_page as audit_page_service
from app import auto_skill
from app import fleet as fleet_service
from app import group_chats as group_chat_service
from app import mcp_policy
from app import nexus_proof as nexus_service
from app import observability as audit
from app import orchestration
from app import policy_gate
from app import registry
from app import sandbox as sandbox_service
from app import storage as db
from app import timeline as timeline_service
from app import traffic as traffic_service
from app import wake_notify
from app import workflows as workflow_service
from app.cards_runtime import _CARDS_CONFIRM, _CARDS_HEALTH
from app.denial_flush import _flush_denials
from app.dispatch_gates import _assert_member_can_accept, _resolve_wake_level
from app.identity import require_agent_auth, require_api_key, require_task_auth, require_tenant_auth
from app.messaging.bus import bus
from app.messaging.envelope_schema import EnvelopeError
from app.rest_burn import _rest_burn
from app.task_lookup import _get_task_for_tenant

router = APIRouter()
logger = logging.getLogger("agent_fleet_hub")

# --- Split parts (move-only, 2026-12-31) ---------------------------
# Route/helper/model implementations live in tasks_*.py part files
# beside this facade and are exec'd into this namespace in the
# original order, exactly like Dart part files: route registration
# order/paths, shared globals, the monkeypatch surface on the
# service aliases above, and every imported name are unchanged.
# Packaging: build_hub_payload.ps1 copies fleet-kit/app
# recursively and keeps .py, so parts ship with the facade.
# Part files are not importable alone.
_PART_FILES = (
    "tasks_create.py",
    "tasks_list.py",
    "tasks_manage.py",
    "tasks_timeline.py",
    "tasks_dispatch.py",
    "tasks_lifecycle.py",
    "tasks_messages.py",
    "tasks_artifacts.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
