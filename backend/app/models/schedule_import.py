"""Contracts for importing an existing schedule from an Excel workbook into a scheduling model.

Two steps:

1. **Propose** (a job): WorkForge reads the workbook (never writes it, never runs macros) and
   returns ranked grid candidates. Each candidate lists its people, its date axis and every
   distinct cell value with a *suggested* meaning, a confidence and whether the user must confirm it.
2. **Apply**: the client sends only *decisions* (which candidate, which people, what each value
   means, shift times). The server re-reads the file, checks that it is unchanged (SHA-256), rejects
   any value without a decision and any uncertain item without explicit confirmation, then creates a
   scheduling model. Cell data is never accepted from the client.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.scheduling import Clock, Ident, ShiftType, Tag

Layout = Literal["people_rows", "days_rows", "long_list"]
AxisKind = Literal["dates", "day_numbers"]
ValueKind = Literal["shift", "absence", "off", "ignore", "unknown"]

MAX_DISTINCT_VALUES = 500


class GridAxis(ApiModel):
    kind: AxisKind
    index: int = Field(description="1-based row (people_rows) or column (days_rows, long_list) holding the days")
    first: int = Field(description="1-based first cell of the axis along the other dimension")
    last: int
    start_date: date | None = Field(description="First date (None for a day-number axis: the user must give it)")
    end_date: date | None
    source_days: int = Field(description="Cells on the axis that carry a day")
    span_days: int = Field(description="Calendar days from first to last date")
    weekdays_present: list[int] = Field(description="0 = Monday")
    gaps: int = Field(description="Calendar days inside the span that the source does not contain")
    duplicate_days: int = Field(0, description="Days that appear more than once on the axis (the first is used)")
    suggested_start: date | None = Field(None, description="Day-number axis only: a date found above the grid; "
                                                         "a hint the user must confirm")


class PersonCandidate(ApiModel):
    index: int = Field(description="1-based column (days_rows), row (people_rows) or ordinal of first appearance "
                                   "(long_list)")
    label: str
    filled_cells: int
    unknown_cells: int = Field(description="Formula cells without a cached value (unknown, never 'off')")
    empty_cells: int = 0
    suggested_include: bool = True
    note: str | None = None


class ValueSuggestion(ApiModel):
    value: str = Field(description="Cell text exactly as stored, trimmed")
    count: int
    kind: ValueKind
    confidence: float = Field(ge=0, le=1)
    needs_confirmation: bool
    reason: str
    shift_name: str | None = None
    start: Clock | None = None
    end: Clock | None = None


class GridCandidate(ApiModel):
    candidate_id: str = Field(description="Stable within one proposal, e.g. 'c1'")
    sheet: str
    sheet_state: Literal["visible", "hidden", "veryHidden"]
    layout: Layout
    axis: GridAxis
    label_index: int = Field(description="1-based row (days_rows) or column (people_rows) holding the people labels; "
                                         "for long_list the person column")
    value_column: int | None = Field(None, description="long_list only: the column holding the value")
    range: str
    people: list[PersonCandidate]
    values: list[ValueSuggestion] = Field(description="Distinct values, most frequent first")
    values_truncated: bool = False
    empty_cells: int = Field(description="Empty cells of the people suggested for import")
    unknown_cells: int
    formula_cells: int = Field(0, description="Grid cells holding formulas (cached or not): a computed copy "
                                              "cannot be written back")
    confidence: float = Field(ge=0, le=1)
    evidence: list[str]
    uncertainties: list[str]


class ScheduleImportProposal(ApiModel):
    file_id: str
    file_name: str
    sha256: str
    candidates: list[GridCandidate] = Field(description="Best first; may be empty")
    warnings: list[str]
    seconds: float


class ValueDecision(ApiModel):
    value: str
    kind: Literal["shift", "absence", "off", "ignore"]
    shift_id: Ident | None = Field(None, description="Required when kind = shift")
    confirmed: bool = Field(False, description="Required for every value the proposal marked needs_confirmation")


class PersonDecision(ApiModel):
    index: int
    include: bool = True
    name: str | None = Field(None, max_length=200, description="Override of the label (default: the label)")
    fte: float = Field(1.0, gt=0, le=1.5)
    qualifications: list[Tag] = Field(default_factory=list)


class AbsenceRegister(ApiModel):
    """A separate absence register in the same workbook: one row per absence (person, from, to[, kind])."""
    sheet: str = Field(min_length=1, max_length=255)
    header_row: int = Field(1, ge=1, le=1000, description="1-based row holding the column headings")
    person_column: str = Field(min_length=1, max_length=255, description="Heading of the person column")
    from_column: str = Field(min_length=1, max_length=255)
    to_column: str | None = Field(None, max_length=255, description="None: each row is a single day")
    kind_column: str | None = Field(None, max_length=255)
    kinds: list[str] | None = Field(None, max_length=50, description="Use only rows with these kinds (None: all)")
    confirmed: bool = Field(False, description="The user confirmed this mapping; required")


class ScheduleImportRequest(ApiModel):
    sha256: str = Field(description="Hash from the proposal; the import is refused if the file changed")
    candidate_id: str
    model_name: str = Field(min_length=1, max_length=200)
    start_date: date | None = Field(None, description="Required for a day-number axis; must then be confirmed")
    start_date_confirmed: bool = False
    empty_means: Literal["off", "unknown"] = Field(description="What an empty cell means (an assumption to confirm)")
    empty_confirmed: bool = False
    people: list[PersonDecision]
    values: list[ValueDecision]
    shifts: list[ShiftType] = Field(description="Shift definitions with times the user supplied or confirmed")
    shift_times_confirmed: bool = False
    derive_demand: bool = Field(False, description="Derive minimum/maximum staffing per shift and weekday from the "
                                                   "imported schedule (labelled as derived)")
    absence_register: AbsenceRegister | None = Field(None, description="Also import absences recorded in a separate "
                                                                       "register sheet")


class GridGeometry(ApiModel):
    """Where the imported grid sits, so that a schedule can be written back to the same cells."""
    axis_kind: AxisKind
    axis_index: int
    axis_first: int
    axis_last: int
    label_index: int
    value_column: int | None
    person_indexes: list[int] = Field(description="Every person line of the candidate, in order")
    employee_index: dict[str, int] = Field(description="Imported employee id -> person line (row or column)")


class ImportProvenance(ApiModel):
    file_id: str
    file_name: str
    sha256: str
    sheet: str
    range: str
    layout: Layout
    geometry: GridGeometry | None = Field(None, description="Absent on models imported before write-back existed")
    empty_means: Literal["off", "unknown"]
    demand_derived: bool
    decisions: list[ValueDecision]


class ScheduleImportReport(ApiModel):
    employees: int
    days: int
    source_days: int
    days_not_in_source: int
    assignments: int
    absence_days: int
    off_cells: int
    ignored_cells: int
    unknown_cells: int = Field(description="Formula cells without a cached value plus empty cells when empty means "
                                           "unknown: no assignment, no absence")
    demand_rows: int
    warnings: list[str]
    original_unchanged: bool
    absence_register: dict[str, Any] | None = Field(None, description="What the absence register contributed and "
                                                                      "what was skipped, with reasons")


class ScheduleImportResult(ApiModel):
    import_id: str
    model_id: str
    report: ScheduleImportReport
    provenance: ImportProvenance


class AppliedImport(ApiModel):
    model_id: str
    applied_at: datetime
    candidate_id: str
    report: ScheduleImportReport
    provenance: ImportProvenance


class ScheduleImportRecord(ApiModel):
    import_id: str
    project_id: str
    file_id: str
    created_at: datetime
    proposal: ScheduleImportProposal
    applied: list[AppliedImport] = Field(default_factory=list)
