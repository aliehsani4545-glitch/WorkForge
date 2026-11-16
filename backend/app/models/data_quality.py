"""Phase 4 contracts: Data Intelligence (Engine 02).

Authoritative. Change only with the lead architect's approval.

Every finding is traceable: it names the method, its parameters, and the rows
or columns it applies to. Heuristic checks (outliers, category variants) are
labelled as potential problems, not errors.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.files import Diagnostic, InferredType


class NumericSummary(ApiModel):
    count: int
    mean: float | None
    std: float | None = Field(description="Sample standard deviation (ddof=1); null when count < 2")
    min: float | None
    p25: float | None
    median: float | None
    p75: float | None
    max: float | None
    skewness: float | None = Field(description="Fisher-Pearson, bias-corrected; null when count < 3 or zero variance")
    kurtosis: float | None = Field(description="Excess kurtosis, bias-corrected; null when count < 4 or zero variance")
    zero_count: int
    negative_count: int
    non_finite_count: int


class HistogramBin(ApiModel):
    lower: float
    upper: float
    count: int


class CategoryCount(ApiModel):
    value: str
    count: int


class ColumnQuality(ApiModel):
    name: str
    inferred_type: InferredType
    row_count: int
    null_count: int
    null_fraction: float
    distinct_count: int
    unique_fraction: float = Field(description="distinct_count / non-null count (0 when no values)")
    numeric: NumericSummary | None = None
    histogram: list[HistogramBin] | None = Field(default=None, description="Numeric only; Freedman-Diaconis bins, capped at 50")
    top_values: list[CategoryCount] | None = Field(default=None, description="Top 20 values for low-cardinality/text columns")
    min_length: int | None = None
    max_length: int | None = None
    date_min: str | None = None
    date_max: str | None = None


class OutlierMethod(ApiModel):
    method: Literal["iqr", "mad"]
    threshold: float = Field(description="IQR multiplier k (default 1.5) or modified z-score cutoff (default 3.5)")


class ColumnOutliers(ApiModel):
    column: str
    method: OutlierMethod
    lower_bound: float | None
    upper_bound: float | None
    outlier_count: int
    outlier_row_indices: list[int] = Field(description="0-based data row indices, max 1000")
    indices_truncated: bool
    example_values: list[float]


class DuplicateGroup(ApiModel):
    key: dict[str, Any] = Field(description="Values of the key columns (all columns for exact duplicates)")
    row_indices: list[int] = Field(description="0-based data rows in this group, max 100")
    count: int


class DuplicateReport(ApiModel):
    key_columns: list[str] = Field(description="Empty = whole-row exact duplicates")
    duplicate_row_count: int = Field(description="Rows beyond the first occurrence of each key")
    group_count: int
    groups: list[DuplicateGroup] = Field(description="Largest groups first, max 100")
    groups_truncated: bool


class MissingPattern(ApiModel):
    columns_missing: list[str]
    row_count: int


class CorrelationMatrix(ApiModel):
    method: Literal["pearson", "spearman"]
    columns: list[str]
    matrix: list[list[float | None]] = Field(description="Symmetric; null when undefined (constant column or < 3 pairs)")
    pair_counts: list[list[int]] = Field(description="Pairwise complete observations used per cell")


class CategoryVariantGroup(ApiModel):
    """Values that become identical after case-folding and whitespace normalisation."""

    column: str
    normalized: str
    variants: list[CategoryCount]


class QualityFinding(ApiModel):
    finding_id: str = Field(description="Deterministic, e.g. 'DQ-missing-Salary'")
    category: Literal["missing_values", "duplicates", "outliers", "category_inconsistency",
                      "constant_column", "high_cardinality", "type_mixture", "drift", "other"]
    severity: Literal["critical", "high", "medium", "low", "info"]
    finding_class: Literal["confirmed", "potential_problem", "heuristic"]
    columns: list[str]
    claim: str = Field(description="Plain factual statement with the numbers")
    method: str = Field(description="How it was computed, including parameters")
    evidence: dict[str, Any] = Field(default_factory=dict)


class DataQualityReport(ApiModel):
    table_id: str
    row_count: int
    column_count: int
    columns: list[ColumnQuality]
    missing_patterns: list[MissingPattern] = Field(description="Most frequent missingness patterns, max 20")
    complete_row_count: int
    duplicates: DuplicateReport
    outliers: list[ColumnOutliers]
    correlations: list[CorrelationMatrix]
    category_variants: list[CategoryVariantGroup]
    findings: list[QualityFinding]
    thresholds: dict[str, Any] = Field(description="All thresholds used, for reproducibility")
    diagnostics: list[Diagnostic]
    elapsed_ms: float
    engine_version: str = "1.0"


class DataQualityRequest(ApiModel):
    table_id: str
    duplicate_key_columns: list[str] = Field(default_factory=list)
    outlier_method: Literal["iqr", "mad"] = "iqr"
    outlier_threshold: float | None = Field(default=None, gt=0)
    correlation_methods: list[Literal["pearson", "spearman"]] = Field(default_factory=lambda: ["pearson", "spearman"])
    missing_warn_fraction: float = Field(default=0.05, ge=0, le=1)
    missing_high_fraction: float = Field(default=0.30, ge=0, le=1)


class ColumnDrift(ApiModel):
    column: str
    kind: Literal["numeric", "categorical"]
    test: Literal["ks_2samp", "chi2_contingency", "none"]
    statistic: float | None
    p_value: float | None
    psi: float | None = Field(default=None, description="Population Stability Index on baseline-quantile bins (numeric)")
    baseline_summary: dict[str, Any]
    current_summary: dict[str, Any]
    note: str | None = None


class DatasetComparison(ApiModel):
    baseline_table: str
    current_table: str
    baseline_rows: int
    current_rows: int
    columns_added: list[str]
    columns_removed: list[str]
    type_changes: list[dict[str, str]]
    drift: list[ColumnDrift]
    alpha: float
    findings: list[QualityFinding]
    diagnostics: list[Diagnostic]


# ---------------------------------------------------------------- API records (Phase 4)
from datetime import datetime  # noqa: E402


class TableRef(ApiModel):
    file_id: str
    table_id: str


class DataQualityRecord(ApiModel):
    quality_id: str = Field(description="'dqr_<16 hex>'")
    project_id: str
    file_id: str
    table_id: str
    created_at: datetime
    sha256: str
    request: DataQualityRequest
    report: DataQualityReport


class DatasetCompareRequest(ApiModel):
    baseline: TableRef
    current: TableRef
    alpha: float = Field(default=0.05, gt=0, lt=1)
