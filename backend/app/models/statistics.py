"""Phase 7 contracts: Statistics Lab (Engine 05, ``statistics``).

A statistics run analyses one table of one attached project file. The request names the table, the
analysis type, the variables in their roles and the options. The result is stored in the shared
results index (``app.models.results``): the envelope carries metrics and classed findings, and the
payload is a ``StatisticsReport`` (generic tables, charts and tests, so one renderer shows every
analysis type).

Honesty rules encoded here:

* A missing, non-finite or non-numeric value is excluded and counted, never treated as 0.
* Every hypothesis test lists its assumptions with an explicit status (met, violated, questionable,
  not_checked). A p-value is never presented without the assumptions it rests on.
* Unknown values are ``None``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, model_validator

from app.models.common import ApiModel
from app.models.files import Diagnostic, InferredType

FILE_ID_PATTERN = r"^pfl_[0-9a-f]{16}$"


class AnalysisType(StrEnum):
    descriptive = "descriptive"
    distribution = "distribution"
    frequency = "frequency"
    aggregate = "aggregate"
    outliers = "outliers"
    correlation = "correlation"
    trend = "trend"
    timeseries = "timeseries"
    group_comparison = "group_comparison"
    missing = "missing"
    quality_indicators = "quality_indicators"
    hypothesis_test = "hypothesis_test"
    regression = "regression"


Aggregation = Literal["count", "mean", "median", "sum", "min", "max", "std"]
Period = Literal["day", "week", "month", "quarter", "year"]
HypothesisTestKind = Literal["one_sample", "paired", "chi_square", "normality"]
DistributionName = Literal["norm", "lognorm", "expon", "gamma", "weibull_min", "uniform"]


class StatisticsOptions(ApiModel):
    alpha: float = Field(0.05, gt=0, lt=0.5, description="Significance level for tests")
    confidence: float = Field(0.95, gt=0.5, lt=1, description="Confidence level for intervals")
    outlier_method: Literal["iqr", "mad", "zscore"] = "iqr"
    outlier_threshold: float | None = Field(None, gt=0, description="IQR k (1.5), modified z cutoff (3.5) or |z| cutoff (3)")
    correlation_method: Literal["pearson", "spearman", "kendall"] = "pearson"
    multiple_comparison: Literal["holm", "fdr_bh", "bonferroni", "none"] = "holm"
    aggregations: list[Aggregation] = Field(default_factory=lambda: ["count", "mean", "median", "min", "max"],
                                            min_length=1, max_length=7)
    period: Period = "month"
    period_aggregation: Literal["mean", "sum", "count", "median", "min", "max"] = "mean"
    distributions: list[DistributionName] = Field(
        default_factory=lambda: ["norm", "lognorm", "expon", "gamma", "weibull_min", "uniform"],
        min_length=1, max_length=6)
    test: HypothesisTestKind = "one_sample"
    mu0: float = Field(0.0, description="Hypothesised mean / median for the one-sample test")
    robust_se: bool = Field(False, description="OLS: heteroscedasticity-robust (HC3) standard errors")
    bins: int | None = Field(None, ge=2, le=100, description="Histogram / numeric frequency bins (None = Freedman-Diaconis)")
    max_categories: int = Field(50, ge=2, le=500, description="Frequency tables: categories shown before 'other'")


# Role requirements per analysis type: (min variables, max variables, group_by min, group_by max,
# x_column required, predictors min). Checked by the request validator (422 on violation).
ROLE_RULES: dict[AnalysisType, dict[str, Any]] = {
    AnalysisType.descriptive: {"variables": (1, 50)},
    AnalysisType.distribution: {"variables": (1, 1)},
    AnalysisType.frequency: {"variables": (1, 10)},
    AnalysisType.aggregate: {"variables": (0, 20), "group_by": (1, 3)},
    AnalysisType.outliers: {"variables": (1, 50)},
    AnalysisType.correlation: {"variables": (2, 30)},
    AnalysisType.trend: {"variables": (1, 1)},
    AnalysisType.timeseries: {"variables": (0, 1), "x_column": True},
    AnalysisType.group_comparison: {"variables": (1, 1), "group_by": (1, 1)},
    AnalysisType.missing: {"variables": (0, 200)},
    AnalysisType.quality_indicators: {"variables": (1, 100)},
    AnalysisType.hypothesis_test: {"variables": (1, 20)},
    AnalysisType.regression: {"variables": (1, 1), "predictors": (1, 20)},
}

_TEST_VARIABLES = {"one_sample": (1, 1), "paired": (2, 2), "chi_square": (2, 2), "normality": (1, 20)}


class StatisticsRequest(ApiModel):
    file_id: str = Field(pattern=FILE_ID_PATTERN)
    table_id: str = Field(min_length=1, max_length=1024)
    analysis: AnalysisType
    variables: list[str] = Field(default_factory=list, max_length=200,
                                 description="Analysed columns (the outcome for trend, group comparison and regression)")
    group_by: list[str] = Field(default_factory=list, max_length=3,
                                description="Grouping columns (aggregate) or the group column (group comparison)")
    x_column: str | None = Field(None, max_length=1024,
                                 description="Time column (timeseries, required) or x axis (trend, optional: row order when absent)")
    predictors: list[str] = Field(default_factory=list, max_length=20, description="Regression predictors")
    options: StatisticsOptions = Field(default_factory=StatisticsOptions)

    @model_validator(mode="after")
    def _check_roles(self) -> StatisticsRequest:
        rules = ROLE_RULES[self.analysis]
        lo, hi = rules.get("variables", (0, 0))
        if self.analysis == AnalysisType.hypothesis_test:
            lo, hi = _TEST_VARIABLES[self.options.test]
        if not lo <= len(self.variables) <= hi:
            raise ValueError(f"{self.analysis.value} needs between {lo} and {hi} variables, got {len(self.variables)}")
        glo, ghi = rules.get("group_by", (0, 0))
        if not glo <= len(self.group_by) <= ghi:
            raise ValueError(f"{self.analysis.value} needs between {glo} and {ghi} group columns, got {len(self.group_by)}")
        if rules.get("x_column") and not self.x_column:
            raise ValueError(f"{self.analysis.value} needs a time column (x_column)")
        if self.x_column and self.analysis not in (AnalysisType.trend, AnalysisType.timeseries):
            raise ValueError(f"{self.analysis.value} does not use x_column")
        plo, phi = rules.get("predictors", (0, 0))
        if not plo <= len(self.predictors) <= phi:
            raise ValueError(f"{self.analysis.value} needs between {plo} and {phi} predictors, got {len(self.predictors)}")
        for name, cols in (("variables", self.variables), ("group_by", self.group_by), ("predictors", self.predictors)):
            if len(set(cols)) != len(cols):
                raise ValueError(f"{name} contains duplicate column names")
            if any(not c for c in cols):
                raise ValueError(f"{name} contains an empty column name")
        roles = set(self.variables) & (set(self.group_by) | set(self.predictors) | {self.x_column or ""})
        if roles and self.analysis != AnalysisType.aggregate:
            raise ValueError(f"A column cannot have two roles: {sorted(roles)}")
        return self


# ---------------------------------------------------------------- report (payload)
class TableColumn(ApiModel):
    key: str
    label: str
    kind: Literal["text", "number", "integer", "p_value", "percent"] = "number"


class ResultTable(ApiModel):
    id: str
    title: str
    columns: list[TableColumn]
    rows: list[dict[str, Any]] = Field(description="Cells keyed by column key; None = not computable")
    note: str | None = None


class HistogramChartBin(ApiModel):
    lower: float
    upper: float
    count: int


class BoxStats(ApiModel):
    label: str
    n: int
    q1: float | None
    median: float | None
    q3: float | None
    whisker_low: float | None
    whisker_high: float | None
    mean: float | None
    outliers: list[float] = Field(default_factory=list, description="Points beyond 1.5 IQR whiskers, max 200")


class Point(ApiModel):
    x: float
    y: float


class Series(ApiModel):
    name: str
    points: list[Point]
    style: Literal["line", "points", "dashed"] = "line"


class Chart(ApiModel):
    id: str
    kind: Literal["histogram", "box", "scatter", "line", "bar", "qq"]
    title: str
    x_label: str | None = None
    y_label: str | None = None
    bins: list[HistogramChartBin] | None = None
    boxes: list[BoxStats] | None = None
    series: list[Series] | None = None
    bars: list[dict[str, Any]] | None = Field(None, description="[{label, value}] (value None = not computable)")
    x_is_time: bool = Field(False, description="x values are epoch days (UTC)")
    note: str | None = None


class AssumptionStatus(StrEnum):
    met = "met"
    violated = "violated"
    questionable = "questionable"
    not_checked = "not_checked"


class AssumptionCheck(ApiModel):
    assumption: str
    status: AssumptionStatus
    method: str | None = None
    statistic: float | None = None
    p_value: float | None = None
    detail: str


class TestResult(ApiModel):
    id: str
    name: str
    method: str = Field(description="Exact procedure, e.g. 'scipy.stats.ttest_ind(equal_var=False)'")
    null_hypothesis: str
    statistic_name: str
    statistic: float | None
    df: float | None = None
    df2: float | None = None
    p_value: float | None
    p_adjusted: float | None = Field(None, description="Adjusted for multiple comparisons (method in adjustment)")
    adjustment: str | None = None
    alpha: float
    significant: bool | None = Field(description="p (adjusted when given) < alpha; None when p is unknown")
    estimate_name: str | None = None
    estimate: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    effect_size_name: str | None = None
    effect_size: float | None = None
    effect_size_magnitude: str | None = Field(None, description="Conventional label (e.g. Cohen 1988); a convention, not a judgement")
    n: int
    recommended: bool = Field(True, description="The test whose assumptions fit best among the alternatives shown")
    assumptions: list[AssumptionCheck] = Field(default_factory=list)
    interpretation: str


class QualityContextFinding(ApiModel):
    category: str
    severity: str
    columns: list[str]
    claim: str


class QualityContext(ApiModel):
    available: bool
    quality_id: str | None = None
    created_at: str | None = None
    stale: bool | None = Field(None, description="True when the file changed since the quality analysis")
    row_count: int | None = None
    relevant_findings: list[QualityContextFinding] = Field(default_factory=list)
    note: str


class VariableSummary(ApiModel):
    name: str
    role: str
    inferred_type: InferredType
    total: int
    used: int
    missing: int = Field(description="Null cells")
    non_numeric: int = Field(0, description="Non-null text that is not a number (excluded)")
    non_finite: int = Field(0, description="NaN / infinite values (excluded)")


class ReportFinding(ApiModel):
    id: str
    finding_class: Literal["fact", "calculation", "assumption", "inference", "limitation"]
    severity: Literal["info", "low", "medium", "high", "critical"] = "info"
    statement: str
    columns: list[str] = Field(default_factory=list)


class ReportMetric(ApiModel):
    key: str
    label: str
    value: float | int | str | bool | None
    unit: str | None = None
    basis: Literal["measured", "calculated", "estimated"]
    group: str | None = None
    note: str | None = None


class StatisticsReport(ApiModel):
    analysis: AnalysisType
    title: str
    status: Literal["completed", "partial", "not_computable"]
    status_explanation: str | None = None
    summary: str
    file_id: str
    file_name: str
    table_id: str
    sha256: str
    row_count: int
    variables: list[VariableSummary]
    request: StatisticsRequest
    tables: list[ResultTable] = Field(default_factory=list)
    charts: list[Chart] = Field(default_factory=list)
    tests: list[TestResult] = Field(default_factory=list)
    metrics: list[ReportMetric] = Field(default_factory=list)
    findings: list[ReportFinding] = Field(default_factory=list)
    methodology: list[str] = Field(default_factory=list)
    quality_context: QualityContext
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    engine_version: str


# ---------------------------------------------------------------- API helpers
class StatColumn(ApiModel):
    name: str
    inferred_type: InferredType
    null_count: int
    numeric_count: int = Field(description="Non-null values usable as numbers (numeric dtype, or text that parses as a number)")
    distinct_count: int


class TableSchema(ApiModel):
    file_id: str
    table_id: str
    row_count: int
    columns: list[StatColumn]
    diagnostics: list[Diagnostic]


class StatisticsRunStarted(ApiModel):
    result_id: str
    status: str
