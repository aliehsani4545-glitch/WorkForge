"""Shared helpers: summaries of simulated values that never turn 'not computable' into a number."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np

from app.models.simulation import Histogram, StaffingStats, Stats

CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None
HIST_BINS = 30


def noop_progress(_p: float | None, _m: str | None) -> None:
    return None


def fnum(v: Any) -> float | None:
    """A JSON-safe Python float, or None for NaN/inf/None."""
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def finite(a: np.ndarray) -> np.ndarray:
    return a[np.isfinite(a)]


def stats(values: np.ndarray, threshold: float | None = None, side: str = "above") -> Stats:
    total = int(values.size)
    ok = finite(values)
    n = int(ok.size)
    share = None
    if threshold is not None and total > 0:
        beyond = ok > threshold if side == "above" else ok < threshold
        share = float(beyond.sum()) / total
    if n == 0:
        return Stats(n=0, undefined=total, mean=None, sd=None, p5=None, p50=None, p95=None, minimum=None,
                     maximum=None, threshold_share=share)
    p5, p50, p95 = np.quantile(ok, [0.05, 0.5, 0.95])
    return Stats(n=n, undefined=total - n, mean=fnum(ok.mean()), sd=fnum(ok.std(ddof=1)) if n > 1 else None,
                 p5=fnum(p5), p50=fnum(p50), p95=fnum(p95), minimum=fnum(ok.min()), maximum=fnum(ok.max()),
                 threshold_share=share)


def short_stats(values: np.ndarray) -> StaffingStats:
    ok = finite(np.asarray(values, dtype=float))
    if ok.size == 0:
        return StaffingStats(mean=None, sd=None, p5=None, p50=None, p95=None, maximum=None)
    p5, p50, p95 = np.quantile(ok, [0.05, 0.5, 0.95])
    return StaffingStats(mean=fnum(ok.mean()), sd=fnum(ok.std(ddof=1)) if ok.size > 1 else None, p5=fnum(p5),
                         p50=fnum(p50), p95=fnum(p95), maximum=fnum(ok.max()))


def histogram(values: np.ndarray, lo: float | None = None, hi: float | None = None,
              bins: int = HIST_BINS, integer: bool = False) -> Histogram:
    ok = finite(np.asarray(values, dtype=float))
    if ok.size == 0:
        return Histogram(edges=[], counts=[])
    lo = float(ok.min()) if lo is None else lo
    hi = float(ok.max()) if hi is None else hi
    if integer:
        lo_i, hi_i = math.floor(lo), math.ceil(hi)
        width = max(1, math.ceil((hi_i - lo_i + 1) / bins))
        edges = np.arange(lo_i - 0.5, hi_i + 0.5 + width, width, dtype=float)
    elif hi <= lo:
        edges = np.array([lo - 0.5, lo + 0.5]) if lo == 0 else np.array([lo - abs(lo) * 0.05, lo + abs(lo) * 0.05])
    else:
        edges = np.linspace(lo, hi, bins + 1)
    counts, edges = np.histogram(ok, bins=edges)
    return Histogram(edges=[float(e) for e in edges], counts=[int(c) for c in counts])
