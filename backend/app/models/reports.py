"""Report Studio contracts (Engine 11).

A *report definition* is an editable, versioned document stored in the project database (table ``reports``):
a title, description, audience and an ordered list of sections. Sections reference stored analysis results
(the shared results index) by id; nothing from a result is copied into the definition.

A *resolved report* is the definition with every referenced result looked up at render time. It is the single
input of every renderer (PDF, DOCX, XLSX, HTML, Markdown, JSON, CSV), so all formats say the same thing:

- findings are grouped by ``finding_class`` (facts, calculations, assumptions, inferences, recommendations,
  unverified statements, limitations) and never mixed;
- every metric carries its unit and basis; a metric without a value is "not computable" with its reason,
  never 0;
- a referenced result that is no longer in the results index is an explicit "missing result" block.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.results import (RESULT_ID_PATTERN, Direction, FindingClass, InputRef, MetricBasis, ResultStatus,
                                Severity)

REPORT_ID_PATTERN = r"^rpt_[0-9a-f]{16}$"
SECTION_ID_PATTERN = r"^[A-Za-z0-9_\-]{1,40}$"
RESOLVED_SCHEMA_VERSION = "workforge.report/1"

MAX_SECTIONS = 100
MAX_TEXT_CHARS = 100_000
MAX_TABLE_RESULTS = 12


class ReportFormat(StrEnum):
    pdf = "pdf"
    docx = "docx"
    xlsx = "xlsx"
    html = "html"
    md = "md"
    json = "json"
    csv = "csv"


# ---------------------------------------------------------------- definition (editable)
class _SectionBase(ApiModel):
    id: str | None = Field(None, pattern=SECTION_ID_PATTERN,
                           description="Stable section id; assigned by the server when omitted")
    heading: str | None = Field(None, max_length=300, description="Optional heading; a default is used when empty")


class TextSection(_SectionBase):
    type: Literal["text"] = "text"
    body: str = Field("", max_length=MAX_TEXT_CHARS,
                      description="User-written text (plain text or Markdown), always rendered as text")


class ResultSection(_SectionBase):
    type: Literal["result"] = "result"
    result_id: str = Field(pattern=RESULT_ID_PATTERN)
    include_metrics: bool = True
    include_findings: bool = True
    include_provenance: bool = True


class ResultsTableSection(_SectionBase):
    type: Literal["results_table"] = "results_table"
    result_ids: list[Annotated[str, Field(pattern=RESULT_ID_PATTERN)]] = Field(
        min_length=1, max_length=MAX_TABLE_RESULTS)
    metric_keys: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:\-]{1,120}$")]] | None = Field(
        None, max_length=500, description="Only these metric keys (all shared keys when omitted)")


class MethodologySection(_SectionBase):
    type: Literal["methodology"] = "methodology"


ReportSection = Annotated[TextSection | ResultSection | ResultsTableSection | MethodologySection,
                          Field(discriminator="type")]


class ReportDefinitionCreate(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    audience: str = Field("", max_length=200)
    sections: list[ReportSection] = Field(default_factory=list, max_length=MAX_SECTIONS)


class ReportDefinitionUpdate(ReportDefinitionCreate):
    """Full replacement of the editable fields. ``expected_version`` guards against lost updates."""
    expected_version: int | None = Field(None, ge=1)


class ReportDefinition(ReportDefinitionCreate):
    id: str = Field(pattern=REPORT_ID_PATTERN)
    project_id: str
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ReportSummary(ApiModel):
    id: str
    title: str
    audience: str
    section_count: int
    version: int
    created_at: datetime
    updated_at: datetime


class ReportDeleted(ApiModel):
    status: Literal["deleted"] = "deleted"


# ---------------------------------------------------------------- resolved model (render input)
class ResolvedMetric(ApiModel):
    key: str
    label: str
    value: float | int | str | bool | None
    display: str = Field(description="Value as shown in documents ('not computable' when value is None)")
    computable: bool
    not_computable_reason: str | None = None
    unit: str | None
    basis: MetricBasis
    direction: Direction
    group: str | None = None
    note: str | None = None


class ReportMetricRow(ResolvedMetric):
    """One metric of one included result (the flat metric table behind the CSV and XLSX formats)."""
    result_id: str
    module: str


class ResolvedFinding(ApiModel):
    id: str
    finding_class: FindingClass
    severity: Severity
    statement: str
    evidence: list[str] = Field(description="Evidence references as 'kind: ref (detail)'")


class FindingGroup(ApiModel):
    finding_class: FindingClass
    label: str
    description: str
    findings: list[ResolvedFinding]
    omitted: int = Field(0, description="Findings of this class not shown because of the per-group cap")


class ResolvedProvenance(ApiModel):
    engine: str
    engine_version: str
    deterministic: bool
    seed: int | None
    input_fingerprint: str
    parameters: dict[str, Any]
    parameters_text: str = Field(description="Parameters as canonical JSON (truncated when very long)")
    inputs: list[InputRef]


class ResultHeader(ApiModel):
    id: str
    module: str
    kind: str
    title: str
    status: ResultStatus
    status_explanation: str | None
    quality: str | None
    summary: str | None
    created_at: datetime


class ResolvedTextSection(ApiModel):
    type: Literal["text"] = "text"
    id: str
    heading: str
    body: str


class ResolvedResultSection(ApiModel):
    type: Literal["result"] = "result"
    id: str
    heading: str
    result_id: str
    missing: bool
    missing_reason: str | None = None
    result: ResultHeader | None = None
    include_metrics: bool
    include_findings: bool
    include_provenance: bool
    metrics: list[ResolvedMetric] = Field(default_factory=list)
    metrics_omitted: int = 0
    finding_groups: list[FindingGroup] = Field(default_factory=list)
    provenance: ResolvedProvenance | None = None


class ComparisonColumn(ApiModel):
    result_id: str
    title: str | None
    module: str | None
    missing: bool


class ComparisonCell(ApiModel):
    present: bool
    value: float | int | str | bool | None = None
    display: str


class ComparisonRow(ApiModel):
    key: str
    label: str
    unit: str | None
    basis: MetricBasis | None
    comparable: bool
    reason: str | None = Field(None, description="Why the values are not shown side by side")
    cells: list[ComparisonCell] = Field(default_factory=list, description="One per column; empty when not comparable")


class ResolvedResultsTableSection(ApiModel):
    type: Literal["results_table"] = "results_table"
    id: str
    heading: str
    columns: list[ComparisonColumn]
    rows: list[ComparisonRow]
    rows_omitted: int = 0
    comparable: bool = Field(description="True when at least one metric could be shown side by side")
    notes: list[str] = Field(default_factory=list)


class MethodologyEntry(ApiModel):
    result_id: str
    title: str
    module: str
    kind: str
    created_at: datetime
    status: ResultStatus
    quality: str | None
    provenance: ResolvedProvenance


class ResolvedMethodologySection(ApiModel):
    type: Literal["methodology"] = "methodology"
    id: str
    heading: str
    entries: list[MethodologyEntry]
    missing_result_ids: list[str]
    notes: list[str] = Field(default_factory=list)


ResolvedSection = Annotated[ResolvedTextSection | ResolvedResultSection | ResolvedResultsTableSection
                            | ResolvedMethodologySection, Field(discriminator="type")]


class ResolvedReportInfo(ApiModel):
    id: str
    title: str
    description: str
    audience: str
    version: int
    created_at: datetime
    updated_at: datetime


class ResolvedReport(ApiModel):
    schema_version: Literal["workforge.report/1"] = RESOLVED_SCHEMA_VERSION
    engine_version: str
    generated_at: datetime
    project_id: str
    project_name: str
    report: ResolvedReportInfo
    sections: list[ResolvedSection]
    included_result_ids: list[str] = Field(description="Every result referenced by the report, in first-use order")
    missing_result_ids: list[str]
    metric_table: list[ReportMetricRow] = Field(
        default_factory=list, description="All metrics of every included result, each result once (capped)")
    metric_table_omitted: int = 0
    notes: list[str] = Field(default_factory=list, description="Notes about how the report was resolved")
