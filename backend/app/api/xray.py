"""Workbook X-Ray endpoints: static formula analysis of attached .xlsx / .xlsm files.

Analyses and diffs run as jobs. X-Ray results are stored per file in the
project database; formula diffs are returned as the job result only. The
original workbooks are never modified.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.workbook_structure import WorkbookStructureRecord
from app.models.xray import FormulaPatternComparison, XRayDiffRequest, XRayRecord, XRayRequest
from app.storage.xray_store import A1_CELL_RE

router = APIRouter(tags=["workbook-xray"])

Svc = Annotated[Services, Depends(get_services)]


@router.post("/projects/{project_id}/files/{file_id}/xray", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED, summary="Start a Workbook X-Ray analysis job")
def start_xray(project_id: str, file_id: str, svc: Svc,
               body: Annotated[XRayRequest | None, Body()] = None) -> Job:
    return svc.xray.start_xray(project_id, file_id, body)


@router.get("/projects/{project_id}/files/{file_id}/xray", response_model=XRayRecord,
            summary="Latest Workbook X-Ray record for a file")
def latest_xray(project_id: str, file_id: str, svc: Svc) -> XRayRecord:
    return svc.xray.latest(project_id, file_id)


@router.get("/projects/{project_id}/files/{file_id}/xray/pattern", response_model=FormulaPatternComparison,
            summary="Compare a cell's formula with its neighbours (from the latest X-Ray)")
def formula_pattern(project_id: str, file_id: str, svc: Svc,
                    sheet: Annotated[str, Query(min_length=1, max_length=255)],
                    cell: Annotated[str, Query(pattern=A1_CELL_RE, description="A1 address, e.g. 'G24'")],
                    ) -> FormulaPatternComparison:
    return svc.xray.pattern(project_id, file_id, sheet, cell)


@router.post("/projects/{project_id}/xray/diff", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a formula diff job between two attached workbooks")
def start_diff(project_id: str, body: XRayDiffRequest, svc: Svc) -> Job:
    return svc.xray.start_diff(project_id, body.left_file_id, body.right_file_id)


@router.post("/projects/{project_id}/files/{file_id}/structure", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a deep workbook structure analysis job (regions, sheet roles, dependency map, risks)")
def start_structure(project_id: str, file_id: str, svc: Svc) -> Job:
    return svc.structure.start(project_id, file_id)


@router.get("/projects/{project_id}/files/{file_id}/structure", response_model=WorkbookStructureRecord,
            summary="Latest deep workbook structure record for a file")
def latest_structure(project_id: str, file_id: str, svc: Svc) -> WorkbookStructureRecord:
    return svc.structure.latest(project_id, file_id)
