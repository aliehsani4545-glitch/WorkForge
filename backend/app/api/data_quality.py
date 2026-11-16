"""Data Intelligence endpoints: table listing, data quality analysis and dataset comparison.

Quality analyses and comparisons run as jobs. Quality records are stored per
(file, table) in the project database and removed when the file is detached;
dataset comparisons are returned as the job result only. Original files are
never modified.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.data_quality import DataQualityRecord, DataQualityRequest, DatasetCompareRequest

router = APIRouter(tags=["data-intelligence"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/files/{file_id}/tables", response_model=list[str],
            summary="Table ids of an attached file (same ids as File Intelligence)")
def list_file_tables(project_id: str, file_id: str, svc: Svc) -> list[str]:
    return svc.quality.tables(project_id, file_id)


@router.post("/projects/{project_id}/files/{file_id}/quality", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED, summary="Start a data quality analysis job for one table")
def start_quality(project_id: str, file_id: str, body: DataQualityRequest, svc: Svc) -> Job:
    return svc.quality.start_quality(project_id, file_id, body)


@router.get("/projects/{project_id}/files/{file_id}/quality", response_model=DataQualityRecord,
            summary="Latest data quality record for one table of a file")
def latest_quality(project_id: str, file_id: str, svc: Svc,
                   table_id: Annotated[str, Query(min_length=1, max_length=1024)]) -> DataQualityRecord:
    return svc.quality.latest(project_id, file_id, table_id)


@router.post("/projects/{project_id}/datasets/compare", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a dataset comparison (schema diff and drift) job between two tables")
def start_compare(project_id: str, body: DatasetCompareRequest, svc: Svc) -> Job:
    return svc.quality.start_compare(project_id, body)
