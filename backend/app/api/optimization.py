"""Optimization Lab endpoints: examples, validation, templates, saved models and solve jobs.

Solve results are stored in the shared results index (read them through ``/projects/{p}/results``).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import ApiModel, Job
from app.models.optimization import (ExampleModel, OptimizationModel, OptimizationModelBody, OptimizeRequest,
                                     SavedOptimizationModel, SavedOptimizationModelSummary, SolverSettings,
                                     TemplateRequest, TemplateResult)
from app.storage.optimization_store import Capabilities, ValidateResponse

router = APIRouter(tags=["optimization"])

Svc = Annotated[Services, Depends(get_services)]


class ValidateRequest(ApiModel):
    model: OptimizationModel
    solver: SolverSettings = SolverSettings()


@router.get("/optimization/examples", response_model=list[ExampleModel],
            summary="Built-in example models with hand-checkable optima")
def list_examples(svc: Svc) -> list[ExampleModel]:
    return svc.optimization.examples()


@router.get("/optimization/capabilities", response_model=Capabilities, summary="Solver backends in this build")
def capabilities(svc: Svc) -> Capabilities:
    return svc.optimization.capabilities()


@router.post("/optimization/validate", response_model=ValidateResponse,
             summary="Validate a model and show which backend would solve it")
def validate(body: ValidateRequest, svc: Svc) -> ValidateResponse:
    return svc.optimization.validate(body.model, body.solver)


@router.post("/projects/{project_id}/optimization/templates", response_model=TemplateResult,
             summary="Build a model from project data (cost table, demand/capacity, workload, scheduling, selection)")
def build_template(project_id: str, body: Annotated[TemplateRequest, Body()], svc: Svc) -> TemplateResult:
    return svc.optimization.build_template(project_id, body)


@router.get("/projects/{project_id}/optimization/models", response_model=list[SavedOptimizationModelSummary])
def list_models(project_id: str, svc: Svc) -> list[SavedOptimizationModelSummary]:
    return svc.optimization.list_models(project_id)


@router.post("/projects/{project_id}/optimization/models", response_model=SavedOptimizationModel,
             status_code=status.HTTP_201_CREATED)
def create_model(project_id: str, body: OptimizationModelBody, svc: Svc) -> SavedOptimizationModel:
    return svc.optimization.create_model(project_id, body)


@router.get("/projects/{project_id}/optimization/models/{model_id}", response_model=SavedOptimizationModel)
def get_model(project_id: str, model_id: str, svc: Svc) -> SavedOptimizationModel:
    return svc.optimization.get_model(project_id, model_id)


@router.put("/projects/{project_id}/optimization/models/{model_id}", response_model=SavedOptimizationModel)
def update_model(project_id: str, model_id: str, body: OptimizationModelBody, svc: Svc,
                 expected_version: Annotated[int | None, Query(ge=1)] = None) -> SavedOptimizationModel:
    return svc.optimization.update_model(project_id, model_id, body, expected_version)


@router.delete("/projects/{project_id}/optimization/models/{model_id}", response_model=dict[str, str])
def delete_model(project_id: str, model_id: str, svc: Svc) -> dict[str, str]:
    svc.optimization.delete_model(project_id, model_id)
    return {"status": "deleted"}


@router.post("/projects/{project_id}/optimization/solve", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a solve job; the result is stored in the results index")
def start_solve(project_id: str, body: OptimizeRequest, svc: Svc) -> Job:
    return svc.optimization.start_solve(project_id, body)
