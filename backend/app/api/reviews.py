"""WorkForge Review Protocol endpoints: method catalogue, export preview, export jobs,
export history and package download (export side); review import, findings,
verification jobs, user decisions, verification-response export, review history
and WorkForge's internal findings (import side, :mod:`app.storage.review_loop`).

Imported review content is untrusted data. Import never verifies; verification
and decisions never change project rules, files or models.

WorkForge never sends anything to an AI service: the package is a file the user
hands to a reviewer manually. Preview and export derive their contents from the
same plan (:meth:`ReviewService._plan`), so the preview the user confirms is what
the package states. The ``/content`` route returns the raw package bytes and is
meant for the desktop main process only (it is not on the renderer IPC allowlist).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import Field

from app.core.services import Services, get_services
from app.engines.review_protocol.compare import ReviewComparison
from app.models.common import ApiModel, Job
from app.models.optimization import SavedOptimizationModel
from app.models.reviews import (
    Finding,
    MethodDescriptor,
    ReviewExportPreview,
    ReviewExportRequest,
    ReviewImport,
    UserDecision,
    UserDecisionCreate,
    VerificationStatus,
    VerifyRequest,
)
from app.storage.review_loop import (
    FindingDetail,
    InternalFinding,
    ReviewHistoryEvent,
    ReviewImportDetail,
    ReviewImportRequest,
    ReviewRawContent,
    VerificationResponseRequest,
    VerifyAllRequest,
)
from app.storage.reviews_store import ReviewExportRecord
from app.storage.schedule_store import ScheduleModel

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


# ---------------------------------------------------------------- import
@router.post("/projects/{project_id}/reviews/imports", response_model=ReviewImportDetail,
             status_code=status.HTTP_201_CREATED,
             summary="Import a reviewer's response file (.json, .zip or .md); nothing is verified on import")
def import_review(project_id: str, body: ReviewImportRequest, svc: Svc) -> ReviewImportDetail:
    return svc.review_loop.import_review(project_id, body)


@router.get("/projects/{project_id}/reviews/imports", response_model=list[ReviewImport],
            summary="Imported reviews, newest first")
def list_imports(project_id: str, svc: Svc) -> list[ReviewImport]:
    return svc.review_loop.list_imports(project_id)


@router.get("/projects/{project_id}/reviews/compare", response_model=ReviewComparison,
            summary="Compare the findings of two imported reviews (alternative analyses); rule-based pairing, "
                    "agreement decided only by independent verification")
def compare_reviews(project_id: str, svc: Svc, a: Annotated[str, Query(max_length=64)],
                    b: Annotated[str, Query(max_length=64)]) -> ReviewComparison:
    return svc.review_loop.compare_imports(project_id, a, b)


@router.get("/projects/{project_id}/reviews/imports/{import_id}", response_model=ReviewImportDetail,
            summary="One imported review with its markdown report (plain text, verbatim)")
def get_import(project_id: str, import_id: str, svc: Svc) -> ReviewImportDetail:
    return svc.review_loop.get_import(project_id, import_id)


@router.get("/projects/{project_id}/reviews/imports/{import_id}/raw", response_model=ReviewRawContent,
            summary="The original imported file exactly as received (text for JSON/Markdown, null for ZIP)")
def get_import_raw(project_id: str, import_id: str, svc: Svc) -> ReviewRawContent:
    return svc.review_loop.import_raw(project_id, import_id)


@router.post("/projects/{project_id}/reviews/imports/{import_id}/verify-all", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job verifying the findings of an import (only PENDING ones by default)")
def verify_all(project_id: str, import_id: str, svc: Svc, body: VerifyAllRequest | None = None) -> Job:
    return svc.review_loop.start_verify_all(project_id, import_id, body or VerifyAllRequest())


@router.post("/projects/{project_id}/reviews/imports/{import_id}/verification-response", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job exporting WorkForge's verification response for an import")
def export_verification_response(project_id: str, import_id: str, svc: Svc,
                                 body: VerificationResponseRequest | None = None) -> Job:
    """Writes ``VRS-<YYYYMMDD>-<8 hex>.<ext>`` into the project's exports folder and records it as a
    ``verification_response`` export (download it through the export content route). The document
    holds the latest verification record of each selected finding, with round = import round + 1.
    The export record's ``mode`` is always ``findings_only``; it carries no meaning for verification
    responses."""
    return svc.review_loop.start_verification_response(project_id, import_id,
                                                       body or VerificationResponseRequest())


# ---------------------------------------------------------------- findings
@router.get("/projects/{project_id}/reviews/findings", response_model=list[Finding],
            summary="Imported findings with their current (derived) status")
def list_findings(project_id: str, svc: Svc,
                  status_: Annotated[VerificationStatus | None, Query(alias="status")] = None,
                  severity: str | None = None, category: str | None = None, provider: str | None = None,
                  round_: Annotated[int | None, Query(alias="round")] = None,
                  import_id: str | None = None) -> list[Finding]:
    return svc.review_loop.list_findings(project_id, status=status_, severity=severity, category=category,
                                         provider=provider, round=round_, import_id=import_id)


@router.get("/projects/{project_id}/reviews/findings/{finding_key}", response_model=FindingDetail,
            summary="One finding with its verification history and user decisions (oldest first)")
def get_finding(project_id: str, finding_key: str, svc: Svc) -> FindingDetail:
    return svc.review_loop.get_finding(project_id, finding_key)


@router.post("/projects/{project_id}/reviews/findings/{finding_key}/verify", response_model=Job,
             status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job verifying one finding with WorkForge's deterministic methods")
def verify_finding(project_id: str, finding_key: str, svc: Svc, body: VerifyRequest | None = None) -> Job:
    """A method or parameters given here are first recorded as an ``assign_method`` decision. Later
    verifications without an explicit method reuse the latest assignment; otherwise the reviewer's
    suggestion (only catalogued methods) applies."""
    return svc.review_loop.start_verify(project_id, finding_key, body or VerifyRequest())


@router.post("/projects/{project_id}/reviews/findings/{finding_key}/decisions", response_model=UserDecision,
             status_code=status.HTTP_201_CREATED,
             summary="Record a user decision on a finding (never changes rules, files or models)")
def create_decision(project_id: str, finding_key: str, body: UserDecisionCreate, svc: Svc) -> UserDecision:
    return svc.review_loop.create_decision(project_id, finding_key, body)


class ReviewScenarioRequest(ApiModel):
    expected_version: int | None = Field(None, ge=1, description="Refuse if the model has another version")


@router.post("/projects/{project_id}/reviews/findings/{finding_key}/schedule-scenario", response_model=ScheduleModel,
             summary="Add a reviewer's schedule_scenario proposal to its scheduling model as a saved scenario")
def add_schedule_scenario(project_id: str, finding_key: str, svc: Svc,
                          body: ReviewScenarioRequest | None = None) -> ScheduleModel:
    """An explicit user action: the model's baseline is unchanged; the scenario is solved in the Scheduling Lab."""
    finding = svc.review_loop.get_finding(project_id, finding_key).finding
    return svc.scheduling.add_review_scenario(project_id, finding, (body or ReviewScenarioRequest()).expected_version)


@router.post("/projects/{project_id}/reviews/findings/{finding_key}/optimization-scenario",
             response_model=SavedOptimizationModel, status_code=201,
             summary="Save a reviewer's optimization_scenario proposal as a new optimization model")
def add_optimization_scenario(project_id: str, finding_key: str, svc: Svc) -> SavedOptimizationModel:
    """An explicit user action: the proposal is applied to a copy; the original model is unchanged."""
    finding = svc.review_loop.get_finding(project_id, finding_key).finding
    return svc.optimization.add_review_scenario(project_id, finding)


# ---------------------------------------------------------------- history / internal findings
@router.get("/projects/{project_id}/reviews/history", response_model=list[ReviewHistoryEvent],
            summary="Chronological review timeline: exports, imports, verifications, decisions, responses")
def review_history(project_id: str, svc: Svc) -> list[ReviewHistoryEvent]:
    return svc.review_loop.history(project_id)


@router.get("/projects/{project_id}/reviews/internal-findings", response_model=list[InternalFinding],
            summary="WorkForge's own current findings for the inspected project files (not stored)")
def internal_findings(project_id: str, svc: Svc) -> list[InternalFinding]:
    return svc.review_loop.internal_findings(project_id)
