"""Project endpoints: CRUD, move-to-trash deletion, activity log and backups.

Endpoints are plain ``def`` because storage IO blocks; FastAPI runs them on its threadpool.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import Field

from app.core.services import Services, get_services
from app.models.common import ApiModel
from app.models.core import AuditEvent, BackupInfo, Project, ProjectCreate, ProjectUpdate

router = APIRouter(tags=["projects"])

Svc = Annotated[Services, Depends(get_services)]


class ProjectDeleteResult(ApiModel):
    """Result of ``DELETE /projects/{id}``.

    ``trash_path_name`` is the folder name under ``<data_dir>/trash``, not a
    full path. ``folder_missing`` occurs only when the project folder had
    already vanished from disk. The catalog row is still removed, nothing is
    moved, and ``trash_path_name`` is the empty string.
    """

    status: Literal["moved_to_trash", "folder_missing"]
    trash_path_name: str


@router.post("/projects", response_model=Project, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, svc: Svc) -> Project:
    return svc.projects.create(body)


@router.get("/projects", response_model=list[Project])
def list_projects(svc: Svc, include_archived: bool = False) -> list[Project]:
    return svc.projects.list(include_archived=include_archived)


@router.get("/projects/{project_id}", response_model=Project)
def get_project(project_id: str, svc: Svc) -> Project:
    return svc.projects.get(project_id)


@router.patch("/projects/{project_id}", response_model=Project)
def update_project(project_id: str, body: ProjectUpdate, svc: Svc) -> Project:
    return svc.projects.update(project_id, body)


@router.delete("/projects/{project_id}", response_model=ProjectDeleteResult)
def delete_project(project_id: str, svc: Svc,
                   confirm: Annotated[str | None, Query(max_length=200)] = None) -> ProjectDeleteResult:
    result = svc.projects.move_to_trash(project_id, confirm)
    return ProjectDeleteResult(status="moved_to_trash" if result.folder_moved else "folder_missing",
                               trash_path_name=result.trash_path_name or "")


@router.get("/projects/{project_id}/activity", response_model=list[AuditEvent])
def project_activity(project_id: str, svc: Svc,
                     limit: Annotated[int, Query(ge=1, le=1000)] = 100) -> list[AuditEvent]:
    svc.projects.get(project_id)
    return svc.audit.list_events(project_id, limit=limit)


@router.post("/projects/{project_id}/backups", response_model=BackupInfo,
             status_code=status.HTTP_201_CREATED)
def create_backup(project_id: str, svc: Svc) -> BackupInfo:
    return svc.backups.create(project_id)


@router.get("/projects/{project_id}/backups", response_model=list[BackupInfo])
def list_backups(project_id: str, svc: Svc) -> list[BackupInfo]:
    return svc.backups.list(project_id)


class RestoreRequest(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120,
                             description="Name of the restored project (default: the backed-up name, marked as "
                                         "restored when the original project still exists)")


@router.get("/backups", response_model=list[BackupInfo],
            summary="All backups, including backups of projects that no longer exist")
def list_all_backups(svc: Svc) -> list[BackupInfo]:
    return svc.backups.list_all()


@router.post("/backups/{backup_id}/restore", response_model=Project, status_code=status.HTTP_201_CREATED,
             summary="Restore a backup as a project (never overwrites an existing project)")
def restore_backup(backup_id: str, svc: Svc, body: RestoreRequest | None = None) -> Project:
    return svc.backups.restore(backup_id, name=body.name if body else None)
