"""Comparison Studio contracts (Engine 10).

One API surface runs every kind of comparison as a job and stores it in the shared results index
(module ``comparison``):

* ``results``: two or more stored analysis results, compared metric by metric (same key, unit and a
  compatible basis only; every mismatch is reported with its reason, never coerced);
* ``datasets``: two tables of attached files (schema diff and drift, Data Intelligence engine);
* ``workbooks``: two attached .xlsx/.xlsm workbooks (formula diff from the Workbook X-Ray engine plus a
  cell-level comparison of cached values and formulas; nothing is executed or recalculated);
* ``schedules``: two or more scheduling runs or scenarios (coverage, fairness, violations, objective);
* ``reviews``: two imported external reviews (finding pairing from the Review Protocol engine).

The stored payload is a ``ComparisonReport``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from app.engines.review_protocol.compare import ReviewComparison
from app.models.common import ApiModel
from app.models.data_quality import DatasetComparison, TableRef
from app.models.files import Diagnostic
from app.models.results import Direction, Finding, MetricBasis, RESULT_ID_PATTERN
from app.models.xray import WorkbookFormulaDiff

MetricValue = float | int | str | bool | None
Verdict = Literal["better", "worse", "same", "changed", "not_comparable", "not_computable"]
ComparisonKind = Literal["results", "datasets", "workbooks", "schedules", "reviews", "graphs", "models"]

ResultId = Annotated[str, Field(pattern=RESULT_ID_PATTERN)]
ShortId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]{1,64}$")]


# ---------------------------------------------------------------- requests
class ResultsComparisonRequest(ApiModel):
    kind: Literal["results"]
    result_ids: list[ResultId] = Field(min_length=2, max_length=10,
                                       description="The first result is the baseline; the others are compared with it")


class DatasetsComparisonRequest(ApiModel):
    kind: Literal["datasets"]
    baseline: TableRef
    current: TableRef
    alpha: float = Field(default=0.05, gt=0, lt=1)


class WorkbooksComparisonRequest(ApiModel):
    kind: Literal["workbooks"]
    left_file_id: str = Field(min_length=1, max_length=64, description="Baseline (older) workbook")
    right_file_id: str = Field(min_length=1, max_length=64, description="Current (newer) workbook")
    max_cells_per_sheet: int = Field(default=200_000, ge=100, le=2_000_000,
                                     description="Cells read per sheet and workbook; beyond this the sheet is truncated "
                                                 "(stated in the result)")
    max_listed_changes: int = Field(default=5_000, ge=10, le=20_000, description="Changed cells listed in the payload")


class ScheduleSideRef(ApiModel):
    run_id: ShortId
    scenario_id: ShortId | None = Field(None, description="None = the run's baseline schedule")


class SchedulesComparisonRequest(ApiModel):
    kind: Literal["schedules"]
    sides: list[ScheduleSideRef] = Field(min_length=2, max_length=10, description="The first side is the baseline")


class ReviewsComparisonRequest(ApiModel):
    kind: Literal["reviews"]
    import_a: str = Field(min_length=1, max_length=64)
    import_b: str = Field(min_length=1, max_length=64)


class GraphsComparisonRequest(ApiModel):
    kind: Literal["graphs"]
    baseline_result_id: ResultId = Field(description="A Graph Studio graph build")
    current_result_id: ResultId


ModelFamily = Literal["optimization", "scheduling", "simulation"]


class ModelRef(ApiModel):
    family: ModelFamily
    model_id: str = Field(min_length=1, max_length=64)


class ModelsComparisonRequest(ApiModel):
    kind: Literal["models"]
    baseline: ModelRef
    current: ModelRef


ComparisonRequest = Annotated[
    ResultsComparisonRequest | DatasetsComparisonRequest | WorkbooksComparisonRequest | SchedulesComparisonRequest
    | ReviewsComparisonRequest | GraphsComparisonRequest | ModelsComparisonRequest,
    Field(discriminator="kind"),
]


class ComparisonRunResult(ApiModel):
    """The job result of a comparison run."""
    result_id: str
    kind: ComparisonKind
    status: str


# ---------------------------------------------------------------- metric-by-metric comparison
class ComparedSide(ApiModel):
    index: int = Field(ge=0, description="0 = baseline")
    ref: str = Field(description="Result id, file id or run/scenario reference")
    label: str
    module: str
    kind: str
    status: str
    quality: str | None
    engine: str
    engine_version: str
    seed: int | None
    deterministic: bool
    input_fingerprint: str = Field(description="Run identity: SHA-256 over inputs + parameters + seed")
    data_fingerprints: list[str] = Field(description="Identity of the input data, sorted and de-duplicated: file "
                                                     "hashes, and '<hash>#table=<table id>' for table inputs")
    inputs_without_fingerprint: int = Field(description="Inputs that carry no fingerprint (data identity unknown)")


class MetricDelta(ApiModel):
    """One side compared with the baseline for one metric."""
    side: int = Field(ge=1)
    verdict: Verdict
    abs_diff: float | None = Field(description="value - baseline; None when not numeric or not comparable")
    rel_diff: float | None = Field(description="(value - baseline) / |baseline|; None when the baseline is 0 or not "
                                               "finite, or not comparable")
    reason: str | None = Field(None, description="Why not comparable / not computable, or a note on the difference")


class MetricRow(ApiModel):
    key: str
    label: str
    unit: str | None = Field(description="Baseline unit (each side's unit is in `units`)")
    basis: MetricBasis | None = Field(description="Baseline basis")
    direction: Direction = Field(description="Direction used for better/worse (neutral when the sides disagree)")
    group: str | None
    values: list[MetricValue] = Field(description="One value per side; None = missing or not computable")
    present: list[bool] = Field(description="Whether each side has the metric at all")
    units: list[str | None]
    bases: list[MetricBasis | None]
    deltas: list[MetricDelta] = Field(description="Sides 1..n against the baseline")


class ParameterDifference(ApiModel):
    path: str = Field(description="Dotted path of the parameter")
    values: list[str | None] = Field(description="JSON text per side; None = not set on that side")


class ProvenanceCheck(ApiModel):
    data_identical: bool | None = Field(description="Same input data fingerprints on every side; None = unknown "
                                                    "(an input carries no fingerprint)")
    runs_identical: bool = Field(description="Same input_fingerprint (inputs + parameters + seed) on every side")
    modules_differ: bool
    kinds_differ: bool
    engines_differ: bool
    engine_versions_differ: bool
    parameter_differences: list[ParameterDifference]
    parameter_differences_truncated: bool
    seeds: list[int | None]
    seeds_differ: bool
    simulated_metrics: bool = Field(description="At least one compared metric has basis 'simulated'")
    non_deterministic_sides: list[int]
    statuses_differ: bool
    qualities_differ: bool


class MetricComparison(ApiModel):
    sides: list[ComparedSide]
    rows: list[MetricRow]
    rows_truncated: bool
    counts: dict[str, int] = Field(description="Deltas per verdict across all rows and sides, plus 'metrics'")
    provenance: ProvenanceCheck
    tolerance: str = Field(description="How equality of numbers was decided")


# ---------------------------------------------------------------- workbook cell comparison
CellChangeKind = Literal["value_changed", "formula_changed", "formula_and_value_changed", "added", "removed",
                         "type_changed"]


class CellSnapshot(ApiModel):
    value: str | None = Field(description="Cached value as text; None = empty cell or unknown (see `value_known`)")
    value_type: Literal["empty", "number", "text", "bool", "date", "error", "unknown"]
    value_known: bool = Field(description="False for a formula cell without a cached value (never read as 0)")
    formula: str | None


class CellChange(ApiModel):
    sheet: str
    cell: str
    change: CellChangeKind
    left: CellSnapshot
    right: CellSnapshot
    numeric_diff: float | None = Field(None, description="right - left when both cached values are numbers")


class MovedRow(ApiModel):
    left_row: int
    right_row: int


class RowAlignment(ApiModel):
    """Rows of one sheet aligned by content (cached values per column), so that inserted or deleted rows are
    seen as such instead of as changes to every row below them. Cell changes above are still by address."""
    computed: bool
    reason: str | None = Field(None, description="Why the alignment was not computed")
    inserted_rows: list[int] = Field(default_factory=list, description="Right-side row numbers (at most 500)")
    deleted_rows: list[int] = Field(default_factory=list, description="Left-side row numbers (at most 500)")
    moved_rows: list[MovedRow] = Field(default_factory=list, description=(
        "Only rows whose content occurs exactly once on each side and has at least two filled cells"))
    shifted_rows: int = Field(0, description="Rows with identical content found at another row number")
    cells_explained_by_shift: int = Field(0, description="Non-empty cells of shifted rows (their address changed, "
                                                         "their content did not)")
    ambiguous_rows: int = Field(0, description="Rows whose content repeats, so a move cannot be claimed")


class SheetCellSummary(ApiModel):
    sheet: str
    in_left: bool
    in_right: bool
    cells_compared: int
    values_changed: int
    formulas_changed: int
    added: int
    removed: int
    type_changed: int
    unknown: int
    left_truncated: bool
    right_truncated: bool
    row_alignment: RowAlignment | None = None


class WorkbookSideStats(ApiModel):
    sheets: int
    non_empty_cells: int = Field(description="Cells read (up to the per-sheet cap)")
    formula_cells: int
    formulas_without_cached_value: int
    error_values: int
    truncated_sheets: int


class WorkbookCellComparison(ApiModel):
    left_file: str
    right_file: str
    left_sha256: str
    right_sha256: str
    left_stats: WorkbookSideStats
    right_stats: WorkbookSideStats
    sheets: list[SheetCellSummary]
    changes: list[CellChange]
    changes_total: int
    changes_truncated: bool
    max_cells_per_sheet: int
    diagnostics: list[Diagnostic]


class WorkbookComparisonDetail(ApiModel):
    formula_diff: WorkbookFormulaDiff = Field(description="Workbook X-Ray formula diff (formula text per cell)")
    cells: WorkbookCellComparison


# ---------------------------------------------------------------- schedules
class ScheduleSideInfo(ApiModel):
    run_id: str
    scenario_id: str | None
    label: str
    problem_name: str
    problem_fingerprint: str
    status: str
    optimisation_quality: str | None
    seed: int
    workers: int
    time_limit_seconds: float
    scenario_changes: list[dict[str, Any]]


# ---------------------------------------------------------------- structural differences
class FindingChange(ApiModel):
    change: Literal["new", "removed", "persisting", "severity_raised", "severity_lowered"]
    basis: Literal["same_id", "same_class_and_evidence", "unmatched"] = Field(
        description="How the two findings were paired (never by text similarity)")
    baseline: dict[str, Any] | None = None
    current: dict[str, Any] | None = None


class FindingsDiff(ApiModel):
    """Findings (risks, facts, limitations) of one side against the baseline."""
    side_index: int
    new: list[FindingChange]
    removed: list[FindingChange]
    severity_changed: list[FindingChange]
    persisting: list[FindingChange]
    counts: dict[str, int]


class GraphEdgeChange(ApiModel):
    source: str
    target: str
    change: Literal["added", "removed", "changed"]
    kind_before: str | None = None
    kind_after: str | None = None
    weight_before: float | None = None
    weight_after: float | None = None
    count_before: int | None = None
    count_after: int | None = None


class GraphDiff(ApiModel):
    comparable: bool
    reason: str | None = None
    nodes_added: list[str] = Field(default_factory=list)
    nodes_removed: list[str] = Field(default_factory=list)
    edges: list[GraphEdgeChange] = Field(default_factory=list, description="At most 2000 listed")
    counts: dict[str, int] = Field(default_factory=dict)
    complete: bool = Field(True, description="Both graphs were complete builds")


class ModelChange(ApiModel):
    path: str = Field(description="e.g. constraints[cap].rhs, variables[x].upper")
    change: Literal["added", "removed", "changed"]
    before: str | None = Field(None, description="JSON, truncated")
    after: str | None = None


class ModelDiff(ApiModel):
    comparable: bool
    reason: str | None = None
    changes: list[ModelChange] = Field(default_factory=list, description="At most 2000 listed")
    change_count: int = 0
    sections: dict[str, int] = Field(default_factory=dict, description="Changes per top-level part of the model")


# ---------------------------------------------------------------- the stored payload
class ComparisonReport(ApiModel):
    kind: ComparisonKind
    title: str
    summary: str
    request: dict[str, Any]
    metrics: MetricComparison | None = Field(description="Side-by-side metrics (every kind except reviews)")
    dataset: DatasetComparison | None = None
    workbook: WorkbookComparisonDetail | None = None
    schedules: list[ScheduleSideInfo] | None = None
    reviews: ReviewComparison | None = Field(None, description="Review Protocol finding pairing (reviewer text is "
                                                               "unverified plain text)")
    findings_diff: list[FindingsDiff] | None = Field(None, description="Results and graphs: findings of each side "
                                                                      "against the baseline (new / removed risks)")
    graph: GraphDiff | None = None
    model: ModelDiff | None = None
    findings: list[Finding]
    notes: list[str]
