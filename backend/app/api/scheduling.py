"""Time & Scheduling endpoints: example problem, pre-check, evaluation of a given
schedule, project scheduling models (CRUD) and schedule runs (jobs).

Problems are structured JSON validated by Pydantic; nothing is ever executed.
A run never modifies any project file: it stores a result record only.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.services import Services, get_services
from app.engines.scheduling import evaluate, example_problem, precheck
from app.models.common import ApiModel, Job
from app.models.scheduling import (Evaluation, EvaluateRequest, PrecheckReport, ScheduleRun, ScheduleRunRequest,
                                   ScheduleRunSummary, SchedulingProblem)
from app.models.schedule_export import ScheduleExportRecord, ScheduleExportRequest
from app.models.schedule_impact import ScheduleImpactRecord, ScheduleImpactRequest
from app.models.schedule_import import ScheduleImportRecord, ScheduleImportRequest, ScheduleImportResult
from app.storage.schedule_store import ScheduleFileLink, ScheduleModel, ScheduleModelBody, ScheduleModelSummary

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


# ---------------------------------------------------------------- import from a workbook
@router.post("/projects/{project_id}/files/{file_id}/schedule-import", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job that proposes schedule grids in a workbook (read-only; nothing is imported yet)")
def start_schedule_import(project_id: str, file_id: str, svc: Svc) -> Job:
    return svc.schedule_import.start(project_id, file_id)


@router.get("/projects/{project_id}/files/{file_id}/schedule-import", response_model=ScheduleImportRecord,
            summary="Latest schedule-import proposal for a workbook, with every apply made from it")
def latest_schedule_import(project_id: str, file_id: str, svc: Svc) -> ScheduleImportRecord:
    return svc.schedule_import.latest(project_id, file_id)


@router.post("/projects/{project_id}/schedule-imports/{import_id}/apply", response_model=ScheduleImportResult,
             status_code=status.HTTP_201_CREATED,
             summary="Create a scheduling model from confirmed decisions; refused if the workbook changed or any "
                     "value or assumption is unconfirmed")
def apply_schedule_import(project_id: str, import_id: str, body: ScheduleImportRequest,
                          svc: Svc) -> ScheduleImportResult:
    return svc.schedule_import.apply(project_id, import_id, body)


# ---------------------------------------------------------------- export to Excel
_XLSX = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
         "application/vnd.ms-excel.sheet.macroEnabled.12": {}}


@router.post("/projects/{project_id}/scheduling/exports", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start an Excel export of a schedule result (a new file; originals are never written)")
def start_schedule_export(project_id: str, body: ScheduleExportRequest, svc: Svc) -> Job:
    return svc.schedule_export.start(project_id, body)


@router.get("/projects/{project_id}/scheduling/exports", response_model=list[ScheduleExportRecord],
            summary="Schedule exports, newest first (optionally for one run)")
def list_schedule_exports(project_id: str, svc: Svc, run_id: Annotated[str | None, Query()] = None
                          ) -> list[ScheduleExportRecord]:
    svc.projects.get(project_id)
    return svc.schedule_export.list(project_id, run_id)


@router.get("/projects/{project_id}/scheduling/exports/{export_id}", response_model=ScheduleExportRecord,
            summary="One schedule export with its plan, measured preservation and validation")
def get_schedule_export(project_id: str, export_id: str, svc: Svc) -> ScheduleExportRecord:
    svc.projects.get(project_id)
    return svc.schedule_export.get(project_id, export_id)


@router.get("/projects/{project_id}/scheduling/exports/{export_id}/content", response_class=Response,
            responses={200: {"content": _XLSX, "description": "The exported workbook, unchanged"}},
            summary="Download the exported workbook (desktop main process only)")
def schedule_export_content(project_id: str, export_id: str, svc: Svc) -> Response:
    svc.projects.get(project_id)
    data, media_type, file_name = svc.schedule_export.content(project_id, export_id)
    return Response(content=data, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"',
                             "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- change impact
@router.post("/projects/{project_id}/scheduling/models/{model_id}/impact", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a change-impact analysis (composition, capacity, rotation, fairness, workbook formulas)")
def start_schedule_impact(project_id: str, model_id: str, body: ScheduleImpactRequest, svc: Svc) -> Job:
    return svc.schedule_impact.start(project_id, model_id, body)


@router.get("/projects/{project_id}/scheduling/impacts", response_model=list[ScheduleImpactRecord],
            summary="Impact analyses, newest first (optionally for one model)")
def list_schedule_impacts(project_id: str, svc: Svc, model_id: Annotated[str | None, Query()] = None
                          ) -> list[ScheduleImpactRecord]:
    svc.projects.get(project_id)
    return svc.schedule_impact.list(project_id, model_id)


@router.get("/projects/{project_id}/scheduling/impacts/{impact_id}", response_model=ScheduleImpactRecord,
            summary="One impact analysis")
def get_schedule_impact(project_id: str, impact_id: str, svc: Svc) -> ScheduleImpactRecord:
    svc.projects.get(project_id)
    return svc.schedule_impact.get(project_id, impact_id)


@router.get("/projects/{project_id}/files/{file_id}/scheduling-links", response_model=list[ScheduleFileLink],
            summary="Scheduling models imported from this file, and whether the file changed since")
def schedule_file_links(project_id: str, file_id: str, svc: Svc) -> list[ScheduleFileLink]:
    svc.project_files.get(project_id, file_id)
    return svc.scheduling.file_links(project_id, file_id)
