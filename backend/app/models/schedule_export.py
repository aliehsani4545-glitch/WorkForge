"""Contracts for exporting a solved schedule to Excel.

Two modes, both writing a **new file** into the project's export folder (never over an original):

* ``new_workbook``: a standalone workbook built by WorkForge (values only, no formulas or macros):
  schedule grid, shift legend, coverage, fairness and an "About" sheet with provenance.
* ``write_back``: a copy of the workbook a model was imported from, with the schedule written into
  the imported grid's cells. Formula cells are never overwritten. What a library save would lose
  is measured first; when anything would be lost the export is blocked until the user accepts the
  listed losses. The written copy is reopened and compared with the original cell by cell.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.workbook_structure import FeaturePreservation

ExportMode = Literal["new_workbook", "write_back"]
ExportStatus = Literal["written", "blocked"]


class ScheduleExportRequest(ApiModel):
    run_id: str
    result: str = Field("baseline", description="'baseline' or a scenario id of the run")
    mode: ExportMode
    model_id: str | None = Field(None, description="write_back: the imported model whose source workbook is used")
    accept_losses: bool = Field(False, description="write_back: write even though the measured save would lose "
                                                   "features (the losses are listed in the blocked record)")
    blocked_export_id: str | None = Field(None, description="Required with accept_losses: the blocked export whose "
                                                            "listed losses the user accepted")


class WritebackPlan(ApiModel):
    sheet: str
    sheet_state: str
    range: str
    target_cells: int = Field(description="Cells of imported people on days of the source")
    cells_to_change: int
    cells_unchanged: int
    formula_cells_skipped: int = Field(description="Target cells holding a formula: never overwritten")
    absence_cells_kept: int
    ignored_cells_kept: int
    unwritable_cells: int = Field(description="Assignments that cannot be expressed in the workbook")
    unwritable_reasons: list[str]
    employees_not_in_workbook: list[str] = Field(description="Employees of the result with no row/column in the "
                                                             "workbook (e.g. added in a scenario)")
    employees_without_result: list[str] = Field(description="Workbook people not in the result (e.g. removed in a "
                                                            "scenario): their cells are left unchanged")
    shift_codes: dict[str, str] = Field(description="Shift id -> code written into the workbook")
    off_code: str | None = Field(description="Code written where a shift is removed (None = the cell is cleared)")
    notes: list[str]


class ExportValidation(ApiModel):
    reopened: bool
    sheets: list[str]
    cells_checked: int
    mismatches: int
    mismatch_examples: list[str] = Field(description="At most 10, positions only")
    independent_cells_checked: int = Field(0, description="Cells decoded by the schedule importer reading the written "
                                                          "file on its own (independent of the export's coordinates)")
    independent_mismatches: int = 0
    independent_examples: list[str] = Field(default_factory=list, description="At most 10")
    ok: bool


class ScheduleExportRecord(ApiModel):
    export_id: str
    project_id: str
    run_id: str
    result: str
    mode: ExportMode
    created_at: datetime
    status: ExportStatus
    file_name: str | None
    sha256: str | None
    size_bytes: int | None
    model_id: str | None = None
    source_file_id: str | None = None
    source_sha256: str | None = None
    accepted_losses_of: str | None = Field(None, description="The blocked export whose losses were accepted")
    plan: WritebackPlan | None = None
    preservation: FeaturePreservation | None = Field(
        None, description="write_back: the measured save on a temporary copy when blocked; the written copy "
                          "compared with the original (target cells excluded) when written")
    validation: ExportValidation | None = None
    original_unchanged: bool | None = None
    recalculate_on_open: bool | None = Field(None, description="Whether the written file asks Excel to recalculate "
                                                               "formulas when it is opened")
    warnings: list[str]
    summary: str
