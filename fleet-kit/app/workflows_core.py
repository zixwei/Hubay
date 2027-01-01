RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_FAILED = "failed"
RUN_PAUSED = "paused"
# RUN_PAUSED is shared: OP_ESCALATE parks a run here for manual
# takeover (status_reason says 已转人工), while a user pause writes
# exactly this reason. Only the latter may resume.
USER_PAUSE_REASON = "已暂停"
RUN_NEEDS_APPROVAL = "needs_approval"
RUN_CANCELLED = "cancelled"
RUN_STATUSES = (RUN_RUNNING, RUN_COMPLETED, RUN_FAILED, RUN_PAUSED, RUN_NEEDS_APPROVAL, RUN_CANCELLED)
RUN_FINAL = {RUN_COMPLETED, RUN_FAILED, RUN_PAUSED, RUN_CANCELLED}

STEP_PENDING = "pending"
STEP_NEEDS_APPROVAL = "needs_approval"
STEP_DISPATCHED = "dispatched"
# Mechanical acceptance passed; waiting for the designated reviewer.
STEP_AWAITING_REVIEW = "awaiting_review"
STEP_PASSED = "passed"
STEP_FAILED = "failed"

INPUT_FROM = ("previous_artifact", "user_input", "fixed_text")
ON_FAIL = ("stop", "retry", "escalate")

# G-11: the same failure is tried at most twice (first attempt + one retry).
MAX_ATTEMPTS = 2

OP_DISPATCH = "workflow.step.dispatch"
OP_ESCALATE = "workflow.step.escalate"
OP_REVIEW = "workflow.step.review"
WORKFLOW_OPERATIONS = (OP_DISPATCH, OP_ESCALATE, OP_REVIEW)

# Role name of the reviewer every built-in step names (spec §3).
REVIEWER_ROLE = "reviewer"

# Audit principal for writes the engine performs on its own (it has no
# credential of its own; the run's creator is recorded on the run).
ENGINE_PRINCIPAL = {"kind": "workflow", "agent_id": None}

GOAL_MAX_LENGTH = 4000
_PLACEHOLDER = re.compile(r"\{(user_input|previous_artifacts|fixed_text)\}")


class WorkflowNotFound(LookupError):
    """Unknown workflow id or run id (or another tenant's run): HTTP 404."""


class WorkflowConflict(ValueError):
    """An idempotency key already used for a different workflow: HTTP 409."""


def _step(order, name, role, input_from, prompt_template, checklist, paid=False,
          reviewer=REVIEWER_ROLE):
    return {
        "order": order,
        "name": name,
        "role": role,
        "input_from": input_from,
        "prompt_template": prompt_template,
        "acceptance": {
            "artifact_required": True,
            "checklist": list(checklist),
            # Role whose agent reviews the step after mechanical acceptance
            # passed (a workflow.step.review approval); None = no review.
            "reviewer": reviewer,
        },
        "retry_max": 1,
        "budget_guard": {
            # NON_ESSENTIAL so that budgets.is_allowed actually applies:
            # REQUIRED work is always allowed by T10.
            "task_class": "NON_ESSENTIAL",
            "cost_cents": 0,
            "paid": paid,
        },
        "on_fail": "retry",
    }


