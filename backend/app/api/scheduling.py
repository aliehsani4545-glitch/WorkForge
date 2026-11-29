"""Time & Scheduling endpoints: example problem, pre-check, evaluation of a given
schedule, project scheduling models (CRUD) and schedule runs (jobs).

Problems are structured JSON validated by Pydantic; nothing is ever executed.
A run never modifies any project file: it stores a result record only.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.engines.scheduling import evaluate, example_problem, precheck
from app.models.common import ApiModel, Job
from app.models.scheduling import (Evaluation, EvaluateRequest, PrecheckReport, ScheduleRun, ScheduleRunRequest,
                                   ScheduleRunSummary, SchedulingProblem)
from app.storage.schedule_store import ScheduleModel, ScheduleModelBody, ScheduleModelSummary

router = APIRouter(tags=["scheduling"])

Svc = Annotated[Services, Depends(get_services)]


class ScheduleModelDeleted(ApiModel):
    status: Literal["deleted"] = "deleted"


@router.get("/scheduling/example", response_model=SchedulingProblem,
            summary="A deterministic example problem (20 employees, 4 teams, 4 weeks; no real data)")
def get_example() -> SchedulingProblem:
    return example_problem()


@router.post("/scheduling/precheck", response_model=PrecheckReport,
             summary="Deterministic necessary-condition checks and structural risks (no solving)")
def post_precheck(problem: SchedulingProblem) -> PrecheckReport:
    return precheck(problem)


@router.post("/scheduling/evaluate", response_model=Evaluation,
             summary="Independently check a given schedule against the problem's hard rules and fairness policy")
def post_evaluate(body: EvaluateRequest) -> Evaluation:
    return evaluate(body)


# ---------------------------------------------------------------- models
@router.get("/projects/{project_id}/scheduling/models", response_model=list[ScheduleModelSummary],
            summary="Saved scheduling models, most recently updated first")
def list_models(project_id: str, svc: Svc) -> list[ScheduleModelSummary]:
    return svc.scheduling.list_models(project_id)


@router.post("/projects/{project_id}/scheduling/models", response_model=ScheduleModel,
             status_code=status.HTTP_201_CREATED, summary="Save a scheduling model")
def create_model(project_id: str, body: ScheduleModelBody, svc: Svc) -> ScheduleModel:
    return svc.scheduling.create_model(project_id, body)


@router.get("/projects/{project_id}/scheduling/models/{model_id}", response_model=ScheduleModel,
            summary="One scheduling model")
def get_model(project_id: str, model_id: str, svc: Svc) -> ScheduleModel:
    return svc.scheduling.get_model(project_id, model_id)


@router.put("/projects/{project_id}/scheduling/models/{model_id}", response_model=ScheduleModel,
            summary="Replace a scheduling model (optimistic concurrency with expected_version)")
def update_model(project_id: str, model_id: str, body: ScheduleModelBody, svc: Svc,
                 expected_version: Annotated[int | None, Query(ge=1)] = None) -> ScheduleModel:
    return svc.scheduling.update_model(project_id, model_id, body, expected_version)


@router.delete("/projects/{project_id}/scheduling/models/{model_id}", response_model=ScheduleModelDeleted,
               summary="Delete a scheduling model (runs keep their own snapshot)")
def delete_model(project_id: str, model_id: str, svc: Svc) -> ScheduleModelDeleted:
    svc.scheduling.delete_model(project_id, model_id)
    return ScheduleModelDeleted()


# ---------------------------------------------------------------- runs
@router.post("/projects/{project_id}/scheduling/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a solve job: baseline, scenarios and optional resilience analysis")
def start_run(project_id: str, body: ScheduleRunRequest, svc: Svc) -> Job:
    """The job result is ``{run_id, status}``. Status semantics: ``optimal`` only when proven,
    ``feasible`` when the time limit stopped the search, ``infeasible`` with the conflicting rules,
    ``unknown`` when neither a schedule nor a proof was found."""
    return svc.scheduling.start_run(project_id, body)


@router.get("/projects/{project_id}/scheduling/runs", response_model=list[ScheduleRunSummary],
            summary="Schedule run summaries, newest first")
def list_runs(project_id: str, svc: Svc,
              limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[ScheduleRunSummary]:
    return svc.scheduling.list_runs(project_id, limit)


@router.get("/projects/{project_id}/scheduling/runs/{run_id}", response_model=ScheduleRun,
            summary="One schedule run with all results")
def get_run(project_id: str, run_id: str, svc: Svc) -> ScheduleRun:
    return svc.scheduling.get_run(project_id, run_id)
