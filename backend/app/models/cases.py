"""Analytical case model: a named, versioned set of references to what one analysis is about.

A case pins *references*, never copies: files, tables, scheduling/simulation/optimization models, stored results
and review imports, each with the fingerprint it had when pinned (computed by the server, never taken from the
client). Every change creates a new, permanent version that points at its parent, so the version chain is the
case's provenance. Reading a case resolves every reference against the project's current state and reports it as
``present``, ``changed`` (fingerprint differs from the pinned one) or ``missing``; nothing is silently re-pinned.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.models.common import ApiModel

CASE_ID_PATTERN = r"^cas_[0-9a-f]{16}$"
CASE_VERSION_ID_PATTERN = r"^csv_[0-9a-f]{16}$"
MAX_REFS = 200

CaseRefKind = Literal["file", "table", "schedule_model", "simulation_model", "optimization_model", "result",
                      "review_import"]
RefStatus = Literal["present", "changed", "missing"]


class CaseRefIn(ApiModel):
    kind: CaseRefKind
    ref: str = Field(min_length=1, max_length=200, description="Id of the referenced item (for 'table': the file id)")
    table_id: str | None = Field(None, min_length=1, max_length=1024, description="'table' only: the table id")
    role: str | None = Field(None, max_length=80, description="Free label, e.g. 'baseline' or 'current'")


class CaseRef(CaseRefIn):
    label: str = Field(description="Name of the item when pinned")
    fingerprint: str | None = Field(description="Fingerprint when pinned (SHA-256 or version); None if the item "
                                                "had none, e.g. a file never inspected")


class CaseVersion(ApiModel):
    id: str
    case_id: str
    version: int
    parent_id: str | None
    created_at: datetime
    note: str
    content_hash: str = Field(description="SHA-256 of the canonical reference list")
    refs: list[CaseRef]


class CaseVersionSummary(ApiModel):
    id: str
    version: int
    parent_id: str | None
    created_at: datetime
    note: str
    content_hash: str
    ref_count: int


class Case(ApiModel):
    id: str
    name: str
    description: str
    created_at: datetime
    updated_at: datetime
    latest_version: int
    archived: bool


class CaseCreate(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    refs: list[CaseRefIn] = Field(default_factory=list, max_length=MAX_REFS)
    note: str = Field("Created", max_length=1000)


class CaseUpdate(ApiModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=4000)
    archived: bool | None = None


class CaseVersionCreate(ApiModel):
    refs: list[CaseRefIn] = Field(max_length=MAX_REFS)
    note: str = Field(min_length=1, max_length=1000, description="What changed and why")
    expected_version: int | None = Field(None, ge=1, description="Refuse if the case has moved past this version")


class ResolvedRef(ApiModel):
    ref: CaseRef
    status: RefStatus
    current_label: str | None
    current_fingerprint: str | None
    explanation: str


class CaseDetail(ApiModel):
    case: Case
    version: CaseVersion
    resolved: list[ResolvedRef]
    counts: dict[str, int]
    versions: list[CaseVersionSummary]
