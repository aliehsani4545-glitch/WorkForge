"""Results index endpoints: list and read the stored results of every analytical module."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.services import Services, get_services
from app.models.results import MODULE_PATTERN, AnalysisResultSummary, AnalysisResultWithPayload

router = APIRouter(tags=["results"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/results", response_model=list[AnalysisResultSummary],
            summary="List stored analysis results, newest first")
def list_results(project_id: str, svc: Svc,
                 module: Annotated[str | None, Query(pattern=MODULE_PATTERN)] = None,
                 kind: Annotated[str | None, Query(pattern=MODULE_PATTERN)] = None,
                 limit: Annotated[int, Query(ge=1, le=500)] = 200) -> list[AnalysisResultSummary]:
    return svc.results.list(project_id, module=module, kind=kind, limit=limit)


@router.get("/projects/{project_id}/results/{result_id}", response_model=AnalysisResultWithPayload,
            summary="One stored analysis result with its module payload")
def get_result(project_id: str, result_id: str, svc: Svc) -> AnalysisResultWithPayload:
    return svc.results.get(project_id, result_id)
