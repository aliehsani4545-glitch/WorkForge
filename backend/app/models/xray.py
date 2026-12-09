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
from typing import Annotated, Literal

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


AnomalyClass = Literal["critical", "high", "medium", "low", "informational", "likely_intentional"]
AnalysisMode = Literal["fast", "deep"]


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
    explanation: str = Field(description="Why the cell was flagged")
    # ---- structure-aware classification (absent in records made before it existed)
    finding_key: str | None = Field(default=None, description="Stable key (includes both forms); used for exceptions")
    kind: Literal["formula_differs", "value_in_formula_run", "empty_in_formula_run"] = Field(
        default="formula_differs", description="formula_differs: the formula's pattern differs; value/empty_in_formula_run: "
        "a constant or empty cell interrupts a run of identical formulas (formula and normalized are then empty)")
    anomaly_class: AnomalyClass | None = Field(
        default=None, description="critical / high / medium / low / informational / likely_intentional; null in old records")
    class_reason: str | None = Field(default=None, description="Why the finding got its class")
    signals: list[str] = Field(default_factory=list, description="Structural signals used by the classifier")
    difference: str | None = Field(default=None, description="How the forms differ, e.g. offset_only, function_change")
    position: Literal["start", "interior", "end"] | None = Field(default=None, description="Position in the compared run")
    orthogonal_run: int | None = Field(default=None, description="Run of the cell's own form in the other direction")
    value_kind: str | None = Field(default=None, description="For run breaks: number / zero / text / empty_text / bool / error / empty")
    value_text: str | None = Field(default=None, description="For run breaks: the constant as text (max 100 characters)")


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


class AnomalySummary(ApiModel):
    by_class: dict[str, int] = Field(description="Findings (inconsistencies + run breaks) per anomaly class")
    by_kind: dict[str, int]
    unique_cells: int = Field(description="Distinct cells with at least one finding")
    by_sheet: dict[str, dict[str, int]] = Field(description="Sheet -> class -> count")
    note: str


class XRayAnalysisInfo(ApiModel):
    """What the analysis did, which limits applied and whether any was hit."""
    mode: AnalysisMode
    range_expansion_limit: int
    max_expanded_cells: int
    expanded_cells_used: int
    budget_exhausted: bool
    priority_ranges: list[str] = Field(default_factory=list)
    priority_ranges_expanded: list[str] = Field(default_factory=list)
    priority_ranges_not_referenced: list[str] = Field(default_factory=list)
    max_cycles: int
    cached_values_read: bool
    unknown_propagation: Literal["cell_level", "not_run"]
    complete: bool = Field(description="False when a limit, dynamic reference or unreadable part leaves a gap")
    incomplete_reasons: list[str] = Field(default_factory=list)
    step_seconds: dict[str, float] = Field(default_factory=dict)


class RangeNodeInfo(ApiModel):
    node: str = Field(description="'Sheet!A1:B20000'")
    sheet: str
    range: str
    cell_count: int
    reason: Literal["above_range_limit", "budget_exhausted", "whole_column_or_row"]
    referencing_formulas: int = Field(description="Formula cells that reference exactly this range")
    formula_cells_inside: int = Field(description="Formula cells inside the range (linked through the range node)")


class GraphCoverage(ApiModel):
    """Which parts of the dependency graph are complete, and why others are not."""
    formula_dependencies_complete: bool = Field(
        description="True when every formula-to-formula dependency is in the graph. Ranges kept as one node still "
                    "link to every formula cell inside them, so they do not break this.")
    formula_dependency_gaps: list[str] = Field(default_factory=list)
    cell_listing_complete: bool = Field(description="False when some ranges were not expanded into cell nodes")
    range_nodes_total: int
    range_nodes: list[RangeNodeInfo] = Field(description="Largest ranges kept as single nodes (at most 500)")
    range_nodes_truncated: bool
    explanation: str


class ValueStateReport(ApiModel):
    """Cached values as stored in the file. Formulas are never evaluated and no value is estimated."""
    cached_values_read: bool
    formula_cells: dict[str, int] = Field(description="cached_number / cached_zero / cached_text / cached_empty_text / "
                                                      "cached_bool / cached_error / missing_cache")
    constant_cells: dict[str, int] = Field(description="number / zero / text / empty_text / bool / error")
    missing_cache_cells: list[str] = Field(description="Formula cells without a cached value (at most 200 listed)")
    missing_cache_total: int
    depends_on_unknown: int = Field(description="Formula cells WITH a cached value that depends (transitively) on a formula "
                                                "without a cached value; their stored value may be stale")
    depends_on_unknown_by_sheet: dict[str, int]
    depends_on_unknown_cells: list[str] = Field(
        default_factory=list, description="Formula cells that depend on an unknown value (at most 5,000 listed, sorted); "
                                          "empty in records made before this was stored")
    referenced_empty_cells: int = Field(description="Distinct empty cells read by single-cell references (empty, not 0)")
    referenced_empty_examples: list[str]
    propagation_complete: bool
    explanation: str


