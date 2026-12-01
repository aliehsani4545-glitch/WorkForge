"""Shared helpers of the statistics engine: value extraction, summaries, keys and the result builder.

Value rules (identical in every analysis):

* ``None`` / null cells are **missing** and excluded.
* NaN and +/-inf in a numeric column are **non-finite** and excluded (counted separately).
* In a text (string / mixed) column, a value that parses as a number is used; any other text is
  **non-numeric** and excluded (counted). Nothing is ever replaced by 0.
* Boolean, date, time and duration columns are not numeric.

Every float that leaves the engine goes through :func:`clean` (NaN/inf -> ``None``; numpy scalars ->
Python), so payloads are valid strict JSON.
"""

from __future__ import annotations

import hashlib
import math
import re
import warnings
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.models.files import InferredType
from app.models.statistics import (AssumptionCheck, AssumptionStatus, BoxStats, Chart, HistogramChartBin,
                                   ReportFinding, ReportMetric, ResultTable, TableColumn, TestResult,
                                   VariableSummary)

CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None

NUMERIC_TYPES = (InferredType.integer, InferredType.float)
TEXT_TYPES = (InferredType.string, InferredType.mixed)
MAX_HISTOGRAM_BINS = 50
MAX_BOX_OUTLIERS = 200
MAX_POINTS = 2000
SHAPIRO_MAX_N = 5000
_KEY_OK = re.compile(r"[^A-Za-z0-9_\-]")
_KEY_FULL = re.compile(r"[^A-Za-z0-9_.:\-]")


class AnalysisError(Exception):
    """The analysis cannot be computed for a stated reason (stored as status ``not_computable``)."""


# ---------------------------------------------------------------- JSON safety
def clean(value: Any) -> Any:
    """NaN/inf -> None; numpy scalars and arrays -> Python values (recursively for containers)."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, int):
        return value
    if isinstance(value, np.ndarray):
        return [clean(v) for v in value.tolist()]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def fnum(value: Any) -> float | None:
    v = clean(value)
    if isinstance(v, bool) or v is None:
        return None
    return float(v) if isinstance(v, (int, float)) else None


@contextmanager
def captured_warnings(sink: list[str]) -> Iterator[None]:
    """Collect library warnings (they carry information, e.g. small-sample caveats) instead of losing them."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        yield
    for w in caught:
        text = str(w.message).split("\n")[0][:300]
        if text and text not in sink:
            sink.append(text)


# ---------------------------------------------------------------- keys
def col_key(name: str) -> str:
    """Metric-key form of a column name: unsafe characters -> '_', plus a short hash of the original
    name whenever it had to be changed or shortened (so 'a b' and 'a_b' never collide)."""
    safe = _KEY_OK.sub("_", name)[:48]
    if safe != name or not safe:
        safe = f"{safe}-h{hashlib.sha1(name.encode('utf-8')).hexdigest()[:6]}"
    return safe


def value_key(value: Any) -> str:
    return col_key("(missing)" if value is None else str(value))


def make_key(*parts: str) -> str:
    key = ".".join(p for p in parts if p)
    if _KEY_FULL.search(key):  # safety net: no key may break the results-index pattern
        key = _KEY_FULL.sub("_", key) + "-h" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:6]
    if len(key) > 120:
        key = key[:105] + "-h" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return key


# ---------------------------------------------------------------- value extraction
@dataclass
class NumCol:
    name: str
    inferred_type: InferredType
    values: np.ndarray            # finite numbers used, in row order
    rows: np.ndarray              # 0-based data row index of each used value
    total: int
    missing: int
    non_numeric: int
    non_finite: int
    usable: bool
    reason: str | None = None

    @property
    def n(self) -> int:
        return int(self.values.size)

    def summary(self, role: str) -> VariableSummary:
        return VariableSummary(name=self.name, role=role, inferred_type=self.inferred_type, total=self.total,
                               used=self.n, missing=self.missing, non_numeric=self.non_numeric,
                               non_finite=self.non_finite)


def require_column(table: LoadedTable, name: str) -> pl.Series:
    if name not in table.df.columns:
        raise AnalysisError(f"Column '{name}' is not in table '{table.table_id}'")
    return table.df.get_column(name)


def float_series(s: pl.Series, inferred: InferredType) -> tuple[pl.Series | None, int]:
    """Float view of a column (nulls kept) and the number of non-null text values that are not numbers.
    ``None`` when the column cannot be numeric."""
    if inferred in NUMERIC_TYPES and s.dtype.is_numeric():
        return s.cast(pl.Float64), 0
    if inferred in TEXT_TYPES and s.dtype == pl.String:
        parsed = s.str.strip_chars().cast(pl.Float64, strict=False)
        non_numeric = int(parsed.null_count() - s.null_count())
        if parsed.len() - parsed.null_count() == 0:
            return None, non_numeric
        return parsed, non_numeric
    return None, 0


