"""Workbook Structure Intelligence contracts (engine: ``workbook_structure``).

Concepts kept strictly apart:

* **Worksheet**: a sheet of the workbook (``SheetStructure``).
* **Excel table**: a structured table declared in the file (``xl/tables/*``); ``RegionType.excel_table``,
  ``detection = "declared"``.
* **Detected region**: a rectangular block found by layout analysis; ``detection = "detected"``. It is
  never called a table unless its type says ``data_table`` and the UI labels it as detected.

Every classification carries a confidence (0-1), the evidence it rests on and its uncertainties.
Formula cells are analysed statically: nothing is recalculated and macros are never executed.
"""

from __future__ import annotations

from datetime import datetime

from enum import StrEnum
from typing import Literal, TypedDict

from pydantic import Field

from app.models.common import ApiModel


class CellState(StrEnum):
    """Explicit state of a cell's value. A formula without a cached result is *unknown*, never empty or 0."""
    empty = "empty"
    literal = "literal"
    formula_cached = "formula_cached"
    formula_missing_cache = "formula_missing_cache"
    formula_error = "formula_error"              # cached result is an Excel error (#REF!, #N/A, ...)
    formula_unresolved = "formula_unresolved"    # refers to a sheet that does not exist
    formula_unsupported = "formula_unsupported"  # array / data-table formulas, unparsable text


class RegionType(StrEnum):
    excel_table = "excel_table"
    data_table = "data_table"
    schedule_matrix = "schedule_matrix"
    dashboard = "dashboard"
    configuration = "configuration"
    lookup = "lookup"
    calculation = "calculation"
    log = "log"
    documentation = "documentation"
    form = "form"
    unknown = "unknown"


class SheetCategory(StrEnum):
    dashboard = "dashboard"
    data_input = "data_input"
    configuration = "configuration"
    reference_data = "reference_data"
    calculation_engine = "calculation_engine"
    historical_records = "historical_records"
    output = "output"
    reporting = "reporting"
    documentation = "documentation"
    hidden_operational = "hidden_operational"
    unknown = "unknown"


class Evidence(ApiModel):
    kind: str = Field(description="Machine-readable evidence kind, e.g. 'formula_share', 'merged_cells'")
    detail: str
    weight: float = Field(description="Contribution to the score; name-based evidence is kept small")


class Classification(ApiModel):
    category: str
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence]


class ColumnInfo(ApiModel):
    column: str = Field(description="Column letter")
    header: str | None
    dominant_type: str = Field(description="text / number / date / bool / formula / mixed / empty")
    type_counts: dict[str, int]
    unknown_count: int = Field(0, description="Formula cells without a cached value (unknown, not empty)")


class CellStateCounts(ApiModel):
    empty: int = 0
    literal: int = 0
    formula_cached: int = 0
    formula_missing_cache: int = 0
    formula_error: int = 0
    formula_unresolved: int = 0
    formula_unsupported: int = 0


class Region(ApiModel):
    region_id: str = Field(description="Stable within the file: 'rg:<sheet>!<range>'")
    sheet: str
    range: str
    detection: Literal["declared", "detected"]
    type: RegionType
    labels: list[str] = Field(default_factory=list, description="Secondary labels, e.g. 'hidden_operational'")
    confidence: float = Field(ge=0, le=1)
    needs_review: bool
    alternatives: list[Classification] = Field(default_factory=list)
    evidence: list[Evidence]
    uncertainties: list[str]
    header_row: int | None = None
    columns: list[ColumnInfo] = Field(default_factory=list)
    cell_states: CellStateCounts
    referenced_by_formulas: int = Field(0, description="Formula references (from anywhere) that point into this region")
    references_out: int = Field(0, description="References from formulas in this region to other sheets")
    title: str | None = Field(None, description="Nearest heading text above or inside the block, if any")


class FormulaFamily(ApiModel):
    family_id: str
    sheet: str
    normalized: str = Field(description="Relative R1C1 form shared by every member")
    example_cell: str
    example_formula: str
    cell_count: int
    ranges: list[str] = Field(description="Bounding ranges of the runs (at most 5 listed)")
    functions: list[str]
    complexity: int = Field(description="Tokens x nesting depth of the example (higher = harder to review)")
    nesting_depth: int
    cells_scanned_per_eval: int = Field(description="Total size of the ranges one member reads")
    target_sheets: list[str]


