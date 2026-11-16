"""Exact statistical primitives used by Data Intelligence (Engine 02).

Conventions (all documented in ``DataQualityReport.thresholds`` too)
--------------------------------------------------------------------
* **Finite values only.** Null values are missing; NaN and +/-inf are *values*
  (not nulls, same as File Intelligence) but are excluded from every statistic
  and counted in ``non_finite_count``. Integers are converted to float64 for
  statistics (exact up to 2**53).
* **Standard deviation**: sample standard deviation, ``ddof=1``.
* **Quantiles**: ``numpy.quantile`` with ``method='linear'`` (numpy default;
  Hyndman-Fan type 7): ``q(p) = x[(n-1)p]`` interpolated linearly between the
  neighbouring order statistics.
* **Skewness**: ``scipy.stats.skew(x, bias=False)`` (adjusted Fisher-Pearson
  G1); null when n < 3 or all values are equal.
* **Kurtosis**: ``scipy.stats.kurtosis(x, fisher=True, bias=False)`` (excess,
  bias-corrected G2); null when n < 4 or all values are equal.
* **Histogram**: equal-width bins over ``[min, max]`` (each bin half-open
  ``[lower, upper)`` except the last, which is closed, as ``numpy.histogram``).
  Bin count from the Freedman-Diaconis width ``h = 2 * IQR * n**(-1/3)``,
  ``k = ceil((max - min) / h)``; when IQR = 0, Sturges ``k = ceil(log2 n) + 1``.
  ``k`` is clamped to ``[1, 50]``. A constant column has one bin ``[v, v]``; so does
  a column whose range overflows float64 (``max - min`` = inf).
* **Pearson / Spearman**: computed on pairwise complete observations (both
  values finite). Spearman = Pearson correlation of average ranks computed
  *within* the pairwise sample (identical to ``scipy.stats.spearmanr``). Null
  when fewer than 3 pairs or either side is constant. Clipped to [-1, 1].
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import polars as pl
from scipy import stats as sps

from app.models.data_quality import HistogramBin, NumericSummary

MAX_HISTOGRAM_BINS = 50
MIN_CORRELATION_PAIRS = 3


def fnum(value: object) -> float | None:
    """Finite float or ``None`` (NaN/inf never leak into JSON)."""
    if value is None:
        return None
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def numeric_arrays(s: pl.Series) -> tuple[np.ndarray, np.ndarray, int]:
    """Return ``(values_float64, finite_mask, non_finite_count)`` over the full column.

    ``values`` has NaN at null positions; ``finite_mask`` is True where the value is
    non-null and finite. ``non_finite_count`` counts non-null NaN/inf values.
    """
    if s.dtype == pl.Boolean:
        s = s.cast(pl.Int8)
    values = s.cast(pl.Float64).to_numpy().astype(np.float64, copy=False)
    null_mask = s.is_null().to_numpy()
    finite = np.isfinite(values)
    non_finite = int((~finite & ~null_mask).sum())
    return values, finite, non_finite


def is_constant(x: np.ndarray) -> bool:
    return x.size > 0 and bool(x.min() == x.max())


def quantiles(x: np.ndarray, ps: Sequence[float]) -> list[float]:
    return [float(v) for v in np.quantile(x, ps, method="linear")]


def numeric_summary(x: np.ndarray, non_finite_count: int) -> NumericSummary:
    """Summary of the finite values ``x`` (see module docstring)."""
    n = int(x.size)
    if n == 0:
        return NumericSummary(count=0, mean=None, std=None, min=None, p25=None, median=None,
                              p75=None, max=None, skewness=None, kurtosis=None, zero_count=0,
                              negative_count=0, non_finite_count=non_finite_count)
    q1, med, q3 = quantiles(x, [0.25, 0.5, 0.75])
    const = is_constant(x)
    return NumericSummary(
        count=n,
        mean=fnum(np.mean(x)),
        std=fnum(np.std(x, ddof=1)) if n >= 2 else None,
        min=fnum(x.min()), p25=fnum(q1), median=fnum(med), p75=fnum(q3), max=fnum(x.max()),
        skewness=fnum(sps.skew(x, bias=False)) if n >= 3 and not const else None,
        kurtosis=fnum(sps.kurtosis(x, fisher=True, bias=False)) if n >= 4 and not const else None,
        zero_count=int((x == 0).sum()), negative_count=int((x < 0).sum()),
        non_finite_count=non_finite_count)


def histogram_bin_count(x: np.ndarray) -> tuple[int, str]:
    """Return ``(k, rule)`` for non-constant finite ``x``."""
    n = x.size
    q1, q3 = quantiles(x, [0.25, 0.75])
    iqr = q3 - q1
    span = float(x.max()) - float(x.min())
    h = 2.0 * iqr * n ** (-1.0 / 3.0)
    if iqr > 0 and h > 0 and math.isfinite(span):
        k_float, rule = span / h, "freedman_diaconis"
    else:
        k_float, rule = math.log2(n) + 1.0, "sturges"
    k = int(math.ceil(min(k_float, float(MAX_HISTOGRAM_BINS))))
    return max(1, min(k, MAX_HISTOGRAM_BINS)), rule


def histogram(x: np.ndarray) -> list[HistogramBin] | None:
    if x.size == 0:
        return None
    lo, hi = float(x.min()), float(x.max())
    if lo == hi or not math.isfinite(hi - lo):  # constant, or range overflows float64
        return [HistogramBin(lower=lo, upper=hi, count=int(x.size))]
    k, _ = histogram_bin_count(x)
    try:
        counts, edges = np.histogram(x, bins=k, range=(lo, hi))
    except ValueError:  # bin width underflow for extreme magnitudes
        return [HistogramBin(lower=lo, upper=hi, count=int(x.size))]
    if not np.all(np.isfinite(edges)):  # pragma: no cover - defensive
        return [HistogramBin(lower=lo, upper=hi, count=int(x.size))]
    return [HistogramBin(lower=float(edges[i]), upper=float(edges[i + 1]), count=int(counts[i]))
            for i in range(k)]


def pearson(x: np.ndarray, y: np.ndarray) -> float | None:
    """Pearson r of two equal-length finite arrays; None if n < 3 or either is constant."""
    if x.size < MIN_CORRELATION_PAIRS or is_constant(x) or is_constant(y):
        return None
    xm = x - x.mean()
    ym = y - y.mean()
    denom = math.sqrt(float(np.dot(xm, xm)) * float(np.dot(ym, ym)))
    if denom == 0 or not math.isfinite(denom):
        return None
    r = float(np.dot(xm, ym)) / denom
    return fnum(max(-1.0, min(1.0, r)))


def sort_order(values: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Positions of the valid entries of ``values`` in ascending value order (computed once)."""
    idx = np.flatnonzero(valid)
    dtype = np.int32 if values.size < 2**31 else np.int64
    return idx[np.argsort(values[idx], kind="stable")].astype(dtype, copy=False)


def subset_ranks(values: np.ndarray, order: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Average ranks (1-based, ties averaged) of ``values`` restricted to ``mask``.

    ``order`` comes from :func:`sort_order` on a superset of ``mask``. Returns a
    full-length array (NaN outside ``mask``). Equivalent to
    ``scipy.stats.rankdata(values[mask], method='average')`` placed at the mask
    positions, but O(n) because the sort is reused.
    """
    keep = order[mask[order]]
    sv = values[keep]
    out = np.full(values.shape, np.nan)
    if sv.size == 0:
        return out
    starts_flag = np.empty(sv.size, dtype=bool)
    starts_flag[0] = True
    np.not_equal(sv[1:], sv[:-1], out=starts_flag[1:])
    starts = np.flatnonzero(starts_flag)
    ends = np.append(starts[1:], sv.size) - 1
    avg = (starts + ends) / 2.0 + 1.0
    out[keep] = avg[np.cumsum(starts_flag) - 1]
    return out
