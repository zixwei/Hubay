"""Workflow template routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /workflows,
GET /workflows/{workflow_id}, POST /workflows/templates,
DELETE /workflows/{workflow_id} and
POST /workflows/{workflow_id}/runs, plus the WorkflowRunIn model.
No behavior change; workflows/observability are imported under the
same aliases main.py uses (workflow_service/audit), so the existing
monkeypatch surface keeps affecting these routes. The
/workflow-runs prefix and the _advance_workflow* helpers stay in
main.py for a later cut. See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import observability as audit
from app import workflows as workflow_service
from app.identity import require_api_key, require_tenant_auth

router = APIRouter()


class WorkflowRunIn(BaseModel):
    # The user's one-sentence goal; becomes {user_input} of the template.
    goal: str = Field(min_length=1, max_length=workflow_service.GOAL_MAX_LENGTH)
    # role -> agent_id for every role of the template (no extra roles).
    agents: dict[str, str]
    # Required: a retried create with the same key returns the same run.
    client_idempotency_key: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")


@router.get("/workflows")
def list_workflows(auth=Depends(require_api_key)):
    return workflow_service.list_workflows(auth["tenant_id"])


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str, auth=Depends(require_api_key)):
    workflow = workflow_service.get_workflow(workflow_id, auth["tenant_id"])
    if workflow is None:
        raise HTTPException(status_code=404, detail="workflow not found")
    return workflow


@router.post("/workflows/templates")
def add_workflow_template(body: dict, auth=Depends(require_tenant_auth)):
    """Import/add a user template (one-click install and shared-file import
    are the same route). Bad format is refused whole."""
    try:
        template = workflow_service.add_template(
            auth["tenant_id"], body, created_by=auth["tenant_id"])
    except workflow_service.WorkflowConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    audit.record(auth["tenant_id"], "workflow.template.add", template["id"],
                 {"template_id": template["id"], "name": template["name"],
                  "principal": audit.principal(auth)})
    return template


@router.delete("/workflows/{workflow_id}")
def delete_workflow_template(workflow_id: str, auth=Depends(require_tenant_auth)):
    try:
        deleted = workflow_service.delete_template(auth["tenant_id"], workflow_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail="workflow not found")
    audit.record(auth["tenant_id"], "workflow.template.delete", workflow_id,
                 {"template_id": workflow_id, "principal": audit.principal(auth)})
    return {"deleted": workflow_id}


@router.post("/workflows/{workflow_id}/runs")
def create_workflow_run(workflow_id: str, body: WorkflowRunIn,
                        auth=Depends(require_tenant_auth)):
    tenant_id = auth["tenant_id"]
    try:
        run, stored = workflow_service.create_run(
            tenant_id, workflow_id, body.goal, body.agents,
            body.client_idempotency_key, created_by=tenant_id,
        )
    except workflow_service.WorkflowNotFound:
        raise HTTPException(status_code=404, detail="workflow not found")
    except workflow_service.WorkflowConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    audit.record(
        tenant_id,
        "workflow.run.create" if stored else "workflow.run.create.duplicate",
        run["run_id"],
        {"run_id": run["run_id"], "workflow_id": workflow_id,
         "workflow_version": run["workflow_version"], "stored": stored,
         "principal": audit.principal(auth)},
    )
    return {**run, "stored": stored}
