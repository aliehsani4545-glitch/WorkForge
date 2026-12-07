"""Universal analysis export contracts.

Every analysis module exports through one job (``analysis.export``): an adapter turns the stored result into a
format-independent document, a renderer writes it (PDF, XLSX, CSV, JSON, HTML, SVG, PNG) into the project's export
folder, and the export is recorded in the project's local export history. The bytes are served only to the desktop
main process, which saves them through a native Save dialog. Nothing leaves the computer.

Two modes, always labelled in the output:

* ``full``: everything the engine produced (long tables are capped only in PDF/HTML, which then name the data formats
  that hold every row);
* ``view``: the same filters, search, selection and sort as on screen (``view``), applied to one table; the output
  states that it is a filtered export and how many rows it holds out of how many.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from app.models.common import ApiModel

EXPORT_ID_PATTERN = r"^EXP-[0-9]{8}-[0-9a-f]{8}$"
ExportFormat = Literal["pdf", "xlsx", "csv", "json", "html", "png", "svg"]
ExportMode = Literal["full", "view"]
ExportModule = Literal["workbook_xray", "data_studio", "rule_builder", "statistics_lab", "simulation_lab",
                       "optimization_lab", "graph_studio", "scheduling_lab", "comparison_studio", "report_studio",
                       "model_studio", "review_center"]
SourceKind = Literal["xray", "result", "quality", "rule_run", "schedule_run", "review_findings", "report"]
_ID = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_\-.:]+$")]


class ExportSource(ApiModel):
    kind: SourceKind
    file_id: _ID | None = None
    table_id: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    result_id: _ID | None = None
    run_id: _ID | None = None
    report_id: _ID | None = None


ScalarValue = str | int | float | bool | None


class ViewFilter(ApiModel):
    column: str = Field(min_length=1, max_length=120)
    op: Literal["eq", "ne", "in", "contains", "gte", "lte", "is_null", "not_null"]
    value: ScalarValue = None
    values: list[ScalarValue] | None = Field(default=None, max_length=10_000)


class ViewSort(ApiModel):
    column: str = Field(min_length=1, max_length=120)
    desc: bool = False


class ExportView(ApiModel):
    table: str = Field(min_length=1, max_length=120, description="Id of the table in the export document")
    filters: list[ViewFilter] = Field(default_factory=list, max_length=50)
    search: str | None = Field(default=None, max_length=500)
    search_columns: list[str] = Field(default_factory=list, max_length=100)
    sort: list[ViewSort] = Field(default_factory=list, max_length=5)
    row_keys: list[Annotated[str, Field(max_length=500)]] | None = Field(
        default=None, max_length=100_000, description="The on-screen selection (values of key_column)")
    key_column: str | None = Field(default=None, max_length=120)
    columns: list[str] | None = Field(default=None, max_length=200)
    description: str = Field(default="", max_length=500, description="How the screen describes the view")


class AnalysisExportRequest(ApiModel):
    module: ExportModule
    source: ExportSource
    mode: ExportMode = "full"
    format: ExportFormat = "pdf"
    view: ExportView | None = Field(default=None, description="Required for mode 'view'")
    chart_id: str | None = Field(default=None, max_length=120, description="For PNG/SVG: which chart (default: all, "
                                                                            "one file per chart in a ZIP when several)")


class AnalysisExportRecord(ApiModel):
    id: str = Field(pattern=EXPORT_ID_PATTERN)
    project_id: str
    module: ExportModule
    module_label: str
    source: ExportSource
    source_label: str
    source_file_name: str | None
    source_file_sha256: str | None
    source_sha256: str = Field(description="SHA-256 of the canonical JSON of the exported engine payload")
    format: ExportFormat
    mode: ExportMode
    view: ExportView | None
    settings: dict[str, Any] = Field(description="Every parameter of the analysis and of the export")
    created_at: datetime
    status: Literal["completed"]
    file_name: str = Field(description="Stored file name in the project's export folder")
    suggested_file_name: str = Field(description="Readable name offered in the Save dialog")
    media_type: str
    size_bytes: int
    output_sha256: str
    analysis_complete: bool = Field(description="False when the source analysis was incomplete (labelled in the file)")
    rows_exported: int | None = Field(description="Rows of the view table (mode 'view'), else null")
    rows_total: int | None
    warnings: int
    notes: list[str] = Field(description="Rendering notes, e.g. capped tables or replaced characters")


class ExportFormatInfo(ApiModel):
    format: ExportFormat
    label: str
    description: str
    needs_chart: bool


class ExportCapabilities(ApiModel):
    modules: dict[str, str] = Field(description="Module id -> label")
    formats: list[ExportFormatInfo]
    modes: dict[str, str]
