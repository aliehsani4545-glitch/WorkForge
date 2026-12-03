"""Phase 3 contracts: Workbook X-Ray (Engine 03).

Authoritative. Change only with the lead architect's approval.

Honesty rules:
* X-Ray analyses formula *text* statically. It does not evaluate formulas.
* Dynamic references (INDIRECT, OFFSET, INDEX returning references) cannot be
  resolved statically. They are reported, and the dependency graph is labelled
  incomplete for those cells.
* Cycle detection covers the dependency graph *as analysed* (static references
  only), which is exactly what the spec requires.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.files import Diagnostic


class Reference(ApiModel):
    raw: str = Field(description="Reference text as written in the formula")
    kind: Literal["cell", "range", "whole_column", "whole_row", "named", "structured", "external", "error"]
    sheet: str | None = Field(default=None, description="Target sheet; null means the formula's own sheet")
    target: str | None = Field(default=None, description="Normalised A1 target without $, e.g. 'B4:F4'")
    external_workbook: str | None = None


class FormulaCell(ApiModel):
    sheet: str
    cell: str = Field(description="A1 address, e.g. 'G24'")
    row: int = Field(ge=1)
    column: int = Field(ge=1)
    formula: str = Field(description="Formula text as stored, starting with '='")
    normalized: str = Field(description="Relative (R1C1-style) form used to compare formula patterns")
    references: list[Reference]
    functions: list[str] = Field(description="Upper-case function names used")
    is_volatile: bool = Field(description="Uses NOW, TODAY, RAND, RANDBETWEEN, OFFSET, INDIRECT, CELL or INFO")
    has_dynamic_reference: bool = Field(description="Uses INDIRECT or OFFSET (targets not statically resolvable)")
    has_error_literal: bool = Field(description="Contains #REF!, #NAME?, #DIV/0!, #VALUE!, #N/A, #NUM! or #NULL!")


class FormulaGroup(ApiModel):
    """A maximal run of adjacent cells (same row or column) sharing one normalised formula."""

    group_id: str
    sheet: str
    normalized: str
    example_formula: str
    orientation: Literal["row", "column", "single"]
    range: str = Field(description="A1 range covered by the run, e.g. 'G4:G23'")
    cell_count: int = Field(ge=1)


class FormulaInconsistency(ApiModel):
    """A formula that differs from the pattern its neighbours in the same run share.

    Detection rule: for a formula cell X, look at the contiguous formula cells
    in the same column (and, separately, the same row). If at least
    ``min_neighbors`` of them share one normalised form that differs from X's,
    and they lie on both sides of X or form a run of at least that length
    adjacent to X, then X is flagged. The expected form must also strictly
    outnumber X's own form in that run. Without this guard, the boundary cells
    of two equal-sized blocks would flag each other. A totals row directly
    below a run *is* flagged, which mirrors Excel's "inconsistent formula"
    check. A flag is a *potential problem*, not proof of an error. Majority
    counts include the cell itself.
    """

    sheet: str
    cell: str
    formula: str
    normalized: str
    expected_normalized: str
    expected_example_cell: str
    expected_example_formula: str
    direction: Literal["row", "column"]
    region: str = Field(description="A1 range of the surrounding run including the cell")
    matching_neighbors: int = Field(ge=1)
    differing_neighbors: int = Field(ge=0)
    finding_class: Literal["potential_problem"] = "potential_problem"
    explanation: str


class SheetSummary(ApiModel):
    name: str
    state: Literal["visible", "hidden", "veryHidden"]
    dimensions: str | None
    formula_count: int
    constant_cell_count: int
    outgoing_reference_count: int = Field(description="References from this sheet's formulas to other sheets")
    incoming_reference_count: int = Field(description="References from other sheets into this sheet")


class SheetEdge(ApiModel):
    source_sheet: str
    target_sheet: str = Field(description="May be an external workbook label like '[1]Sheet1'")
    reference_count: int
    external: bool = False


class DependencyCycle(ApiModel):
    cells: list[str] = Field(description="Qualified addresses 'Sheet!A1' forming a cycle, in order")


class BrokenReference(ApiModel):
    sheet: str
    cell: str
    formula: str
    reason: Literal["ref_error", "missing_sheet", "undefined_name", "external_reference", "out_of_bounds"]
    detail: str


class NamedRangeCheck(ApiModel):
    name: str
    value: str
    scope: str | None
    valid: bool
    reason: str | None = Field(default=None, description="Why invalid, e.g. 'missing_sheet', 'ref_error'")
    referenced_by_count: int = Field(description="Formula cells referring to this name")


class DependencyGraphSummary(ApiModel):
    node_count: int
    edge_count: int
    formula_nodes: int
    range_nodes: int = Field(description="Ranges kept as single nodes (not expanded) above the expansion limit")
    complete: bool = Field(description="False if dynamic references or limits made the graph incomplete")
    incompleteness_reasons: list[str] = Field(default_factory=list)


class ExcelTableDef(ApiModel):
    """A declared Excel table (ListObject), kept so structured references can be resolved from the record."""
    name: str
    sheet: str
    ref: str = Field(description="A1 range of the whole table, header and totals rows included")
    columns: list[str]
    header_rows: int
    totals_rows: int


class WorkbookXRay(ApiModel):
    file_name: str
    sha256: str
    sheets: list[SheetSummary]
    formula_count: int
    formulas: list[FormulaCell]
    formulas_truncated: bool = Field(description="True if more formulas exist than max_formulas returned")
    groups: list[FormulaGroup]
    inconsistencies: list[FormulaInconsistency]
    sheet_edges: list[SheetEdge]
    dependency_graph: DependencyGraphSummary
    cycles: list[DependencyCycle]
    cycles_truncated: bool
    broken_references: list[BrokenReference]
    named_ranges: list[NamedRangeCheck]
    volatile_cell_count: int
    dynamic_reference_cells: list[str] = Field(description="Qualified addresses using INDIRECT/OFFSET")
    function_usage: dict[str, int] = Field(description="Function name -> number of formula cells using it")
    diagnostics: list[Diagnostic]
    elapsed_ms: float
    engine_version: str = "1.0"
    excel_tables: list[ExcelTableDef] | None = Field(
        default=None, description="Declared Excel tables; None in records made before tables were stored")


class FormulaPatternComparison(ApiModel):
    """Deterministic answer to: does the formula at a cell differ from comparable cells?

    Used by the Cross-Validation Engine (method 'formula_pattern_comparison').
    """

    sheet: str
    cell: str
    exists: bool = Field(description="False if the cell holds no formula")
    formula: str | None
    normalized: str | None
    column_run: list[str] = Field(default_factory=list, description="Contiguous formula cells in the same column")
    row_run: list[str] = Field(default_factory=list)
    column_majority_normalized: str | None = None
    column_majority_count: int = 0
    row_majority_normalized: str | None = None
    row_majority_count: int = 0
    differs_from_column_majority: bool | None = None
    differs_from_row_majority: bool | None = None
    flagged_inconsistency: FormulaInconsistency | None = None
    comparable_cells: list[dict[str, str]] = Field(
        default_factory=list, description="[{cell, formula, normalized}] neighbours used as evidence (max 20)")


class FormulaChange(ApiModel):
    sheet: str
    cell: str
    left: str | None = Field(description="Formula in the left/older workbook; null if added")
    right: str | None = Field(description="Formula in the right/newer workbook; null if removed")
    pattern_changed: bool = Field(description="Normalised form differs (not just shifted references)")


class WorkbookFormulaDiff(ApiModel):
    left_file: str
    right_file: str
    left_sha256: str
    right_sha256: str
    sheets_added: list[str]
    sheets_removed: list[str]
    formulas_added: int
    formulas_removed: int
    formulas_changed: int
    changes: list[FormulaChange]
    changes_truncated: bool
    diagnostics: list[Diagnostic]


# ---------------------------------------------------------------- API records (Phase 3)
class XRayRequest(ApiModel):
    max_formulas: int = Field(default=100_000, ge=0, le=1_000_000)
    min_neighbors: int = Field(default=2, ge=1, le=100)


class XRayRecord(ApiModel):
    xray_id: str = Field(description="'xry_<16 hex>'")
    file_id: str
    project_id: str
    created_at: datetime
    sha256: str
    parameters: XRayRequest
    xray: WorkbookXRay


class XRayDiffRequest(ApiModel):
    left_file_id: str
    right_file_id: str
