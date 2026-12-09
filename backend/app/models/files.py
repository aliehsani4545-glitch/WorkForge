"""Phase 2 contracts: File Intelligence (Engine 01).

Authoritative. Change only with the lead architect's approval.

Honesty rules encoded in the contract:
* Excel formula *values* are never recalculated. ``value_source`` states
  whether a value is a literal or Excel's cached result from the last save.
* Table detection inside worksheets is heuristic and is labelled as such.
* Macros are detected but never executed.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel


class FileFormat(StrEnum):
    xlsx = "xlsx"
    xlsm = "xlsm"
    csv = "csv"
    tsv = "tsv"
    json = "json"
    ndjson = "ndjson"
    parquet = "parquet"
    # Documents (read for text and structure; they contain no data tables)
    txt = "txt"
    md = "md"
    xml = "xml"
    docx = "docx"
    pdf = "pdf"


class InferredType(StrEnum):
    integer = "integer"
    float = "float"
    boolean = "boolean"
    date = "date"
    datetime = "datetime"
    time = "time"
    duration = "duration"
    string = "string"
    mixed = "mixed"        # several incompatible types present
    empty = "empty"        # no non-null values


class DiagnosticLevel(StrEnum):
    info = "info"
    warning = "warning"
    error = "error"


class Diagnostic(ApiModel):
    level: DiagnosticLevel
    code: str = Field(examples=["formula_values_cached", "encoding_fallback", "macros_present"])
    message: str
    location: dict[str, Any] | None = Field(default=None, description="e.g. {'sheet': 'S1', 'cell': 'B2'}")


class ColumnProfile(ApiModel):
    index: int = Field(ge=0)
    name: str
    inferred_type: InferredType
    type_counts: dict[str, int] = Field(default_factory=dict,
                                        description="Count of non-null values per observed type")
    null_count: int = Field(ge=0)
    non_null_count: int = Field(ge=0)
    distinct_count: int | None = Field(default=None, description="Exact distinct non-null count, null if not computed")
    sample_values: list[Any] = Field(default_factory=list, description="Up to 5 distinct JSON-safe examples")
    formula_count: int = Field(default=0, ge=0, description="Excel only: cells in this column holding formulas")


class TableInspection(ApiModel):
    table_id: str = Field(description="Stable within the file, e.g. 'sheet:Data' or 'table:Sheet1!Table1' or 'data'")
    name: str
    kind: Literal["worksheet", "excel_table", "detected_region", "dataset"]
    detection: Literal["exact", "heuristic"] = Field(
        description="'exact' for file-declared structures; 'heuristic' for inferred header/region detection")
    sheet: str | None = None
    sheet_state: Literal["visible", "hidden", "veryHidden"] | None = None
    range: str | None = Field(default=None, description="A1 range of the data region (Excel only)")
    header_row: int | None = Field(default=None, description="1-based row used as header (Excel/CSV); null if none")
    row_count: int = Field(ge=0, description="Data rows, excluding the header")
    column_count: int = Field(ge=0)
    columns: list[ColumnProfile]
    duplicate_row_count: int = Field(ge=0, description="Data rows that exactly duplicate an earlier row")
    empty_row_count: int = Field(default=0, ge=0)
    preview: list[list[Any]] = Field(description="First N data rows, JSON-safe (dates as ISO strings)")
    preview_truncated: bool
    value_source: Literal["literal", "excel_cached", "mixed"] = Field(
        default="literal",
        description="'excel_cached' when formula cells show values cached by Excel at last save (not recalculated)")


class DefinedName(ApiModel):
    name: str
    value: str = Field(description="Reference or formula text as stored")
    scope: str | None = Field(default=None, description="Sheet name for sheet-scoped names; null = workbook")
    hidden: bool = False


class WorkbookMetadata(ApiModel):
    sheet_names: list[str]
    hidden_sheets: list[str]
    very_hidden_sheets: list[str]
    defined_names: list[DefinedName]
    formula_cell_count: int
    formulas_without_cached_value: int = Field(
        description="Formula cells whose cached value is missing: no stored result, so the value is unknown (e.g. "
                    "file never opened in Excel). Cached empty text is NOT counted here")
    formulas_with_empty_text_result: int | None = Field(
        default=None,
        description="Formula cells whose cached result is empty text (a known value, not missing). None: not "
                    "determined (records inspected before this was counted, where empty text was counted as missing)")
    has_macros: bool = Field(description="vbaProject present. Macros are NEVER executed.")
    external_link_count: int
    merged_cell_range_count: int
    data_validation_count: int
    conditional_format_count: int
    properties: dict[str, Any] = Field(default_factory=dict, description="Core document properties (creator, modified, ...)")


class DocumentHeading(ApiModel):
    level: int = Field(ge=1, le=9)
    text: str


class DocumentInspection(ApiModel):
    """Text and structure of a document file. Only counts and a capped preview are kept: the full text is
    never stored in the inspection record."""

    kind: Literal["text", "markdown", "xml", "docx", "pdf"]
    extraction: Literal["complete", "partial", "none"] = Field(
        description="complete: all text was read; partial: some content could not be decoded (see "
                    "diagnostics); none: no text could be extracted (e.g. a scanned PDF; OCR is not available)")
    char_count: int = Field(ge=0)
    word_count: int = Field(ge=0)
    line_count: int = Field(ge=0)
    paragraph_count: int = Field(ge=0)
    headings: list[DocumentHeading] = Field(default_factory=list, description="First 200 headings")
    headings_truncated: bool = False
    table_count: int = Field(default=0, ge=0, description="Markdown pipe tables, DOCX tables")
    page_count: int | None = Field(default=None, description="PDF only")
    pages_with_text: int | None = Field(default=None, description="PDF only")
    xml_root: str | None = Field(default=None, description="XML only: root element name")
    xml_element_counts: dict[str, int] = Field(default_factory=dict,
                                               description="XML only: the 50 most frequent element names")
    preview: str = Field(description="First characters of the extracted text")
    preview_truncated: bool


class FileInspection(ApiModel):
    format: FileFormat
    file_name: str
    size_bytes: int
    sha256: str
    encoding: str | None = Field(default=None, description="Text formats: detected encoding")
    delimiter: str | None = Field(default=None, description="CSV/TSV: detected delimiter")
    tables: list[TableInspection]
    workbook: WorkbookMetadata | None = None
    document: DocumentInspection | None = Field(default=None, description="Document formats only")
    diagnostics: list[Diagnostic]
    elapsed_ms: float
    engine_version: str = "1.0"


# ---------------------------------------------------------------- project files (Phase 2 API)
class ProjectFileStatus(StrEnum):
    attached = "attached"      # registered, not yet inspected
    inspected = "inspected"    # latest inspection matches the file on disk (by sha256 at inspection time)
    missing = "missing"        # original file no longer exists at the granted path
    failed = "failed"          # latest inspection job failed


class ProjectFileAttach(ApiModel):
    grant_id: str = Field(min_length=1, max_length=64)


class ProjectFile(ApiModel):
    id: str = Field(description="'pfl_<16 hex>'")
    project_id: str
    grant_id: str
    name: str
    extension: str
    size_bytes: int
    sha256: str | None = Field(default=None, description="From the latest inspection; null before inspection")
    status: ProjectFileStatus
    attached_at: datetime
    last_inspected_at: datetime | None = None
    latest_inspection_id: str | None = None


class InspectRequest(ApiModel):
    preview_rows: int | None = Field(default=None, ge=0, le=10_000,
                                     description="Defaults to AppSettings.default_preview_rows")


class InspectionRecord(ApiModel):
    inspection_id: str = Field(description="'ins_<16 hex>'")
    file_id: str
    project_id: str
    created_at: datetime
    sha256: str
    engine_version: str
    changed_since_previous: bool | None = Field(
        default=None, description="sha256 differs from the previous inspection; null for the first")
    inspection: FileInspection