def numeric(table: LoadedTable, name: str) -> NumCol:
    s = require_column(table, name)
    inferred = table.column_types.get(name, InferredType.empty)
    total, missing = s.len(), s.null_count()
    fs, non_numeric = float_series(s, inferred)
    if fs is None:
        reason = (f"'{name}' is {inferred.value}, not numeric" if non_numeric == 0
                  else f"'{name}' holds text and none of its values is a number")
        return NumCol(name, inferred, np.empty(0), np.empty(0, dtype=np.int64), total, missing,
                      non_numeric if inferred in TEXT_TYPES else 0, 0, False, reason)
    arr = fs.to_numpy(allow_copy=True).astype(float, copy=False)  # nulls -> NaN in the copy
    present = ~fs.is_null().to_numpy()
    finite = np.isfinite(arr)
    non_finite = int((present & ~finite).sum())
    keep = present & finite
    rows = np.flatnonzero(keep)
    return NumCol(name, inferred, arr[keep], rows, total, missing, non_numeric, non_finite, True)


def numeric_frame(table: LoadedTable, names: Sequence[str]) -> tuple[np.ndarray, np.ndarray, list[NumCol]]:
    """Listwise-complete matrix (rows x names) of finite numbers and the row indices used."""
    cols = [numeric(table, n) for n in names]
    bad = [c for c in cols if not c.usable]
    if bad:
        raise AnalysisError("; ".join(c.reason or c.name for c in bad))
    height = table.df.height
    mask = np.ones(height, dtype=bool)
    full = np.full((height, len(cols)), np.nan)
    for j, c in enumerate(cols):
        m = np.zeros(height, dtype=bool)
        m[c.rows] = True
        mask &= m
        full[c.rows, j] = c.values
    rows = np.flatnonzero(mask)
    return full[rows], rows, cols


def text_values(s: pl.Series) -> list[str | None]:
    """Category labels of any column (None for null)."""
    if s.dtype == pl.String:
        return s.to_list()
    out: list[str | None] = []
    for v in s.to_list():
        if v is None:
            out.append(None)
        elif isinstance(v, float) and v.is_integer():
            out.append(str(int(v)) if abs(v) < 1e15 else repr(v))
        else:
            out.append(str(v))
    return out


# ---------------------------------------------------------------- summaries
def quantile(x: np.ndarray, p: float) -> float | None:
    """Linear interpolation between order statistics (numpy default, Hyndman-Fan type 7)."""
    return float(np.quantile(x, p)) if x.size else None


