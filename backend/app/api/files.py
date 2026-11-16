"""File grant endpoints.

``POST /files/grants`` is main-process only: the Electron IPC allowlist blocks it
for the renderer. Responses never contain the filesystem path.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core.services import Services, get_services
from app.models.core import FileGrant, FileGrantCreate

router = APIRouter(tags=["files"])

Svc = Annotated[Services, Depends(get_services)]


@router.post("/files/grants", response_model=FileGrant, status_code=status.HTTP_201_CREATED)
def create_grant(body: FileGrantCreate, svc: Svc) -> FileGrant:
    return svc.grants.create(body)


@router.get("/files/grants/{grant_id}", response_model=FileGrant)
def get_grant(grant_id: str, svc: Svc) -> FileGrant:
    return svc.grants.get(grant_id)
