"""Project file endpoints: attach granted files, inspect them as jobs, read results.

The original files are never modified: detaching only removes the attachment
and its inspection records from the project database.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, status

from app.core.services import Services, get_services
from app.models.common import ApiModel, Job
from app.models.files import InspectionRecord, InspectRequest, ProjectFile, ProjectFileAttach

router = APIRouter(tags=["project-files"])

Svc = Annotated[Services, Depends(get_services)]


class ProjectFileDetachResult(ApiModel):
    """Result of ``DELETE /projects/{project_id}/files/{file_id}``. The original file is untouched."""

    status: Literal["detached"]


@router.post("/projects/{project_id}/files", response_model=ProjectFile,
             status_code=status.HTTP_201_CREATED)
def attach_file(project_id: str, body: ProjectFileAttach, svc: Svc) -> ProjectFile:
    return svc.project_files.attach(project_id, body.grant_id)


@router.get("/projects/{project_id}/files", response_model=list[ProjectFile])
def list_files(project_id: str, svc: Svc) -> list[ProjectFile]:
    return svc.project_files.list(project_id)


@router.get("/projects/{project_id}/files/{file_id}", response_model=ProjectFile)
def get_file(project_id: str, file_id: str, svc: Svc) -> ProjectFile:
    return svc.project_files.get(project_id, file_id)


@router.delete("/projects/{project_id}/files/{file_id}", response_model=ProjectFileDetachResult)
def detach_file(project_id: str, file_id: str, svc: Svc) -> ProjectFileDetachResult:
    svc.project_files.detach(project_id, file_id)
    return ProjectFileDetachResult(status="detached")


@router.post("/projects/{project_id}/files/{file_id}/inspect", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED, summary="Start a File Intelligence inspection job")
def inspect_file(project_id: str, file_id: str, svc: Svc,
                 body: Annotated[InspectRequest | None, Body()] = None) -> Job:
    preview_rows = body.preview_rows if body is not None else None
    return svc.project_files.start_inspection(project_id, file_id, preview_rows)


@router.get("/projects/{project_id}/files/{file_id}/inspection", response_model=InspectionRecord)
def latest_inspection(project_id: str, file_id: str, svc: Svc) -> InspectionRecord:
    return svc.project_files.latest_inspection(project_id, file_id)