def describe(x: np.ndarray, confidence: float = 0.95) -> dict[str, float | int | None]:
    n = int(x.size)
    out: dict[str, float | int | None] = {"n": n}
    if n == 0:
        for k in ("mean", "std", "variance", "se", "ci_low", "ci_high", "min", "q1", "median", "q3", "max",
                  "iqr", "range", "skewness", "kurtosis", "cv", "sum"):
            out[k] = None
        return out
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else None
    se = sd / math.sqrt(n) if sd is not None else None
    if se is not None and n >= 2:
        t = float(st.t.ppf(0.5 + confidence / 2, n - 1))
        ci = (mean - t * se, mean + t * se)
    else:
        ci = (None, None)
    q1, med, q3 = (float(v) for v in np.quantile(x, [0.25, 0.5, 0.75]))
    constant = bool(np.ptp(x) == 0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        skew = float(st.skew(x, bias=False)) if n >= 3 and not constant else None
        kurt = float(st.kurtosis(x, fisher=True, bias=False)) if n >= 4 and not constant else None
    out.update(mean=mean, std=sd, variance=sd * sd if sd is not None else None, se=se, ci_low=ci[0], ci_high=ci[1],
               min=float(x.min()), q1=q1, median=med, q3=q3, max=float(x.max()), iqr=q3 - q1,
               range=float(np.ptp(x)), skewness=skew, kurtosis=kurt,
               cv=(sd / abs(mean)) if sd is not None and mean != 0 else None, sum=float(np.sum(x)))
    return {k: clean(v) for k, v in out.items()}


def histogram(x: np.ndarray, bins: int | None = None) -> list[HistogramChartBin]:
    if x.size == 0:
        return []
    lo, hi = float(x.min()), float(x.max())
    if lo == hi:
        return [HistogramChartBin(lower=lo, upper=hi, count=int(x.size))]
    if bins is None:
        q1, q3 = np.quantile(x, [0.25, 0.75])
        width = 2 * (q3 - q1) / (x.size ** (1 / 3))
        bins = int(math.ceil((hi - lo) / width)) if width > 0 else int(math.ceil(math.log2(x.size) + 1))
        bins = max(1, min(MAX_HISTOGRAM_BINS, bins))
    counts, edges = np.histogram(x, bins=bins, range=(lo, hi))
    return [HistogramChartBin(lower=float(edges[i]), upper=float(edges[i + 1]), count=int(c)) for i, c in enumerate(counts)]


def box(label: str, x: np.ndarray) -> BoxStats:
    if x.size == 0:
        return BoxStats(label=label, n=0, q1=None, median=None, q3=None, whisker_low=None, whisker_high=None, mean=None)
    q1, med, q3 = (float(v) for v in np.quantile(x, [0.25, 0.5, 0.75]))
    iqr = q3 - q1
    lo_fence, hi_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inside = x[(x >= lo_fence) & (x <= hi_fence)]
    outs = np.sort(x[(x < lo_fence) | (x > hi_fence)])
    return BoxStats(label=label, n=int(x.size), q1=q1, median=med, q3=q3,
                    whisker_low=float(inside.min()) if inside.size else q1,
                    whisker_high=float(inside.max()) if inside.size else q3,
                    mean=float(np.mean(x)), outliers=[float(v) for v in outs[:MAX_BOX_OUTLIERS]])


def thin(n: int, limit: int = MAX_POINTS) -> np.ndarray:
    """Deterministic even-stride subsample of indices 0..n-1 (all when n <= limit)."""
    if n <= limit:
        return np.arange(n)
    return np.unique(np.linspace(0, n - 1, limit).round().astype(int))


def adjust_pvalues(pvals: Sequence[float | None], method: str) -> list[float | None]:
    """Multiple-comparison adjustment of the known p-values (None stays None)."""
    from statsmodels.stats.multitest import multipletests
    idx = [i for i, p in enumerate(pvals) if p is not None]
    out: list[float | None] = [None] * len(pvals)
    if not idx:
        return out
    if method == "none" or len(idx) == 1:
        for i in idx:
            out[i] = pvals[i]
        return out
    adj = multipletests([pvals[i] for i in idx], method=method)[1]
    for i, a in zip(idx, adj):
        out[i] = float(a)
    return out


def magnitude(name: str, value: float | None) -> str | None:
    """Conventional effect-size labels (Cohen 1988 and common rules of thumb); conventions, not judgements."""
    if value is None:
        return None
    v = abs(value)
    cuts = {"d": (0.2, 0.5, 0.8), "r": (0.1, 0.3, 0.5), "eta2": (0.01, 0.06, 0.14), "v": (0.1, 0.3, 0.5)}[name]
    if v < cuts[0]:
        return "negligible"
    if v < cuts[1]:
        return "small"
    if v < cuts[2]:
        return "medium"
    return "large"


def normality_check(x: np.ndarray, label: str, alpha: float) -> AssumptionCheck:
    """Shapiro-Wilk for 3 <= n <= 5000. With large n a small deviation is 'significant'; with small n the
    test has little power. Both are stated."""
    n = int(x.size)
    if n < 3:
        return AssumptionCheck(assumption=f"Normality of {label}", status=AssumptionStatus.not_checked,
                               detail=f"Not checkable with n = {n} (< 3).")
    if np.ptp(x) == 0:
        return AssumptionCheck(assumption=f"Normality of {label}", status=AssumptionStatus.violated,
                               detail="All values are equal (zero variance).")
    if n > SHAPIRO_MAX_N:
        sk = float(st.skew(x, bias=False))
        status = AssumptionStatus.met if abs(sk) < 1 else AssumptionStatus.questionable
        return AssumptionCheck(assumption=f"Normality of {label}", status=status, method="skewness (n > 5000)",
                               statistic=sk, detail=f"n = {n} is too large for Shapiro-Wilk; skewness {sk:.3g}. "
                               "With large samples the central limit theorem makes mean-based tests robust.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w, p = st.shapiro(x)
    p = float(p)
    if p >= alpha:
        status, detail = AssumptionStatus.met, f"Shapiro-Wilk p = {p:.3g} >= {alpha}: no evidence against normality."
    else:
        status = AssumptionStatus.violated if n < 50 else AssumptionStatus.questionable
        detail = f"Shapiro-Wilk p = {p:.3g} < {alpha}: evidence against normality."
        if n >= 50:
            detail += " With n >= 50, mean-based tests are fairly robust to moderate non-normality."
    if n < 20:
        detail += f" With n = {n} the test has low power: passing it is weak evidence of normality."
    return AssumptionCheck(assumption=f"Normality of {label}", status=status, method="scipy.stats.shapiro",
                           statistic=float(w), p_value=p, detail=detail)


def independence_assumption(context: str = "observations") -> AssumptionCheck:
    return AssumptionCheck(assumption=f"Independent {context}", status=AssumptionStatus.not_checked,
                           detail="Cannot be verified from the data; it follows from how the data were collected "
                                  "(for example no repeated measurements of the same unit, no time dependence).")


def fmt(v: float | int | None, digits: int = 4) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, int):
        return f"{v:,}"
    if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-3):
        return f"{v:.{digits - 1}e}"
    return f"{v:,.{digits}g}" if abs(v) >= 1 else f"{v:.{digits}g}"


