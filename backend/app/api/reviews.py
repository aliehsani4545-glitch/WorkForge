"""WorkForge Review Protocol endpoints (export side): method catalogue, export preview,
export jobs, export history and package download.

WorkForge never sends anything to an AI service: the package is a file the user
hands to a reviewer manually. Preview and export derive their contents from the
same plan (:meth:`ReviewService._plan`), so the preview the user confirms is what
the package states. The ``/content`` route returns the raw package bytes and is
meant for the desktop main process only (it is not on the renderer IPC allowlist).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.reviews import MethodDescriptor, ReviewExportPreview, ReviewExportRequest
from app.storage.reviews_store import ReviewExportRecord

router = APIRouter(tags=["reviews"])

Svc = Annotated[Services, Depends(get_services)]

_CONTENT_TYPES = {"application/zip": {"schema": {"type": "string", "format": "binary"}},
                  "application/json": {"schema": {"type": "string", "format": "binary"}},
                  "text/markdown": {"schema": {"type": "string", "format": "binary"}}}


@router.get("/review/methods", response_model=list[MethodDescriptor],
            summary="Verification method catalogue offered to reviewers")
def list_methods(svc: Svc) -> list[MethodDescriptor]:
    return svc.reviews.methods()


@router.post("/projects/{project_id}/reviews/exports/preview", response_model=ReviewExportPreview,
             summary="Preview what a review package export will contain (nothing is written)")
def preview_export(project_id: str, body: ReviewExportRequest, svc: Svc) -> ReviewExportPreview:
    return svc.reviews.preview(project_id, body)


@router.post("/projects/{project_id}/reviews/exports", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a review package export job (requires user_confirmed_contents)")
def start_export(project_id: str, body: ReviewExportRequest, svc: Svc) -> Job:
    return svc.reviews.start_export(project_id, body)


@router.get("/projects/{project_id}/reviews/exports", response_model=list[ReviewExportRecord],
            summary="Exported review packages and verification responses, newest first")
def list_exports(project_id: str, svc: Svc) -> list[ReviewExportRecord]:
    return svc.reviews.list_exports(project_id)


@router.get("/projects/{project_id}/reviews/exports/{export_id}", response_model=ReviewExportRecord,
            summary="One exported review package or verification response")
def get_export(project_id: str, export_id: str, svc: Svc) -> ReviewExportRecord:
    return svc.reviews.get_export(project_id, export_id)


@router.get("/projects/{project_id}/reviews/exports/{export_id}/content", response_class=Response,
            responses={200: {"content": _CONTENT_TYPES, "description": "The exported file, unchanged"}},
            summary="Download the exported file (desktop main process only)")
def export_content(project_id: str, export_id: str, svc: Svc) -> Response:
    data, media_type, file_name = svc.reviews.export_content(project_id, export_id)
    return Response(content=data, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"',
                             "X-Content-Type-Options": "nosniff"})
