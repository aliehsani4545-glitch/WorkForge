"""Universal analysis export: one endpoint family for every module.

``POST .../exports`` starts a background job (progress and cancel through the jobs API) that reads a stored
result, builds the export document and writes the file into the project's export folder. ``GET .../exports``
is the local export history. ``GET .../exports/{id}/content`` returns the bytes and is reachable only from the
desktop main process, which saves them through a native Save dialog.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.exports import AnalysisExportRecord, AnalysisExportRequest, ExportCapabilities, ExportModule

router = APIRouter(tags=["exports"])

Svc = Annotated[Services, Depends(get_services)]

_CONTENT = {m: {} for m in ("application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            "text/csv", "application/zip", "application/json", "text/html", "image/png",
                            "image/svg+xml")}


@router.get("/exports/capabilities", response_model=ExportCapabilities,
            summary="Modules, formats and modes the analysis export supports")
def export_capabilities(svc: Svc) -> ExportCapabilities:
    return svc.exports.capabilities()


@router.post("/projects/{project_id}/exports", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start an analysis export (full report or current view) as a background job")
def start_analysis_export(project_id: str, body: AnalysisExportRequest, svc: Svc) -> Job:
    return svc.exports.start(project_id, body)


@router.get("/projects/{project_id}/exports", response_model=list[AnalysisExportRecord],
            summary="Local export history, newest first (optionally for one module)")
def list_analysis_exports(project_id: str, svc: Svc, module: Annotated[ExportModule | None, Query()] = None,
                          limit: Annotated[int, Query(ge=1, le=500)] = 200) -> list[AnalysisExportRecord]:
    return svc.exports.list(project_id, module, limit)


@router.get("/projects/{project_id}/exports/{export_id}", response_model=AnalysisExportRecord,
            summary="One export with its settings, source fingerprints and rendering notes")
def get_analysis_export(project_id: str, export_id: str, svc: Svc) -> AnalysisExportRecord:
    return svc.exports.get(project_id, export_id)


@router.get("/projects/{project_id}/exports/{export_id}/content", response_class=Response,
            responses={200: {"content": _CONTENT, "description": "The exported file, unchanged"}},
            summary="Download the exported file (desktop main process only)")
def analysis_export_content(project_id: str, export_id: str, svc: Svc) -> Response:
    data, media_type, name = svc.exports.content(project_id, export_id)
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace('"', "_")
    return Response(content=data, media_type=media_type,
                    headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; "
                                                    f"filename*=UTF-8''{quote(name)}",
                             "X-Content-Type-Options": "nosniff"})
