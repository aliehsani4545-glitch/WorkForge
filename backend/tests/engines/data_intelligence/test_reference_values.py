"""Reference-value tests against hand computations, numpy and scipy."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import stats as sps

from app.engines.data_intelligence.stats import histogram, histogram_bin_count

from .helpers import analyze, column

X = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0, 12.5, -1.0]


def test_numeric_summary_matches_numpy_scipy() -> None:
    data = X + [None, float("nan"), float("inf")]
    r = analyze({"x": data})
    c = column(r, "x")
    n = c.numeric
    arr = np.array(X)
    assert c.null_count == 1  # NaN/inf are values, not nulls
    assert n.count == 10
    assert n.non_finite_count == 2
    assert n.mean == pytest.approx(arr.mean())
    assert n.std == pytest.approx(arr.std(ddof=1))
    assert n.std == pytest.approx(math.sqrt(sum((v - arr.mean()) ** 2 for v in X) / 9))
    assert n.p25 == pytest.approx(np.quantile(arr, 0.25))
    assert n.median == pytest.approx(np.median(arr))
    assert n.p75 == pytest.approx(np.quantile(arr, 0.75))
    # hand-computed linear interpolation: sorted -1,2,4,4,4,5,5,7,9,12.5 ; (n-1)*0.25 = 2.25
    assert n.p25 == pytest.approx(4.0)
    assert n.p75 == pytest.approx(5 + 0.75 * (7 - 5))
    assert n.min == -1.0 and n.max == 12.5
    assert n.skewness == pytest.approx(sps.skew(arr, bias=False))
    assert n.kurtosis == pytest.approx(sps.kurtosis(arr, fisher=True, bias=False))
    assert n.zero_count == 0 and n.negative_count == 1


def test_skew_kurtosis_null_rules() -> None:
    r = analyze({"a": [1.0, 2.0, 4.0], "b": [3.0, 3.0, 3.0], "c": [1.0, 5.0, None]})
    a, b, c = (column(r, k).numeric for k in "abc")
    assert a.skewness == pytest.approx(sps.skew([1, 2, 4], bias=False))
    assert a.kurtosis is None  # n < 4
    assert b.skewness is None and b.kurtosis is None and b.std == 0.0  # zero variance
    assert c.skewness is None and c.std == pytest.approx(np.std([1, 5], ddof=1))


def test_histogram_freedman_diaconis() -> None:
    rng = np.random.default_rng(1)
    x = rng.normal(size=1000)
    q1, q3 = np.quantile(x, [0.25, 0.75])
    expected_k = math.ceil((x.max() - x.min()) / (2 * (q3 - q1) * 1000 ** (-1 / 3)))
    k, rule = histogram_bin_count(x)
    assert rule == "freedman_diaconis"
    assert k == min(expected_k, 50)
    bins = histogram(x)
    assert len(bins) == k
    assert sum(b.count for b in bins) == 1000
    assert bins[0].lower == x.min() and bins[-1].upper == x.max()
    np.testing.assert_array_equal([b.count for b in bins], np.histogram(x, bins=k)[0])


def test_histogram_sturges_fallback_and_cap() -> None:
    x = np.array([0.0] * 10 + [1.0, 100.0])  # IQR = 0
    k, rule = histogram_bin_count(x)
    assert rule == "sturges" and k == math.ceil(math.log2(12)) + 1
    wide = np.concatenate([np.linspace(0, 1, 1000), [1e9]])
    assert histogram_bin_count(wide)[0] == 50
    const = histogram(np.array([3.0, 3.0]))
    assert len(const) == 1 and const[0].count == 2 and const[0].lower == const[0].upper == 3.0


def test_iqr_outliers_known_data_with_row_indices() -> None:
    values = [None] + [float(v) for v in range(1, 11)] + [100.0, -50.0]
    r = analyze({"v": values})
    o = r.outliers[0]
    finite = np.array([v for v in values if v is not None])
    q1, q3 = np.quantile(finite, [0.25, 0.75])
    assert o.method.method == "iqr" and o.method.threshold == 1.5
    assert o.lower_bound == pytest.approx(q1 - 1.5 * (q3 - q1))
    assert o.upper_bound == pytest.approx(q3 + 1.5 * (q3 - q1))
    assert o.outlier_count == 2
    assert o.outlier_row_indices == [11, 12]  # 0-based rows of the loaded table (row 0 is null)
    assert o.example_values == [100.0, -50.0]
    f = next(f for f in r.findings if f.finding_id == "DQ-outliers-v")
    assert f.finding_class == "potential_problem" and "IQR" in f.method


def test_iqr_hand_computed() -> None:
    r = analyze({"v": [float(v) for v in range(1, 11)] + [100.0]})
    o = r.outliers[0]
    # sorted 1..10,100: Q1 = x[2.5] = 3.5, Q3 = x[7.5] = 8.5, IQR = 5
    assert (o.lower_bound, o.upper_bound) == (pytest.approx(-4.0), pytest.approx(16.0))
    assert o.outlier_row_indices == [10]


def test_mad_outliers_hand_computed() -> None:
    r = analyze({"v": [1.0, 2.0, 3.0, 4.0, 5.0, 100.0]}, outlier_method="mad")
    o = r.outliers[0]
    # median 3.5, |dev| = 2.5,1.5,.5,.5,1.5,96.5 -> MAD = 1.5
    assert o.method.threshold == 3.5
    assert o.lower_bound == pytest.approx(3.5 - 3.5 * 1.5 / 0.6745)
    assert o.upper_bound == pytest.approx(3.5 + 3.5 * 1.5 / 0.6745)
    assert o.outlier_row_indices == [5]
    assert 0.6745 * (100 - 3.5) / 1.5 > 3.5 > 0.6745 * 2.5 / 1.5


def test_mad_zero_flags_nothing_with_diagnostic() -> None:
    r = analyze({"v": [5.0, 5.0, 5.0, 5.0, 9.0]}, outlier_method="mad", outlier_threshold=2.0)
    o = r.outliers[0]
    assert o.outlier_count == 0 and o.lower_bound is None
    assert o.method.threshold == 2.0
    assert any(d.code == "mad_zero" for d in r.diagnostics)


def test_correlations_match_scipy_pairwise() -> None:
    rng = np.random.default_rng(7)
    a = rng.normal(size=60)
    b = 0.6 * a + rng.normal(size=60)
    c = rng.exponential(size=60)
    a_l, b_l, c_l = list(a), list(b), list(c)
    for i in (3, 10, 20):
        a_l[i] = None
    for i in (5, 10, 40):
        b_l[i] = None
    c_l[7] = float("nan")  # non-finite: excluded like a missing value
    r = analyze({"a": a_l, "b": b_l, "c": c_l})
    pear = next(m for m in r.correlations if m.method == "pearson")
    spear = next(m for m in r.correlations if m.method == "spearman")
    cols = {"a": a_l, "b": b_l, "c": c_l}
    for i, x in enumerate(pear.columns):
        for j, y in enumerate(pear.columns):
            xs = np.array([np.nan if v is None else v for v in cols[x]], dtype=float)
            ys = np.array([np.nan if v is None else v for v in cols[y]], dtype=float)
            m = np.isfinite(xs) & np.isfinite(ys)
            assert pear.pair_counts[i][j] == m.sum()
            if i == j:
                assert pear.matrix[i][j] == 1.0
                continue
            assert pear.matrix[i][j] == pytest.approx(sps.pearsonr(xs[m], ys[m]).statistic, abs=1e-12)
            assert spear.matrix[i][j] == pytest.approx(sps.spearmanr(xs[m], ys[m]).statistic, abs=1e-12)
    assert pear.pair_counts[0][1] == 55


def test_correlation_null_when_constant_or_too_few_pairs() -> None:
    r = analyze({"a": [1.0, 2.0, 3.0, 4.0], "k": [2.0, 2.0, 2.0, 2.0],
                 "s": [1.0, None, None, 7.0]})
    m = next(m for m in r.correlations if m.method == "pearson")
    idx = {c: i for i, c in enumerate(m.columns)}
    assert m.matrix[idx["a"]][idx["k"]] is None
    assert m.matrix[idx["k"]][idx["k"]] is None
    assert m.matrix[idx["a"]][idx["s"]] is None and m.pair_counts[idx["a"]][idx["s"]] == 2
    assert m.matrix[idx["s"]][idx["s"]] is None


def test_spearman_ties_match_scipy() -> None:
    a = [1, 2, 2, 3, 3, 3, 4, 5]
    b = [5, 3, 3, 2, 2, 8, 1, 1]
    r = analyze({"a": a, "b": b}, correlation_methods=["spearman"])
    assert len(r.correlations) == 1
    assert r.correlations[0].matrix[0][1] == pytest.approx(sps.spearmanr(a, b).statistic)
