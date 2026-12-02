"""Analytical case endpoints: named, versioned reference sets with provenance. Cases are archived, never deleted."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.cases import Case, CaseCreate, CaseDetail, CaseUpdate, CaseVersionCreate

router = APIRouter(tags=["cases"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/cases", response_model=list[Case], summary="List analytical cases")
def list_cases(project_id: str, svc: Svc, include_archived: bool = False) -> list[Case]:
    return svc.cases.list(project_id, include_archived=include_archived)


@router.post("/projects/{project_id}/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED,
             summary="Create a case; its references are pinned with their current fingerprints as version 1")
def create_case(project_id: str, body: CaseCreate, svc: Svc) -> CaseDetail:
    return svc.cases.create(project_id, body)


@router.get("/projects/{project_id}/cases/{case_id}", response_model=CaseDetail,
            summary="A case version with every reference resolved as present, changed or missing")
def get_case(project_id: str, case_id: str, svc: Svc,
             version: Annotated[int | None, Query(ge=1)] = None) -> CaseDetail:
    return svc.cases.get(project_id, case_id, version)


@router.patch("/projects/{project_id}/cases/{case_id}", response_model=Case,
              summary="Rename, describe or archive a case (does not create a version)")
def update_case(project_id: str, case_id: str, body: CaseUpdate, svc: Svc) -> Case:
    return svc.cases.update(project_id, case_id, body)


@router.post("/projects/{project_id}/cases/{case_id}/versions", response_model=CaseDetail,
             status_code=status.HTTP_201_CREATED, summary="Pin a new reference set as the next, permanent version")
def add_version(project_id: str, case_id: str, body: CaseVersionCreate, svc: Svc) -> CaseDetail:
    return svc.cases.add_version(project_id, case_id, body)
