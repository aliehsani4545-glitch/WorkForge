"""Report Studio endpoints: report definitions (CRUD, duplicate), preview (resolved model) and rendered content.

``GET .../content?format=`` renders on request and returns the file with a safe ``Content-Disposition`` name; the
desktop main process downloads it for ``window.workforge.files.saveReport``. Each rendering is recorded in the
results index (module ``report``), deduplicated per definition version, included results and format.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.services import Services, get_services
from app.models.reports import (ReportDefinition, ReportDefinitionCreate, ReportDefinitionUpdate, ReportDeleted,
                                ReportFormat, ReportSummary, ResolvedReport)

router = APIRouter(tags=["reports"])

Svc = Annotated[Services, Depends(get_services)]

_CONTENT_TYPES = {"application/pdf": {}, "application/json": {}, "text/html": {}, "text/markdown": {},
                  "text/csv": {},
                  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {},
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}


@router.get("/projects/{project_id}/reports", response_model=list[ReportSummary],
            summary="Report definitions, most recently updated first")
def list_reports(project_id: str, svc: Svc) -> list[ReportSummary]:
    return svc.reports.list(project_id)


@router.post("/projects/{project_id}/reports", response_model=ReportDefinition, status_code=status.HTTP_201_CREATED,
             summary="Create a report definition")
def create_report(project_id: str, body: ReportDefinitionCreate, svc: Svc) -> ReportDefinition:
    return svc.reports.create(project_id, body)


@router.get("/projects/{project_id}/reports/{report_id}", response_model=ReportDefinition,
            summary="One report definition")
def get_report(project_id: str, report_id: str, svc: Svc) -> ReportDefinition:
    return svc.reports.get(project_id, report_id)


@router.put("/projects/{project_id}/reports/{report_id}", response_model=ReportDefinition,
            summary="Replace a report definition's editable fields (409 when expected_version is stale)")
def update_report(project_id: str, report_id: str, body: ReportDefinitionUpdate, svc: Svc) -> ReportDefinition:
    return svc.reports.update(project_id, report_id, body)


@router.delete("/projects/{project_id}/reports/{report_id}", response_model=ReportDeleted,
               summary="Delete a report definition (rendered results in the results index are kept)")
def delete_report(project_id: str, report_id: str, svc: Svc) -> ReportDeleted:
    svc.reports.delete(project_id, report_id)
    return ReportDeleted()


@router.post("/projects/{project_id}/reports/{report_id}/duplicate", response_model=ReportDefinition,
             status_code=status.HTTP_201_CREATED, summary="Copy a report definition")
def duplicate_report(project_id: str, report_id: str, svc: Svc) -> ReportDefinition:
    return svc.reports.duplicate(project_id, report_id)


@router.get("/projects/{project_id}/reports/{report_id}/preview", response_model=ResolvedReport,
            summary="The report resolved against the results index (what every format renders)")
def preview_report(project_id: str, report_id: str, svc: Svc) -> ResolvedReport:
    return svc.reports.resolve(project_id, report_id)


@router.get("/projects/{project_id}/reports/{report_id}/content", response_class=Response,
            responses={200: {"content": _CONTENT_TYPES, "description": "The rendered report"}},
            summary="Render the report in one format (desktop main process downloads it)")
def report_content(project_id: str, report_id: str, svc: Svc,
                   format: Annotated[ReportFormat, Query()]) -> Response:  # noqa: A002 - API parameter name
    rendered = svc.reports.render(project_id, report_id, format)
    headers = {"Content-Disposition": f'attachment; filename="{rendered.file_name}"',
               "X-Content-Type-Options": "nosniff"}
    if rendered.notes:
        headers["X-WorkForge-Rendering-Notes"] = str(len(rendered.notes))
    return Response(content=rendered.content, media_type=rendered.media_type, headers=headers)
