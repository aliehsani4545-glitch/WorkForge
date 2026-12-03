"""Model Studio endpoints: the operation catalogue and templates, workflow definitions (CRUD, validate) and runs
(jobs, run history, run detail with per-step status and stored outputs).

Step results are read through the module that stored them (results index, quality records, rule runs, schedule
runs, X-Ray records); each run is also in the results index (module ``model_studio``, kind ``workflow_run``).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.model_studio import (FromTemplateRequest, OperationInfo, TemplateInfo, Workflow, WorkflowBody,
                                     WorkflowDeleted, WorkflowRun, WorkflowRunRequest, WorkflowRunSummary,
                                     WorkflowSummary, WorkflowValidation)

router = APIRouter(tags=["model_studio"])

Svc = Annotated[Services, Depends(get_services)]
BASE = "/projects/{project_id}/workflows"


@router.get(f"{BASE}/operations", response_model=list[OperationInfo],
            summary="Operations a workflow step can call, with their request schemas and outputs")
def operations(project_id: str, svc: Svc) -> list[OperationInfo]:
    svc.projects.get(project_id)
    return svc.model_studio.operations()


@router.get(f"{BASE}/templates", response_model=list[TemplateInfo], summary="Built-in workflow templates")
def templates(project_id: str, svc: Svc) -> list[TemplateInfo]:
    svc.projects.get(project_id)
    return svc.model_studio.templates()


@router.post(f"{BASE}/from-template", response_model=Workflow, status_code=status.HTTP_201_CREATED,
             summary="Create a workflow from a built-in template")
def from_template(project_id: str, body: FromTemplateRequest, svc: Svc) -> Workflow:
    return svc.model_studio.create_from_template(project_id, body.template_id, body.name)


@router.post(f"{BASE}/validate", response_model=WorkflowValidation,
             summary="Validate a workflow definition without saving it (per-step issues)")
def validate(project_id: str, body: WorkflowBody, svc: Svc) -> WorkflowValidation:
    svc.projects.get(project_id)
    return svc.model_studio.validate(body)


@router.get(BASE, response_model=list[WorkflowSummary], summary="Saved workflows, most recently updated first")
def list_workflows(project_id: str, svc: Svc) -> list[WorkflowSummary]:
    return svc.model_studio.list(project_id)


@router.post(BASE, response_model=Workflow, status_code=status.HTTP_201_CREATED,
             summary="Save a workflow (422 with per-step issues when it is not valid)")
def create_workflow(project_id: str, body: WorkflowBody, svc: Svc) -> Workflow:
    return svc.model_studio.create(project_id, body)


@router.get(BASE + "/{workflow_id}", response_model=Workflow, summary="One workflow")
def get_workflow(project_id: str, workflow_id: str, svc: Svc) -> Workflow:
    return svc.model_studio.get(project_id, workflow_id)


@router.put(BASE + "/{workflow_id}", response_model=Workflow,
            summary="Replace a workflow (new version; optimistic concurrency with expected_version)")
def update_workflow(project_id: str, workflow_id: str, body: WorkflowBody, svc: Svc,
                    expected_version: Annotated[int | None, Query(ge=1)] = None) -> Workflow:
    return svc.model_studio.update(project_id, workflow_id, body, expected_version)


@router.delete(BASE + "/{workflow_id}", response_model=WorkflowDeleted,
               summary="Delete a workflow and its run records (stored results are kept)")
def delete_workflow(project_id: str, workflow_id: str, svc: Svc) -> WorkflowDeleted:
    svc.model_studio.delete(project_id, workflow_id)
    return WorkflowDeleted()


@router.post(BASE + "/{workflow_id}/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Run a workflow (job)")
def start_run(project_id: str, workflow_id: str, body: WorkflowRunRequest, svc: Svc) -> Job:
    """The job result is ``{run_id, result_id, status}``. A cancelled job still stores the run (status
    ``cancelled``) with the results of the steps that finished."""
    return svc.model_studio.start_run(project_id, workflow_id, body)


@router.get(BASE + "/{workflow_id}/runs", response_model=list[WorkflowRunSummary],
            summary="Runs of a workflow, newest first")
def list_runs(project_id: str, workflow_id: str, svc: Svc,
              limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[WorkflowRunSummary]:
    return svc.model_studio.list_runs(project_id, workflow_id, limit)


@router.get(BASE + "/{workflow_id}/runs/{run_id}", response_model=WorkflowRun,
            summary="One run with per-step status, stored outputs and errors")
def get_run(project_id: str, workflow_id: str, run_id: str, svc: Svc) -> WorkflowRun:
    return svc.model_studio.get_run(project_id, workflow_id, run_id)
