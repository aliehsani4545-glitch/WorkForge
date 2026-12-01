"""Statistics engine entry point: one request on one loaded table -> a ``StatisticsReport``.

Pure: no storage, no HTTP. The same table, request and quality context always give the same report
(no randomness is used anywhere).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from app.engines.datasets import LoadedTable
from app.models.statistics import (AnalysisType, QualityContext, QualityContextFinding, StatisticsReport,
                                   StatisticsRequest)

from . import basic, inference, regression, temporal
from .common import AnalysisError, Builder, CancelCheck, Progress, clean

ENGINE_VERSION = "1.0"

ANALYSIS_LABELS: dict[AnalysisType, str] = {
    AnalysisType.descriptive: "Descriptive statistics",
    AnalysisType.distribution: "Distribution fitting",
    AnalysisType.frequency: "Frequency analysis",
    AnalysisType.aggregate: "Aggregation",
    AnalysisType.outliers: "Outlier detection",
    AnalysisType.correlation: "Correlation analysis",
    AnalysisType.trend: "Trend analysis",
    AnalysisType.timeseries: "Time-series analysis",
    AnalysisType.group_comparison: "Group comparison",
    AnalysisType.missing: "Missing-data analysis",
    AnalysisType.quality_indicators: "Statistical quality indicators",
    AnalysisType.hypothesis_test: "Hypothesis test",
    AnalysisType.regression: "OLS regression",
}

_RUNNERS = {
    AnalysisType.descriptive: basic.descriptive,
    AnalysisType.distribution: basic.distribution,
    AnalysisType.frequency: basic.frequency,
    AnalysisType.aggregate: basic.aggregate,
    AnalysisType.outliers: basic.outliers,
    AnalysisType.missing: basic.missing,
    AnalysisType.quality_indicators: basic.quality_indicators,
    AnalysisType.correlation: inference.correlation,
    AnalysisType.group_comparison: inference.group_comparison,
    AnalysisType.hypothesis_test: inference.hypothesis_test,
    AnalysisType.trend: temporal.trend,
    AnalysisType.timeseries: temporal.timeseries,
    AnalysisType.regression: regression.regression,
}

_TEST_LABELS = {"one_sample": "one-sample", "paired": "paired", "chi_square": "chi-square", "normality": "normality"}


def request_columns(req: StatisticsRequest) -> list[str]:
    cols = [*req.variables, *req.group_by, *req.predictors]
    if req.x_column:
        cols.append(req.x_column)
    return list(dict.fromkeys(cols))


def analysis_title(req: StatisticsRequest) -> str:
    label = ANALYSIS_LABELS[req.analysis]
    if req.analysis == AnalysisType.hypothesis_test:
        label = f"Hypothesis test ({_TEST_LABELS[req.options.test]})"
    cols = request_columns(req)
    shown = ", ".join(cols[:4]) + (f" +{len(cols) - 4}" if len(cols) > 4 else "")
    return f"{label}: {shown}" if shown else f"{label}: all columns"


def quality_context(record: Any | None, current_sha: str, columns: list[str]) -> QualityContext:
    """Summarise the latest Data Intelligence record (``DataQualityRecord`` or None) for the analysed columns."""
    if record is None:
        return QualityContext(available=False, note="No Data Intelligence quality report exists for this table. Run one in "
                                                    "Data Studio to see missing values, duplicates and outliers in context.")
    cols = set(columns)
    rel = []
    for f in record.report.findings:
        if f.severity == "info":
            continue
        if cols and f.columns and not (set(f.columns) & cols):
            continue
        rel.append(QualityContextFinding(category=f.category, severity=f.severity, columns=list(f.columns), claim=f.claim))
    stale = record.sha256 != current_sha
    note = ("The file has changed since this quality report; its findings may no longer apply." if stale
            else f"{len(rel)} quality finding(s) concern the analysed columns." if rel
            else "The quality report has no warnings for the analysed columns.")
    return QualityContext(available=True, quality_id=record.quality_id, created_at=record.created_at.isoformat(),
                          stale=stale, row_count=record.report.row_count, relevant_findings=rel[:50], note=note)


def _quality_findings(b: Builder, qc: QualityContext) -> None:
    if not qc.available:
        b.finding("limitation", "No Data Intelligence quality report is available for this table; data quality issues "
                                "(duplicates, inconsistent categories) were not reviewed before this analysis.", severity="low")
        return
    if qc.stale:
        b.finding("limitation", "The latest Data Intelligence quality report was made on a different version of the file; "
                                "re-run it to review the current data.", severity="medium")
    sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    for f in sorted(qc.relevant_findings, key=lambda f: (sev_rank.get(f.severity, 9), f.category))[:5]:
        sev = "medium" if f.severity in ("critical", "high") else "low"
        b.finding("limitation", f"Data quality ({f.category.replace('_', ' ')}, {f.severity}): {f.claim} This may affect "
                                "the results below.", severity=sev, columns=f.columns)


def analyze(table: LoadedTable, req: StatisticsRequest, *, file_name: str, sha256: str,
            quality: QualityContext | None = None, cancel_check: CancelCheck = None,
            progress: Progress = None) -> StatisticsReport:
    qc = quality or QualityContext(available=False, note="No quality context was supplied.")
    b = Builder(prefix=req.analysis.value.replace("_", "-"))
    _quality_findings(b, qc)
    status, explanation = "completed", None
    with np.errstate(all="ignore"):
        try:
            if table.df.height == 0:
                raise AnalysisError("The table has no data rows")
            _RUNNERS[req.analysis](table, req, b, cancel_check, progress)
        except AnalysisError as exc:
            status, explanation = "not_computable", str(exc)
            b.finding("limitation", f"Not computable: {exc}", severity="high")
    if status == "completed" and b.skipped:
        status = "partial"
        explanation = f"Skipped: {', '.join(b.skipped[:10])} (see findings)."
    for w in b.lib_warnings[:10]:
        b.finding("limitation", f"Numerical library warning: {w}", severity="low")
    if table.truncated:
        b.finding("limitation", "The table was truncated on load; only part of the data was analysed.", severity="high")
    b.method("All results are deterministic: the same table, request and engine version reproduce them exactly. "
             f"Engine statistics {ENGINE_VERSION} (scipy, statsmodels).")
    title = analysis_title(req)
    summary = (f"{ANALYSIS_LABELS[req.analysis]} of table '{table.table_id}' in {file_name} ({table.row_count} rows): "
               + ("; ".join(b.summary_parts) if b.summary_parts else explanation or "no result") + ".")
    report = StatisticsReport(
        analysis=req.analysis, title=title, status=status, status_explanation=explanation, summary=summary[:4000],
        file_id=req.file_id, file_name=file_name, table_id=table.table_id, sha256=sha256, row_count=table.row_count,
        variables=b.variables, request=req, tables=b.tables, charts=b.charts, tests=b.tests, metrics=b.metrics,
        findings=b.findings[:1900], methodology=b.methodology, quality_context=qc, diagnostics=list(table.diagnostics),
        engine_version=ENGINE_VERSION)
    # Boundary sanitiser: any NaN/inf that slipped through (for example a zero standard error in a perfect
    # fit) becomes None, so the payload is strict JSON and never shows NaN as a value.
    return StatisticsReport.model_validate(clean(report.model_dump()))