def fmt_p(p: float | None) -> str:
    if p is None:
        return "n/a"
    return "< 0.0001" if p < 1e-4 else f"{p:.4f}"


# ---------------------------------------------------------------- result builder
@dataclass
class Builder:
    """Collects one analysis' outputs. Ids are deterministic (order of creation)."""

    prefix: str
    tables: list[ResultTable] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)
    tests: list[TestResult] = field(default_factory=list)
    metrics: list[ReportMetric] = field(default_factory=list)
    findings: list[ReportFinding] = field(default_factory=list)
    methodology: list[str] = field(default_factory=list)
    variables: list[VariableSummary] = field(default_factory=list)
    lib_warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    summary_parts: list[str] = field(default_factory=list)
    _keys: set[str] = field(default_factory=set)

    def finding(self, finding_class: str, statement: str, severity: str = "info",
                columns: Sequence[str] = ()) -> None:
        fid = make_key(f"STAT-{self.prefix}-{len(self.findings) + 1:03d}")
        self.findings.append(ReportFinding(id=fid, finding_class=finding_class, severity=severity,  # type: ignore[arg-type]
                                           statement=statement[:4000], columns=list(columns)))

    def metric(self, key: str, label: str, value: Any, basis: str = "calculated", unit: str | None = None,
               group: str | None = None, note: str | None = None) -> None:
        key = make_key(key)
        if key in self._keys or len(self.metrics) >= 4900:
            return
        self._keys.add(key)
        v = clean(value)
        self.metrics.append(ReportMetric(key=key, label=label[:200], value=v, unit=unit, basis=basis,  # type: ignore[arg-type]
                                         group=group[:80] if group else None, note=note))

    def table(self, tid: str, title: str, columns: Sequence[tuple[str, str, str]], rows: Sequence[dict[str, Any]],
              note: str | None = None) -> None:
        self.tables.append(ResultTable(id=tid, title=title, note=note,
                                       columns=[TableColumn(key=k, label=lbl, kind=kind) for k, lbl, kind in columns],  # type: ignore[arg-type]
                                       rows=[clean(r) for r in rows]))

    def chart(self, chart: Chart) -> None:
        self.charts.append(chart)

    def test(self, result: TestResult) -> None:
        self.tests.append(result)

    def method(self, text: str) -> None:
        if text not in self.methodology:
            self.methodology.append(text)

    def exclusions(self, col: NumCol) -> None:
        """Facts about excluded values of one numeric column."""
        parts = []
        if col.missing:
            parts.append(f"{col.missing} missing")
        if col.non_numeric:
            parts.append(f"{col.non_numeric} non-numeric text")
        if col.non_finite:
            parts.append(f"{col.non_finite} non-finite (NaN/inf)")
        if parts:
            sev = "medium" if (col.total and (col.total - col.n) / col.total >= 0.05) else "low"
            self.finding("fact", f"'{col.name}': {', '.join(parts)} of {col.total} values excluded "
                                 f"({col.n} used). Excluded values are not replaced by 0 or imputed.",
                         severity=sev, columns=[col.name])
        if col.non_numeric:
            self.finding("limitation", f"'{col.name}' mixes numbers and text; {col.non_numeric} text values were "
                                       "excluded. Check whether they encode real values (for example '<5' or 'n/a').",
                         severity="medium", columns=[col.name])


def test_result(**kw: Any) -> TestResult:
    """TestResult with every float cleaned and `significant` derived from (adjusted) p."""
    for k in ("statistic", "df", "df2", "p_value", "p_adjusted", "estimate", "ci_low", "ci_high", "effect_size"):
        if k in kw:
            kw[k] = fnum(kw[k])
    p = kw.get("p_adjusted") if kw.get("p_adjusted") is not None else kw.get("p_value")
    kw.setdefault("significant", None if p is None else bool(p < kw["alpha"]))
    return TestResult(**kw)
