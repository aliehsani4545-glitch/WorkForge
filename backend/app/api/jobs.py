"""Job endpoints, plus the diagnostic ``system.selftest`` job."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import Field

from app.core.services import Services, get_services
from app.jobs.selftest import SELFTEST_KIND, make_selftest
from app.models.common import ApiModel, Job

router = APIRouter(tags=["jobs"])

Svc = Annotated[Services, Depends(get_services)]


class SelftestRequest(ApiModel):
    """Parameters of the diagnostic self-test job (no analytical work is done)."""

    steps: int = Field(ge=1, le=100)
    step_seconds: float = Field(ge=0.0, le=2.0)


@router.get("/jobs", response_model=list[Job])
def list_jobs(svc: Svc, project_id: str | None = None,
              limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[Job]:
    return svc.jobs.list(project_id=project_id, limit=limit)


@router.post("/jobs/selftest", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start the diagnostic self-test job")
def start_selftest(body: SelftestRequest, svc: Svc) -> Job:
    return svc.jobs.submit(SELFTEST_KIND, make_selftest(body.steps, body.step_seconds))


@router.get("/jobs/{job_id}", response_model=Job)
def get_job(job_id: str, svc: Svc) -> Job:
    return svc.jobs.get(job_id)


@router.post("/jobs/{job_id}/cancel", response_model=Job)
def cancel_job(job_id: str, svc: Svc) -> Job:
    return svc.jobs.cancel(job_id)