class DependencyEdge(ApiModel):
    """Values flow from ``precedent_sheet`` into formulas on ``dependent_sheet``."""
    precedent_sheet: str
    dependent_sheet: str
    reference_count: int
    formula_cells: int
    precedent_ranges: list[str] = Field(description="Bounding ranges read on the precedent sheet (at most 5)")
    dependent_ranges: list[str] = Field(description="Bounding ranges of the reading formulas (at most 5)")
    example_cell: str
    example_formula: str
    precedent_regions: list[str] = Field(default_factory=list)
    dependent_regions: list[str] = Field(default_factory=list)


class PropagationPath(ApiModel):
    sheets: list[str]
    explanation: str
    weakest_edge_references: int


class SheetCycle(ApiModel):
    sheets: list[str]
    note: str


class CellRoleCounts(ApiModel):
    input: int = Field(0, description="Literal cells read by at least one formula")
    intermediate: int = Field(0, description="Formula cells read by other formulas")
    output: int = Field(0, description="Formula cells no formula reads")
    unreferenced_literal: int = 0


class SheetStructure(ApiModel):
    name: str
    state: Literal["visible", "hidden", "veryHidden"]
    used_range: str | None
    classifications: list[Classification]
    primary_category: SheetCategory
    regions: list[str] = Field(description="region_ids on this sheet, top-left first")
    cell_states: CellStateCounts
    cell_roles: CellRoleCounts
    formula_count: int
    formula_family_count: int
    merged_range_count: int
    largest_merged_cells: int
    data_validation_count: int
    conditional_format_count: int
    chart_count: int
    excel_table_count: int
    freeze_panes: str | None
    autofilter: str | None
    print_area: str | None
    inbound_references: int = Field(description="References from other sheets into this sheet")
    outbound_references: int = Field(description="References from this sheet to other sheets")
    unknown_downstream_formulas: int = Field(
        0, description="Formulas here whose result depends (transitively) on a formula without a cached value")


class MissingCacheImpact(ApiModel):
    missing_cache_cells: int = Field(description="Formula cells with no stored result (unknown value). Cached empty "
                                                 "text is not counted here")
    empty_text_cells: int | None = Field(
        default=None, description="Formula cells whose cached result is empty text (a known value). None: not "
                                  "determined (older records counted these as missing)")
    affected_downstream_formulas: int = Field(description="Formulas with a cached value that depend on an unknown value")
    affected_by_sheet: dict[str, int]
    rounds: int
    complete: bool = Field(description="False if references could not be resolved (dynamic references, names)")
    explanation: str
    recalculation: str = Field(description="Why WorkForge does not recalculate, and what a user can do")



class AffectedRange(TypedDict):
    """A highlighted location: sheet name and A1 range (may be empty when unknown)."""

    sheet: str
    range: str

class StructureRisk(ApiModel):
    risk_id: str
    kind: Literal["confirmed_issue", "potential_risk", "information"]
    severity: Literal["critical", "high", "medium", "low", "informational"]
    title: str
    evidence: list[str]
    affected: list[AffectedRange] = Field(description="Cells or ranges to highlight")
    consequence: str
    count: int = 1


class BuiltInName(ApiModel):
    name: str = Field(description="e.g. 'Print_Area', 'Print_Titles', '_FilterDatabase'")
    sheet: str | None
    value: str


class FeatureInventory(ApiModel):
    """Counts read from the package itself (zip parts), independent of any library's object model."""
    sheets: int
    hidden_sheets: int
    very_hidden_sheets: int
    defined_names_user: int
    defined_names_builtin: int
    excel_tables: int
    charts: int
    drawings: int = Field(description="Drawing parts that anchor at least one object")
    drawing_frames: int = Field(0, description="Anchored chart / SmartArt frames")
    drawing_pictures: int = 0
    drawing_shapes: int = Field(0, description="Shapes, text boxes and buttons (may carry assigned macros)")
    drawing_groups: int = 0
    drawing_connectors: int = 0
    vml_shapes: int = Field(0, description="Legacy VML shapes (comment boxes, form controls)")
    images: int
    pivot_tables: int
    pivot_caches: int
    slicers: int
    timelines: int
    external_links: int
    comments: int
    threaded_comments: int
    vba_project: bool
    vba_project_bytes: int
    ole_objects: int
    activex_controls: int
    form_controls: int
    custom_xml_parts: int
    printer_settings: int
    calc_chain: bool
    full_calc_on_load: bool
    merged_ranges: int
    data_validations: int
    conditional_formats: int
    sheet_protection: int
    workbook_protection: bool