class SheetArchitecture(ApiModel):
    name: str
    state: Literal["visible", "hidden", "veryHidden"]
    role: Literal["input", "configuration", "central_calculation", "intermediate_calculation", "output",
                  "log_history", "documentation", "isolated",
                  "hidden_support"] = Field(description="Technical role from dependency structure. 'hidden_support' "
                                                        "appears only in records made before visibility became the "
                                                        "separate hidden_support flag")
    confidence: Literal["high", "medium", "low"] | None = Field(
        default=None, description="How strongly the structural signals support the role (None in older records)")
    hidden_support: bool = Field(default=False, description="Hidden or very hidden sheet that other sheets read")
    name_hint: str | None = Field(default=None, description="Role suggested by the sheet name, if any. A name hint "
                                                            "only adjusts confidence; it never decides a role alone "
                                                            "with high confidence")
    alternatives: list[str] = Field(default_factory=list, description="Other roles the same structure fits")
    evidence: list[str]
    layer: int = Field(description="Position in the sheet flow (0 = reads no other sheet)")
    formula_count: int
    constant_count: int
    precedent_sheets: list[str] = Field(description="Sheets this sheet reads")
    dependent_sheets: list[str] = Field(description="Sheets that read this sheet")
    betweenness: float
    articulation_point: bool


class Bottleneck(ApiModel):
    kind: Literal["sheet", "cell", "range"]
    ref: str
    metric: str
    value: float
    explanation: str


class WorkbookArchitecture(ApiModel):
    sheets: list[SheetArchitecture]
    bottlenecks: list[Bottleneck]
    layers: list[list[str]]
    method: str = Field(default="", description="How roles and confidence are derived (thresholds included)")
    sheet_cycles: list[list[str]]
    disclaimer: str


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
    run_breaks: list[FormulaInconsistency] = Field(
        default_factory=list, description="Constant or empty cells interrupting a run of identical formulas")
    anomaly_summary: AnomalySummary | None = None
    analysis: XRayAnalysisInfo | None = None
    graph_coverage: GraphCoverage | None = None
    value_states: ValueStateReport | None = None
    architecture: WorkbookArchitecture | None = None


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
    mode: AnalysisMode = Field(default="deep", description="fast: smaller expansion budget, no cell-level unknown "
                                                            "propagation; deep: full budgets")
    priority_ranges: list[Annotated[str, Field(min_length=3, max_length=300)]] = Field(
        default_factory=list, max_length=50,
        description="Ranges ('Sheet!A1:B9') to expand into cell nodes first, before the general budget")


class XRayExceptionCreate(ApiModel):
    finding_keys: list[Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]] = Field(min_length=1, max_length=5000)
    note: str = Field(default="", max_length=2000)


class XRayException(ApiModel):
    id: str
    file_id: str
    finding_key: str
    sheet: str
    cell: str
    direction: str
    kind: str
    normalized: str
    expected_normalized: str
    anomaly_class: str | None
    note: str
    created_at: datetime
    status: Literal["matched", "stale"] = Field(description="matched: the finding is in the latest X-Ray; stale: the "
                                                            "formula changed or is no longer flagged")


class XRayExceptionDeleted(ApiModel):
    status: Literal["deleted"] = "deleted"


class XRayGraphNode(ApiModel):
    id: str
    sheet: str
    kind: Literal["formula", "constant", "empty", "range", "external"]
    formula: str | None = None
    value_state: str | None = None
    cell_count: int | None = None
    depth: int


class XRayGraphEdge(ApiModel):
    source: str = Field(description="The cell that reads")
    target: str = Field(description="The cell or range that is read (reads), or the cell inside the range (contains)")
    kind: Literal["reads", "contains"] = "reads"


class XRayGraphQuery(ApiModel):
    center: str
    direction: Literal["upstream", "downstream", "both"]
    depth: int
    nodes: list[XRayGraphNode]
    edges: list[XRayGraphEdge]
    truncated: bool
    limit: int
    complete: bool
    notes: list[str]


class XRayRangeDetail(ApiModel):
    range: str
    sheet: str
    cell_count: int
    formula_cells: int
    constant_cells: int
    empty_cells: int
    members: list[XRayGraphNode] = Field(description="Non-empty cells in the range (formulas first), one page")
    members_offset: int
    members_total: int
    referenced_exactly_by: list[str] = Field(description="Formula cells whose reference is exactly this range (one page)")
    referenced_exactly_total: int
    overlapping_references: int = Field(description="References (any area) that overlap this range")
    expanded_in_analysis: bool
    reason: str | None
    notes: list[str]


