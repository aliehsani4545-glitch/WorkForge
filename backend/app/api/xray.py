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
from typing import Literal

from app.models.xray import (FormulaPatternComparison, XRayDiffRequest, XRayException, XRayExceptionCreate, XRayExceptionDeleted,
                             XRayFocusRecord, XRayFocusRequest, XRayGraphQuery, XRayIndexStatus, XRayNodeHit,
                             XRayRangeDetail, XRayRecord, XRayRequest)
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


Ref = Annotated[str, Query(min_length=3, max_length=400, description="'Sheet!A1' or 'Sheet!A1:B9'")]


@router.post("/projects/{project_id}/files/{file_id}/xray/focus", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start (or resume) a focused cell-level analysis of chosen sheets or ranges from the stored index")
def start_xray_focus(project_id: str, file_id: str, svc: Svc, body: XRayFocusRequest) -> Job:
    return svc.xray.start_focus(project_id, file_id, body)


@router.get("/projects/{project_id}/files/{file_id}/xray/focus", response_model=list[XRayFocusRecord],
            summary="Focused analyses of this workbook, newest first (results of an older X-Ray are marked stale)")
def list_xray_focus(project_id: str, file_id: str, svc: Svc) -> list[XRayFocusRecord]:
    return svc.xray.list_focus(project_id, file_id)


@router.get("/projects/{project_id}/files/{file_id}/xray/focus/{focus_id}", response_model=XRayFocusRecord,
            summary="One focused analysis")
def get_xray_focus(project_id: str, file_id: str, focus_id: str, svc: Svc) -> XRayFocusRecord:
    return svc.xray.get_focus(project_id, file_id, focus_id)


@router.get("/projects/{project_id}/files/{file_id}/xray/index", response_model=XRayIndexStatus,
            summary="Whether a dependency index is stored for the latest X-Ray")
def xray_index_status(project_id: str, file_id: str, svc: Svc) -> XRayIndexStatus:
    return svc.xray.index_status(project_id, file_id)


@router.get("/projects/{project_id}/files/{file_id}/xray/graph", response_model=XRayGraphQuery,
            summary="Upstream / downstream dependencies of a cell or range (from the stored index, no budget)")
def xray_graph(project_id: str, file_id: str, svc: Svc, ref: Ref,
               direction: Annotated[Literal["upstream", "downstream", "both"], Query()] = "both",
               depth: Annotated[int, Query(ge=1, le=6)] = 2,
               limit: Annotated[int, Query(ge=1, le=2000)] = 200) -> XRayGraphQuery:
    return svc.xray.graph(project_id, file_id, ref, direction, depth, limit)


@router.get("/projects/{project_id}/files/{file_id}/xray/graph/range", response_model=XRayRangeDetail,
            summary="Expand a range on demand: its cells and exactly which formulas reference it")
def xray_range(project_id: str, file_id: str, svc: Svc, ref: Ref,
               offset: Annotated[int, Query(ge=0)] = 0,
               limit: Annotated[int, Query(ge=1, le=2000)] = 200) -> XRayRangeDetail:
    return svc.xray.range_detail(project_id, file_id, ref, offset, limit)


@router.get("/projects/{project_id}/files/{file_id}/xray/graph/search", response_model=list[XRayNodeHit],
            summary="Find a cell, range or sheet in the dependency index")
def xray_search(project_id: str, file_id: str, svc: Svc,
                q: Annotated[str, Query(min_length=1, max_length=400)],
                limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[XRayNodeHit]:
    return svc.xray.search(project_id, file_id, q, limit)


@router.get("/projects/{project_id}/files/{file_id}/xray/exceptions", response_model=list[XRayException],
            summary="Approved anomaly exceptions for this workbook (matched or stale against the latest X-Ray)")
def list_exceptions(project_id: str, file_id: str, svc: Svc) -> list[XRayException]:
    return svc.xray.list_exceptions(project_id, file_id)


@router.post("/projects/{project_id}/files/{file_id}/xray/exceptions", response_model=list[XRayException],
             status_code=status.HTTP_201_CREATED,
             summary="Approve findings of the latest X-Ray as reviewed exceptions (they stay listed, marked approved)")
def add_exceptions(project_id: str, file_id: str, body: XRayExceptionCreate, svc: Svc) -> list[XRayException]:
    return svc.xray.add_exceptions(project_id, file_id, body)


@router.delete("/projects/{project_id}/files/{file_id}/xray/exceptions/{exception_id}",
               response_model=XRayExceptionDeleted, summary="Withdraw an approved exception")
def delete_exception(project_id: str, file_id: str, exception_id: str, svc: Svc) -> XRayExceptionDeleted:
    svc.xray.delete_exception(project_id, file_id, exception_id)
    return XRayExceptionDeleted()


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
