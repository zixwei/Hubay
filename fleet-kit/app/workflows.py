"""Workflow v0.1 (workflow-spec-v0.1): ordered multi-step runs on top of the
existing single-task dispatch.

A workflow is a fixed, ordered list of steps; the verified artifacts of one
step are the input of the next, and a run is done only when every step has
passed. Built-in templates ship with the Hub; a tenant may also import its own
template JSON (validated, stored per tenant, merged into the list).
The only per-run choice is which Active agent fills each role. The only per-run choice is which Active agent of
the tenant fills each role of the template.

The engine reuses, and never bypasses, the existing primitives:

- dispatch: orchestration.create_task with group_id = run_id and a
  client_idempotency_key derived from (run, step, attempt), so re-driving
  a step can never create a second task for the same attempt;
- budget: budgets.is_allowed before every dispatch; a refusal, or a step
  marked paid, creates an approval instead of a task and parks the run in
  needs_approval. Nothing is dispatched (so no paid call is made and
  nothing is metered) until a tenant admin / operator grants it through
  the existing POST /approvals/{id}/approve route;
- artifacts: T14 artifacts; acceptance recomputes the sha256 of every
  declared artifact from the stored chunks.

Acceptance is mechanical, never a judgement call (spec §3). A step passes
only when its task is completed AND its report (the task agent's own last
message, tasks.report_message_id) carries a workflow_report object in which
every declared artifact is COMPLETED on that task with a matching sha256,
at least one artifact verifies, and every checklist item of the step is
reported as passed.

Failures follow G-11 as written in the spec: at most two attempts per step.
The retry carries the previous failure reason in its task body, and a retry
whose artifacts are byte-identical to the failed attempt's is rejected as
unchanged. After that the run stops (failed, or needs_approval for
on_fail=escalate); the reason is written to the run, the step and the task
card (tasks.failure_reason). A task is never silently dropped.

Review (spec §3, "有 reviewer 时走现有 approvals 表由复核 Agent 批"): every step of
the built-in templates names a reviewer role, bound per run to an agent
that is not the step's executor. A step whose mechanical acceptance passes
does not advance on its own: the engine opens a workflow.step.review
approval in the existing approvals table that names the bound reviewer
agent (approvals.reviewer_agent_id), and the run waits in needs_approval
with the step in awaiting_review. Only that agent, the tenant admin or the
operator may decide it (POST /approvals/{id}/approve|deny); the executor
and every other agent get 403. Granted -> the step passes and the next one
is dispatched; denied -> the same G-11 path as a mechanical failure (the
retry carries the reviewer's reason, an unchanged artifact is rejected).

Secrets never pass through here: steps only name Hub agents; agents reach
external services through the Hub's existing connectors and credentials.
"""
import copy
import json
import math
import os
import re
import uuid

from app import approvals as approvals_service
from app import artifacts as artifact_service
from app import observability as audit
from app import orchestration
from app import storage as db
from app.messaging import loads_stored_json

# --- Split parts (move-only, 2026-12-31) ---------------------------
# The implementation lives in workflows_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as secret_vault.py): shared
# globals, private-name access and monkeypatching of workflows.*
# are all unchanged, and the import surface
# `from app import workflows` is unchanged. Packaging:
# build_hub_payload.ps1 copies fleet-kit/app recursively and
# keeps .py files, so the parts ship beside the facade. Part
# files are not importable alone.
_PART_FILES = (
    "workflows_core.py",
    "workflows_templates.py",
    "workflows_validate.py",
    "workflows_helpers.py",
    "workflows_public.py",
    "workflows_create.py",
    "workflows_advance.py",
    "workflows_evaluate.py",
    "workflows_review.py",
    "workflows_control.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
