"""Comparison Studio endpoints (Engine 10): one surface for every comparison kind.

``POST /projects/{p}/comparisons`` starts a job (kinds ``results``, ``datasets``, ``workbooks``, ``schedules``
and ``reviews``); the comparison is stored in the shared results index (module ``comparison``) and the job
result holds its ``result_id``. ``GET /projects/{p}/comparisons`` is the history, newest first, and
``GET /projects/{p}/comparisons/{id}`` returns one comparison with its ``ComparisonReport`` payload.
Source files are only read.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.comparison import ComparisonRequest
from app.models.results import AnalysisResultSummary, AnalysisResultWithPayload

router = APIRouter(tags=["comparison"])

Svc = Annotated[Services, Depends(get_services)]


@router.post("/projects/{project_id}/comparisons", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a comparison job (results, datasets, workbooks, schedules or reviews); stored in the "
                     "results index")
def start_comparison(project_id: str, svc: Svc, body: Annotated[ComparisonRequest, Body()]) -> Job:
    return svc.comparison.start(project_id, body)


@router.get("/projects/{project_id}/comparisons", response_model=list[AnalysisResultSummary],
            summary="Comparison history (results index, module 'comparison'), newest first")
def list_comparisons(project_id: str, svc: Svc,
                     limit: Annotated[int, Query(ge=1, le=500)] = 200) -> list[AnalysisResultSummary]:
    return svc.comparison.history(project_id, limit=limit)


@router.get("/projects/{project_id}/comparisons/{result_id}", response_model=AnalysisResultWithPayload,
            summary="One stored comparison with its ComparisonReport payload")
def get_comparison(project_id: str, result_id: str, svc: Svc) -> AnalysisResultWithPayload:
    return svc.comparison.get(project_id, result_id)