class XRayIndexStatus(ApiModel):
    xray_id: str
    available: bool = Field(description="False for X-Rays made before the index existed: re-analyse to build one")
    size_bytes: int | None


class XRayNodeHit(ApiModel):
    id: str
    kind: Literal["formula", "constant", "range", "sheet"]
    sheet: str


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


# ---------------------------------------------------------------- focused analysis (from the stored index)
class XRayFocusRequest(ApiModel):
    """Cell-level analysis of chosen sheets or ranges, answered from the stored dependency index (no re-analysis)."""
    targets: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        min_length=1, max_length=50, description="Sheet names ('Calc') or ranges ('Calc!A1:H500', 'Calc!A:C')")
    direction: Literal["upstream", "downstream", "both"] = "both"
    unit_size: int = Field(default=5_000, ge=100, le=50_000,
                           description="Formula cells per unit; each finished unit is saved, so a cancelled run "
                                       "resumes from the next unit")
    list_limit: int = Field(default=200, ge=0, le=5_000, description="Cells listed per list in each unit")


class FocusInputs(ApiModel):
    """Distinct cells read directly by the unit's formulas (single cells and every cell of every range)."""
    formula_cells: int
    constant_cells: int
    empty_cells: int
    ranges_read: int


class FocusUnit(ApiModel):
    unit_id: str = Field(description="'<target index>:<chunk index>'; stable for the same request and index")
    target: str
    sheet: str
    area: str = Field(description="First to last formula cell of the unit (row order)")
    formula_cells: int
    approximate_cells: int = Field(description="Formula cells whose upstream contains a dynamic (INDIRECT/OFFSET) or "
                                               "unresolved reference: their dependencies may be incomplete")
    missing_cache_cells: int
    depends_on_unknown_cells: int = Field(description="Formula cells that depend (transitively) on a formula "
                                                      "without a cached value, whether or not they have a cached "
                                                      "value themselves")
    depends_on_unknown_examples: list[str]
    depends_on_unknown_with_cache: int = Field(0, description="Of depends_on_unknown_cells, those that have a cached "
                                                              "value: it may be stale. This is the same measure as "
                                                              "the X-Ray's value_states.depends_on_unknown")
    upstream_formulas: int | None = Field(description="Formula cells outside the unit it depends on; None when "
                                                      "upstream was not requested")
    upstream_by_sheet: dict[str, int]
    upstream_missing_cache: int | None
    upstream_dynamic_examples: list[str]
    downstream_formulas: int | None = Field(description="Formula cells outside the unit that depend on it")
    downstream_by_sheet: dict[str, int]
    downstream_examples: list[str]
    inputs: FocusInputs
    seconds: float


class FocusCoverage(ApiModel):
    """Distinct formula cells in the targets. analysed + approximate + not_analysed == target_formula_cells."""
    target_formula_cells: int
    analysed: int = Field(description="Cell-level dependencies complete (no dynamic or unresolved reference upstream)")
    approximate: int = Field(description="Analysed, but a dynamic or unresolved reference upstream may hide "
                                         "dependencies")
    not_analysed: int = Field(description="In units not run yet (cancelled or still running)")
    units_total: int
    units_done: int
    fraction_analysed: float = Field(description="(analysed + approximate) / target_formula_cells")
    workbook_formula_cells: int
    outside_targets: int = Field(description="Formula cells of the workbook outside every target (not part of this "
                                             "focused analysis; the main X-Ray still covers them)")
    explanation: str


class XRayFocusRecord(ApiModel):
    focus_id: str
    xray_id: str
    file_id: str
    created_at: datetime
    updated_at: datetime
    sha256: str = Field(description="Workbook hash of the X-Ray the index belongs to; checked before every run")
    status: Literal["running", "partial", "complete"]
    stale: bool = Field(default=False, description="True when a newer X-Ray exists: the result belongs to an older "
                                                   "analysis and cannot be resumed")
    request: XRayFocusRequest
    targets_resolved: list[str] = Field(description="Each target as resolved: 'Sheet!A1:XFD1048576' for a sheet")
    units: list[FocusUnit]
    pending_units: list[str] = Field(description="unit_id of every unit not run yet")
    coverage: FocusCoverage
    workbook_depends_on_unknown: int = Field(description="Formula cells in the whole workbook that depend on a "
                                                         "formula without a cached value (exact, from the index)")
    workbook_depends_on_unknown_with_cache: int = Field(description="Of those, cells that have a cached value (it may "
                                                                    "be stale)")
    method: str
