"""Comparison of two loaded tables: :func:`compare_datasets`.

Schema
------
``columns_added`` (in current only, current order), ``columns_removed`` (in
baseline only, baseline order) and ``type_changes`` (common columns whose
inferred type differs: ``{"column", "baseline_type", "current_type"}``).

Per-column drift (common columns)
---------------------------------
* **numeric** (integer/float on both sides, finite values only; nulls and
  NaN/inf excluded): two-sample Kolmogorov-Smirnov test
  (``scipy.stats.ks_2samp``, two-sided, ``method='auto'``) plus the Population
  Stability Index. PSI bins: interior edges are the baseline deciles
  (``numpy.quantile`` linear, p = 0.1 ... 0.9), de-duplicated (ties in discrete
  data give fewer bins), outer edges -inf/+inf; bin i holds
  ``e[i-1] < x <= e[i]``. Proportions below ``1e-6`` (empty bins) are replaced by
  ``1e-6`` before ``PSI = sum((c - b) * ln(c / b))``.
  Date/datetime/time/duration columns with the same dtype on both sides are
  compared the same way on their physical integer representation (noted).
* **categorical** (string/boolean/mixed on both sides; values compared as
  text, nulls excluded): chi-square test of homogeneity on the 2 x K table of
  value counts (``scipy.stats.chi2_contingency``, ``correction=False``, i.e. no
  Yates correction). Categories whose expected count is < 5 in either row are
  pooled into ``'__other__'``; the pooled category is kept even if its own
  expected count is still < 5 (noted). Fewer than 2 categories after pooling ->
  ``test='none'`` with a note.
* Anything else (incompatible types, no values on one side) -> ``test='none'``
  with a note.

A drift finding is raised when ``p_value < alpha``. With large samples tiny,
practically irrelevant differences become significant; the PSI is reported as
an effect-size companion. Findings never claim a data error.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl
from scipy import stats as sps

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.models.data_quality import ColumnDrift, DatasetComparison, QualityFinding
from app.models.files import Diagnostic, InferredType

from . import stats
from .stats import fnum

PSI_QUANTILES = [i / 10 for i in range(1, 10)]
PSI_EPSILON = 1e-6
CHI2_MIN_EXPECTED = 5.0
OTHER = "__other__"
SUMMARY_TOP = 5

NUMERIC = {InferredType.integer, InferredType.float}
CATEGORICAL = {InferredType.string, InferredType.boolean, InferredType.mixed}
TEMPORAL = {InferredType.date, InferredType.datetime, InferredType.time, InferredType.duration}


def psi(baseline: np.ndarray, current: np.ndarray) -> float | None:
    """PSI on baseline-decile bins (see module docstring)."""
    if baseline.size == 0 or current.size == 0:
        return None
    edges = np.unique(np.quantile(baseline, PSI_QUANTILES, method="linear"))
    nb = len(edges) + 1
    b = np.bincount(np.searchsorted(edges, baseline, side="left"), minlength=nb) / baseline.size
    c = np.bincount(np.searchsorted(edges, current, side="left"), minlength=nb) / current.size
    b = np.maximum(b, PSI_EPSILON)
    c = np.maximum(c, PSI_EPSILON)
    return fnum(float(np.sum((c - b) * np.log(c / b))))


def _finite(s: pl.Series) -> tuple[np.ndarray, int, int]:
    values, finite, non_finite = stats.numeric_arrays(s)
    return values[finite], s.null_count(), non_finite


def _num_summary(x: np.ndarray, nulls: int, non_finite: int) -> dict[str, Any]:
    q = stats.quantiles(x, [0.5]) if x.size else [None]
    return {"count": int(x.size), "null_count": nulls, "non_finite_count": non_finite,
            "mean": fnum(x.mean()) if x.size else None,
            "std": fnum(x.std(ddof=1)) if x.size >= 2 else None,
            "median": fnum(q[0]), "min": fnum(x.min()) if x.size else None,
            "max": fnum(x.max()) if x.size else None}


def _numeric_drift(name: str, b: pl.Series, c: pl.Series, note: str | None) -> ColumnDrift:
    xb, nb, fb = _finite(b)
    xc, nc, fc = _finite(c)
    bs, cs = _num_summary(xb, nb, fb), _num_summary(xc, nc, fc)
    if xb.size == 0 or xc.size == 0:
        return ColumnDrift(column=name, kind="numeric", test="none", statistic=None, p_value=None,
                           baseline_summary=bs, current_summary=cs,
                           note="No finite values on at least one side; no test performed.")
    res = sps.ks_2samp(xb, xc, alternative="two-sided", method="auto")
    return ColumnDrift(column=name, kind="numeric", test="ks_2samp", statistic=fnum(res.statistic),
                       p_value=fnum(res.pvalue), psi=psi(xb, xc), baseline_summary=bs,
                       current_summary=cs, note=note)


def _text_counts(s: pl.Series) -> pl.DataFrame:
    """Value counts of the non-null values rendered as text: columns ``value``, ``n``."""
    non_null = s.drop_nulls()
    if non_null.dtype != pl.String:
        non_null = non_null.cast(pl.String)  # booleans -> 'true'/'false'
    vc = non_null.alias("value").value_counts(name="n")
    return vc.with_columns(pl.col("n").cast(pl.Int64))


def _cat_summary(counts: pl.DataFrame, nulls: int) -> dict[str, Any]:
    top = counts.sort(["n", "value"], descending=[True, False]).head(SUMMARY_TOP)
    return {"count": int(counts.get_column("n").sum()), "null_count": nulls,
            "distinct_count": counts.height,
            "top_values": [{"value": v, "count": int(n)} for v, n in top.iter_rows()]}


def _categorical_drift(name: str, b: pl.Series, c: pl.Series) -> ColumnDrift:
    cb, cc = _text_counts(b), _text_counts(c)
    bs, cs = _cat_summary(cb, b.null_count()), _cat_summary(cc, c.null_count())

    def none(note: str) -> ColumnDrift:
        return ColumnDrift(column=name, kind="categorical", test="none", statistic=None,
                           p_value=None, baseline_summary=bs, current_summary=cs, note=note)

    rb, rc = bs["count"], cs["count"]
    if rb == 0 or rc == 0:
        return none("No non-null values on at least one side; no test performed.")
    total = rb + rc
    joined = (cb.join(cc, on="value", how="full", coalesce=True, suffix="_c")
              .with_columns(pl.col("n").fill_null(0), pl.col("n_c").fill_null(0)))
    pooled_mask = ((min(rb, rc) * (pl.col("n") + pl.col("n_c")) / total < CHI2_MIN_EXPECTED)
                   | (pl.col("value") == OTHER))
    kept = joined.filter(~pooled_mask).sort("value")
    pooled = joined.filter(pooled_mask)
    pooled_n = pooled.height
    pooled_b, pooled_c = int(pooled.get_column("n").sum()), int(pooled.get_column("n_c").sum())
    table = [kept.get_column("n").to_list(), kept.get_column("n_c").to_list()]
    notes = []
    if pooled_n:
        table[0].append(pooled_b)
        table[1].append(pooled_c)
        notes.append(f"{pooled_n} categor{'y' if pooled_n == 1 else 'ies'} with expected count < "
                     f"{CHI2_MIN_EXPECTED:g} pooled into '{OTHER}'.")
        if min(rb, rc) * (pooled_b + pooled_c) / total < CHI2_MIN_EXPECTED:
            notes.append(f"'{OTHER}' itself still has an expected count < {CHI2_MIN_EXPECTED:g}.")
    if len(table[0]) < 2:
        return none("Fewer than 2 categories after pooling; chi-square test not applicable. "
                    + " ".join(notes))
    res = sps.chi2_contingency(np.array(table, dtype=np.float64), correction=False)
    return ColumnDrift(column=name, kind="categorical", test="chi2_contingency",
                       statistic=fnum(res.statistic), p_value=fnum(res.pvalue),
                       baseline_summary=bs, current_summary=cs,
                       note=" ".join(notes) or None)


def compare_datasets(baseline: LoadedTable, current: LoadedTable, *,
                     alpha: float = 0.05) -> DatasetComparison:
    """Compare schema and per-column distributions (see module docstring)."""
    if not 0 < alpha < 1:
        raise ValidationFailed("alpha must be in (0, 1)", code="invalid_argument")
    bdf, cdf = baseline.df, current.df
    bcols, ccols = list(bdf.columns), list(cdf.columns)
    added = [c for c in ccols if c not in set(bcols)]
    removed = [c for c in bcols if c not in set(ccols)]
    common = [c for c in bcols if c in set(ccols)]
    btypes = {c: baseline.column_types.get(c, InferredType.string) for c in bcols}
    ctypes = {c: current.column_types.get(c, InferredType.string) for c in ccols}
    type_changes = [{"column": c, "baseline_type": btypes[c].value, "current_type": ctypes[c].value}
                    for c in common if btypes[c] != ctypes[c]]

    drift: list[ColumnDrift] = []
    for name in common:
        bt, ct = btypes[name], ctypes[name]
        b, c = bdf.get_column(name), cdf.get_column(name)
        if bt in NUMERIC and ct in NUMERIC and b.dtype.is_numeric() and c.dtype.is_numeric():
            drift.append(_numeric_drift(name, b, c, None))
        elif bt in CATEGORICAL and ct in CATEGORICAL:
            drift.append(_categorical_drift(name, b, c))
        elif bt == ct and bt in TEMPORAL and b.dtype == c.dtype:
            drift.append(_numeric_drift(
                name, b.to_physical(), c.to_physical(),
                f"{bt.value} values compared on their physical integer representation "
                f"(Polars dtype {b.dtype})."))
        else:
            empty = {InferredType.empty}
            kind = "numeric" if bt in NUMERIC | TEMPORAL or ct in NUMERIC | TEMPORAL else "categorical"
            reason = ("one side has no values" if bt in empty or ct in empty
                      else f"types {bt.value} -> {ct.value} are not comparable")
            drift.append(ColumnDrift(column=name, kind=kind, test="none",  # type: ignore[arg-type]
                                     statistic=None, p_value=None,
                                     baseline_summary={"type": bt.value, "null_count": b.null_count(),
                                                       "row_count": b.len()},
                                     current_summary={"type": ct.value, "null_count": c.null_count(),
                                                      "row_count": c.len()},
                                     note=f"No drift test: {reason}."))

    findings: list[QualityFinding] = []
    if removed:
        findings.append(QualityFinding(
            finding_id="DQ-schema-columns-removed", category="other", severity="medium",
            finding_class="confirmed", columns=removed,
            claim=f"{len(removed)} column(s) present in the baseline are missing in the current table: {removed}.",
            method="Exact column-name comparison.", evidence={"columns_removed": removed}))
    if added:
        findings.append(QualityFinding(
            finding_id="DQ-schema-columns-added", category="other", severity="low",
            finding_class="confirmed", columns=added,
            claim=f"{len(added)} column(s) are new in the current table: {added}.",
            method="Exact column-name comparison.", evidence={"columns_added": added}))
    if type_changes:
        findings.append(QualityFinding(
            finding_id="DQ-schema-type-changes", category="other", severity="medium",
            finding_class="confirmed", columns=[t["column"] for t in type_changes],
            claim=f"{len(type_changes)} common column(s) changed inferred type: {type_changes}.",
            method="Comparison of loader-inferred column types.",
            evidence={"type_changes": type_changes}))
    for d in drift:
        if d.p_value is None or d.p_value >= alpha:
            continue
        test = ("two-sample Kolmogorov-Smirnov (scipy.stats.ks_2samp)" if d.test == "ks_2samp"
                else "chi-square test of homogeneity (scipy.stats.chi2_contingency, no Yates correction, "
                     f"categories with expected < {CHI2_MIN_EXPECTED:g} pooled into '{OTHER}')")
        extra = (f" PSI on baseline-decile bins = {d.psi:.4f} (empty-bin epsilon {PSI_EPSILON:g})."
                 if d.psi is not None else "")
        findings.append(QualityFinding(
            finding_id=f"DQ-drift-{d.column}", category="drift", severity="medium",
            finding_class="potential_problem", columns=[d.column],
            claim=(f"Column '{d.column}': the {d.kind} distribution in the current table shows a "
                   f"statistically significant difference at alpha={alpha} from the baseline "
                   f"(statistic={d.statistic:.4g}, p={d.p_value:.3g}); this is not proof of a data error."
                   + extra),
            method=f"{test}; finding when p < alpha={alpha}.",
            evidence={"test": d.test, "statistic": d.statistic, "p_value": d.p_value, "psi": d.psi,
                      "alpha": alpha, "psi_epsilon": PSI_EPSILON, "psi_bins": "baseline deciles",
                      "baseline_rows": bdf.height, "current_rows": cdf.height}))

    diagnostics: list[Diagnostic] = []
    for side, table in (("baseline", baseline), ("current", current)):
        for d in table.diagnostics:
            diagnostics.append(d.model_copy(update={"location": {**(d.location or {}), "dataset": side}}))
    return DatasetComparison(
        baseline_table=baseline.table_id, current_table=current.table_id,
        baseline_rows=bdf.height, current_rows=cdf.height, columns_added=added,
        columns_removed=removed, type_changes=type_changes, drift=drift, alpha=alpha,
        findings=findings, diagnostics=diagnostics)