class ResolvedDynamicRef(ApiModel):
    cell: str = Field(description="Sheet!A1 of the formula")
    function: Literal["INDIRECT", "OFFSET", "NAME"]
    expression: str
    target: str = Field(description="Resolved Sheet!range")
    basis: Literal["dynamic_literal", "defined_name"]


class UnresolvedDynamicRef(ApiModel):
    cell: str
    function: Literal["INDIRECT", "OFFSET"]
    reason: str = Field(description="e.g. input_is_formula, r1c1_style, computed_argument, unknown_sheet")
    expression: str


class DynamicEdge(ApiModel):
    """A sheet relationship found only by resolving INDIRECT/OFFSET or a defined name (not by plain references)."""
    precedent_sheet: str
    dependent_sheet: str
    reference_count: int
    basis: Literal["dynamic_literal", "defined_name"]


class DynamicReferenceReport(ApiModel):
    """INDIRECT/OFFSET and defined names resolved statically where every input is a literal; the rest is
    unresolved with a reason. These edges are kept apart from ``dependency_edges``."""
    formulas_examined: int
    resolved: int
    unresolved: int
    unresolved_reasons: dict[str, int]
    defined_name_references: int
    resolved_examples: list[ResolvedDynamicRef] = Field(description="At most 500")
    unresolved_examples: list[UnresolvedDynamicRef] = Field(description="At most 500")
    additional_sheet_edges: list[DynamicEdge]


class WorkbookStructure(ApiModel):
    file_name: str
    sha256: str
    sheets: list[SheetStructure]
    regions: list[Region]
    formula_families: list[FormulaFamily] = Field(description="Largest families first (at most 500 listed)")
    formula_family_total: int
    dependency_edges: list[DependencyEdge]
    propagation_paths: list[PropagationPath]
    sheet_cycles: list[SheetCycle]
    cell_level_cycles_verified: Literal["none_found", "found", "not_analysed"] = Field(
        description="Cell-level circular references are only claimed when verified on the cell graph")
    missing_cache: MissingCacheImpact
    risks: list[StructureRisk]
    builtin_names: list[BuiltInName]
    features: FeatureInventory
    cell_states: CellStateCounts
    timings_ms: dict[str, float]
    limitations: list[str]
    dynamic_references: DynamicReferenceReport | None = Field(
        default=None, description="Absent in analyses made before dynamic reference resolution existed")
    engine_version: str = "1.0"


class FeatureCheck(ApiModel):
    feature: str
    before: str
    after: str
    status: Literal["preserved", "lost", "changed", "not_present"]


class FeaturePreservation(ApiModel):
    """What a standard library save (openpyxl) keeps, measured on a temporary copy, never on the original."""
    library: str
    keep_vba: bool
    checks: list[FeatureCheck]
    dropped_parts: list[str] = Field(description="Part kinds with fewer parts after the save (renumbering ignored)")
    dropped_part_count: int
    formulas_compared: int
    formulas_changed: int
    values_compared: int
    values_changed: int
    empty_text_cells_dropped: int = Field(0, description="Cells holding an empty string that the save did not write")
    safe_to_save_with_library: bool = Field(description="True only if no counted feature, part, formula or value changed")
    summary: str
    seconds: float


class WorkbookStructureRecord(ApiModel):
    structure_id: str = Field(description="'wst_<16 hex>'")
    file_id: str
    project_id: str
    created_at: datetime
    sha256: str
    structure: WorkbookStructure
    preservation: FeaturePreservation | None = Field(
        None, description="Measured result of a standard library save on a temporary copy (None if the check failed)")
    preservation_error: str | None = None
