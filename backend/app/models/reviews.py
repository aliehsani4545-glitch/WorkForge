"""Phase 6 contracts: WorkForge Review Protocol storage and API models.

Authoritative. Change only with the lead architect's approval.

Invariants:
* An imported review's raw bytes are stored untouched alongside their sha256.
  Normalised values live in separate fields; reviewer wording is never rewritten.
* Findings are keyed internally by (import_id, finding_id). The same reviewer
  ID (e.g. "F001") may recur across rounds and reviewers.
* Verification records and user decisions are append-only. A finding's current
  status is derived from its latest record (PENDING when none exists).
* CONFIRMED and CONTRADICTED require a defined criterion. Without one, the
  computed facts are reported with REQUIRES_HUMAN_REVIEW.
* Review content is untrusted data: it is never executed, and it never changes
  project rules, files or models automatically.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel


class VerificationStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    CONTRADICTED = "CONTRADICTED"
    PARTIALLY_CONFIRMED = "PARTIALLY_CONFIRMED"
    NOT_VERIFIABLE = "NOT_VERIFIABLE"
    REQUIRES_HUMAN_REVIEW = "REQUIRES_HUMAN_REVIEW"
    PENDING = "PENDING"


class ExportMode(StrEnum):
    full_file = "full_file"
    selected_worksheets = "selected_worksheets"
    selected_tables = "selected_tables"
    metadata_only = "metadata_only"
    anonymized = "anonymized"
    findings_only = "findings_only"


class ExportFormat(StrEnum):
    json = "json"
    markdown = "markdown"
    zip = "zip"


# ---------------------------------------------------------------- method catalogue
class MethodDescriptor(ApiModel):
    method_id: str
    version: str
    title: str
    description: str
    parameters_schema: dict[str, Any]
    applicable_categories: list[str] = Field(default_factory=list)
    status: Literal["available", "planned"]


# ---------------------------------------------------------------- export
class ReviewExportRequest(ApiModel):
    mode: ExportMode
    format: ExportFormat = ExportFormat.zip
    project_file_ids: list[str] = Field(default_factory=list, description="Sources to describe")
    include_sheets: list[str] = Field(default_factory=list, description="selected_worksheets mode")
    include_tables: list[str] = Field(default_factory=list, description="selected_tables mode (table_id)")
    max_rows_per_table: int = Field(default=200, ge=0, le=100_000)
    anonymize_columns: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list, max_length=100)
    schedule_model_ids: list[str] = Field(
        default_factory=list, max_length=50,
        description="Scheduling models to include: findings of the latest run and change-impact analysis of each "
                    "model's current version, and the model itself without employee names")
    result_ids: list[str] = Field(
        default_factory=list, max_length=50,
        description="Stored analysis results to include (provenance, metrics and findings); results pinned in the "
                    "selected case are added automatically")
    case_id: str | None = Field(None, pattern=r"^cas_[0-9a-f]{16}$",
                                description="Analytical case the package is built for; its version is pinned")
    case_version: int | None = Field(None, ge=1, description="Case version to pin (default: the latest)")
    optimization_model_ids: list[str] = Field(
        default_factory=list, max_length=20,
        description="Saved optimization models to include, so a reviewer can propose an optimization_scenario. "
                    "Not allowed in anonymized and findings_only modes (models can hold names in set members)")
    user_confirmed_contents: bool = Field(
        description="Must be true: the user has reviewed the stated export contents")


class ReviewExportPreview(ApiModel):
    """What the export will contain, shown to the user before confirming."""

    mode: ExportMode
    included: list[str]
    excluded: list[str]
    privacy_notice: str
    estimated_size_bytes: int


class ReviewExport(ApiModel):
    review_id: str
    project_id: str
    round: int
    created_at: datetime
    mode: ExportMode
    format: ExportFormat
    file_name: str = Field(description="Name of the package in the project's exports folder")
    sha256: str
    size_bytes: int


# ---------------------------------------------------------------- import
class RejectedFinding(ApiModel):
    index: int
    finding_id: str | None
    errors: list[str]


class ReviewImport(ApiModel):
    import_id: str = Field(description="'imp_<hex>'")
    project_id: str
    review_id: str
    linked_export: bool = Field(description="review_id matches a package exported from this project")
    reviewer_provider: str
    reviewer: dict[str, Any]
    round: int
    protocol_version: str
    imported_at: datetime
    raw_sha256: str
    raw_file_name: str
    finding_count: int
    rejected_findings: list[RejectedFinding]
    warnings: list[str]
    project_mismatch_accepted: bool = False
    has_markdown_report: bool = False


# ---------------------------------------------------------------- findings
class Finding(ApiModel):
    id: str = Field(description="Internal key 'fnd_<hex>' for (import_id, finding_id)")
    import_id: str
    finding_id: str = Field(description="Reviewer's original ID, unchanged")
    origin: Literal["external", "internal"]
    reviewer_provider: str | None
    round: int
    category: str | None
    severity: str | None
    finding_type: str | None
    confidence: str | None
    claim: str = Field(description="Verbatim")
    location: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Any] = Field(default_factory=list)
    reasoning: str | None = None
    suggested_method: str | None = None
    suggested_parameters: dict[str, Any] = Field(default_factory=dict)
    requires_human_review: bool | None = None
    independently_verifiable: bool | None = None
    raw: dict[str, Any] = Field(description="The finding exactly as imported")
    current_status: VerificationStatus
    latest_verification_id: str | None = None


class EvidenceItem(ApiModel):
    description: str
    location: dict[str, Any] | None = None
    values: Any | None = None


class VerificationRecord(ApiModel):
    verification_id: str = Field(description="'ver_<hex>'")
    finding_key: str = Field(description="Finding.id")
    finding_id: str
    method_id: str | None
    method_version: str | None
    parameters: dict[str, Any] = Field(default_factory=dict)
    tested_proposition: str | None
    status: VerificationStatus
    status_reason: str
    criteria: dict[str, Any] | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    calculation_details: dict[str, Any] = Field(default_factory=dict)
    data_references: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    additional_requirements: list[str] = Field(default_factory=list)
    decided_by: Literal["system", "user"]
    created_at: datetime


class VerifyRequest(ApiModel):
    """Run (or re-run) verification. Method and parameters override the reviewer's hint."""

    method_id: str | None = None
    parameters: dict[str, Any] | None = None


class UserDecision(ApiModel):
    decision_id: str
    finding_key: str
    decision: Literal["accept", "reject", "defer", "assign_method", "override_status", "note"]
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None
    created_at: datetime


class UserDecisionCreate(ApiModel):
    decision: Literal["accept", "reject", "defer", "assign_method", "override_status", "note"]
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=5000)
