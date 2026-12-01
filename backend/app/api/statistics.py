"""Statistics Lab endpoints (Engine 05).

Analyses run as jobs and are stored in the shared results index (module ``statistics``); read them
through ``GET /projects/{p}/results?module=statistics`` and ``GET /projects/{p}/results/{id}``. The
result payload is a ``StatisticsReport``.

``GET .../statistics/columns`` loads the table synchronously in the request thread to list its columns
for variable selection (Data Intelligence avoids this for large Excel files; acceptable here for the
table sizes WorkForge targets). Original files are never modified.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.statistics import StatisticsRequest, TableSchema

router = APIRouter(tags=["statistics"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/files/{file_id}/statistics/columns", response_model=TableSchema,
            summary="Columns of one table with types and usable-number counts (for variable selection)")
def table_columns(project_id: str, file_id: str, svc: Svc,
                  table_id: Annotated[str, Query(min_length=1, max_length=1024)]) -> TableSchema:
    return svc.statistics.schema(project_id, file_id, table_id)


@router.post("/projects/{project_id}/statistics/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a statistical analysis job; the result is stored in the results index")
def start_run(project_id: str, body: StatisticsRequest, svc: Svc) -> Job:
    return svc.statistics.start(project_id, body)
