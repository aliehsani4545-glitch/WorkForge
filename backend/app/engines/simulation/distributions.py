"""Distributions: sampling with explicit seeds, central values, quantiles and plain-language descriptions.

Random streams are derived from ``(seed, label)`` through SHA-256, never Python's ``hash()`` (which is
randomised per process): the same seed always gives the same draws, and adding a variable does not
change the draws of the others. Normal samples are not truncated; a model that needs non-negative values
should say so in its expression (for example ``max(0, x)``).
"""

from __future__ import annotations

import hashlib
import math

import numpy as np
from scipy import stats as sps

from app.models.simulation import (DiscreteDist, EmpiricalDist, ExponentialDist, FixedDist, LognormalDist, NormalDist, TriangularDist,
                                   UniformDist)


def stream(seed: int, label: str) -> np.random.Generator:
    digest = hashlib.sha256(f"{int(seed)}|{label}".encode()).digest()
    words = [int.from_bytes(digest[i:i + 4], "little") for i in range(0, 16, 4)]
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence(words)))


def _lognormal_params(mean: float, sd: float) -> tuple[float, float]:
    sigma2 = math.log(1.0 + (sd / mean) ** 2)
    return math.log(mean) - sigma2 / 2.0, math.sqrt(sigma2)


def _triangular_ppf(d: TriangularDist, q: float) -> float:
    c = (d.mode - d.low) / (d.high - d.low)
    return float(sps.triang.ppf(q, c, loc=d.low, scale=d.high - d.low))


def sample(dist, rng: np.random.Generator, n: int, empirical: np.ndarray | None = None) -> np.ndarray:
    if isinstance(dist, FixedDist):
        return np.full(n, float(dist.value))
    if isinstance(dist, UniformDist):
        return rng.uniform(dist.low, dist.high, n)
    if isinstance(dist, TriangularDist):
        if dist.low == dist.high:
            return np.full(n, float(dist.low))
        return rng.triangular(dist.low, dist.mode, dist.high, n)
    if isinstance(dist, NormalDist):
        return rng.normal(dist.mean, dist.sd, n)
    if isinstance(dist, LognormalDist):
        mu, sigma = _lognormal_params(dist.mean, dist.sd)
        return rng.lognormal(mu, sigma, n)
    if isinstance(dist, ExponentialDist):
        return rng.exponential(dist.mean, n)
    if isinstance(dist, DiscreteDist):
        w = np.asarray(dist.weights, dtype=float)
        return rng.choice(np.asarray(dist.values, dtype=float), size=n, p=w / w.sum())
    if isinstance(dist, EmpiricalDist):
        assert empirical is not None and empirical.size > 0
        return rng.choice(empirical, size=n, replace=True)
    raise TypeError(f"unknown distribution {type(dist).__name__}")


def central(dist, empirical: np.ndarray | None = None) -> float:
    if isinstance(dist, FixedDist):
        return float(dist.value)
    if isinstance(dist, UniformDist):
        return (dist.low + dist.high) / 2.0
    if isinstance(dist, TriangularDist):
        return float(dist.mode)
    if isinstance(dist, NormalDist | LognormalDist | ExponentialDist):
        return float(dist.mean)
    if isinstance(dist, DiscreteDist):
        w = np.asarray(dist.weights, dtype=float)
        return float(np.dot(np.asarray(dist.values, dtype=float), w / w.sum()))
    assert empirical is not None
    return float(np.median(empirical))


def quantile(dist, q: float, empirical: np.ndarray | None = None) -> float:
    if isinstance(dist, FixedDist):
        return float(dist.value)
    if isinstance(dist, UniformDist):
        return dist.low + q * (dist.high - dist.low)
    if isinstance(dist, TriangularDist):
        return _triangular_ppf(dist, q)
    if isinstance(dist, NormalDist):
        return float(sps.norm.ppf(q, dist.mean, dist.sd))
    if isinstance(dist, LognormalDist):
        mu, sigma = _lognormal_params(dist.mean, dist.sd)
        return float(math.exp(mu + sigma * sps.norm.ppf(q)))
    if isinstance(dist, ExponentialDist):
        return float(-dist.mean * math.log(1.0 - q))
    if isinstance(dist, DiscreteDist):
        order = np.argsort(dist.values, kind="stable")
        vals = np.asarray(dist.values, dtype=float)[order]
        w = np.asarray(dist.weights, dtype=float)[order]
        cum = np.cumsum(w / w.sum())
        return float(vals[min(int(np.searchsorted(cum, q - 1e-12)), len(vals) - 1)])
    assert empirical is not None
    return float(np.quantile(empirical, q))


def _g(v: float) -> str:
    return f"{v:.6g}"


def describe(dist, empirical: np.ndarray | None = None) -> str:
    if isinstance(dist, FixedDist):
        return f"fixed at {_g(dist.value)}"
    if isinstance(dist, UniformDist):
        return f"uniform between {_g(dist.low)} and {_g(dist.high)}"
    if isinstance(dist, TriangularDist):
        return f"triangular (min {_g(dist.low)}, most likely {_g(dist.mode)}, max {_g(dist.high)})"
    if isinstance(dist, NormalDist):
        return f"normal (mean {_g(dist.mean)}, sd {_g(dist.sd)}; not truncated)"
    if isinstance(dist, LognormalDist):
        return f"lognormal (mean {_g(dist.mean)}, sd {_g(dist.sd)})"
    if isinstance(dist, ExponentialDist):
        return f"exponential (mean {_g(dist.mean)})"
    if isinstance(dist, DiscreteDist):
        w = np.asarray(dist.weights, dtype=float)
        parts = [f"{_g(v)} ({_g(p * 100)} %)" for v, p in zip(dist.values, w / w.sum(), strict=True)]
        return "discrete: " + ", ".join(parts[:12]) + (" ..." if len(parts) > 12 else "")
    n = 0 if empirical is None else int(empirical.size)
    return (f"empirical: resampled with replacement from {n} observed values of column '{dist.column}' "
            f"(table '{dist.table_id}')")
