"""Hypothesis property tests for Data Intelligence invariants."""

from __future__ import annotations

import numpy as np
import polars as pl
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.engines.data_intelligence import compare_datasets

from .helpers import analyze, assert_json_safe, table

SETTINGS = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])

small_ints = st.one_of(st.none(), st.integers(min_value=-3, max_value=3))
small_text = st.one_of(st.none(), st.sampled_from(["a", "b", "A", " a", "c"]))
floats = st.one_of(st.none(), st.floats(min_value=-1e6, max_value=1e6, allow_nan=False,
                                        allow_infinity=False))
any_floats = st.one_of(st.none(), st.floats(allow_nan=True, allow_infinity=True, width=64))


@st.composite
def frames(draw, cell=small_ints, max_cols=3, max_rows=40):
    n_cols = draw(st.integers(min_value=1, max_value=max_cols))
    n_rows = draw(st.integers(min_value=0, max_value=max_rows))
    return {f"c{i}": draw(st.lists(cell, min_size=n_rows, max_size=n_rows)) for i in range(n_cols)}


@SETTINGS
@given(st.one_of(frames(cell=small_ints), frames(cell=small_text)))
def test_duplicate_count_equals_rows_minus_distinct(data):
    r = analyze(data)
    rows = list(zip(*data.values(), strict=True))
    assert r.duplicates.duplicate_row_count == len(rows) - len(set(rows))
    assert sum(g.count - 1 for g in r.duplicates.groups) == r.duplicates.duplicate_row_count
    counts = [g.count for g in r.duplicates.groups]
    assert counts == sorted(counts, reverse=True)


@SETTINGS
@given(frames(cell=small_ints, max_cols=3), st.data())
def test_key_duplicates_match_python(data, draw):
    key = draw.draw(st.sampled_from(sorted(data)))
    r = analyze(data, duplicate_key_columns=[key])
    assert r.duplicates.duplicate_row_count == len(data[key]) - len(set(data[key]))


@SETTINGS
@given(st.lists(floats, min_size=0, max_size=60), st.sampled_from(["iqr", "mad"]),
       st.floats(min_value=0.5, max_value=5))
def test_outlier_bounds_contain_all_non_outliers(values, method, k):
    r = analyze({"x": pl.Series(values, dtype=pl.Float64)}, outlier_method=method, outlier_threshold=k)
    if all(v is None for v in values):
        assert r.outliers == []  # no values -> 'empty' column, not numeric
        return
    o = r.outliers[0]
    flagged = set(o.outlier_row_indices)
    assert o.outlier_count == len(flagged)
    for i, v in enumerate(values):
        if v is None or i in flagged:
            continue
        if o.lower_bound is not None:
            assert o.lower_bound - 1e-9 * max(1, abs(o.lower_bound)) <= v
            assert v <= o.upper_bound + 1e-9 * max(1, abs(o.upper_bound))
    for i in flagged:
        assert not (o.lower_bound <= values[i] <= o.upper_bound)


@SETTINGS
@given(frames(cell=floats, max_cols=4, max_rows=30))
def test_correlation_matrix_symmetric_and_bounded(data):
    r = analyze({k: pl.Series(v, dtype=pl.Float64) for k, v in data.items()})
    for m in r.correlations:
        k = len(m.columns)
        for i in range(k):
            for j in range(k):
                a, b = m.matrix[i][j], m.matrix[j][i]
                assert a == b
                assert m.pair_counts[i][j] == m.pair_counts[j][i]
                if a is not None:
                    assert -1.0 <= a <= 1.0
                    if i != j:
                        assert m.pair_counts[i][j] >= 3
            assert m.matrix[i][i] in (1.0, None)


@SETTINGS
@given(frames(cell=small_ints, max_cols=4))
def test_missing_patterns_partition_rows(data):
    r = analyze(data)
    n = len(next(iter(data.values())))
    distinct_patterns = {tuple(k for k in data if data[k][i] is None) for i in range(n)} - {()}
    if len(distinct_patterns) <= 20:
        assert sum(p.row_count for p in r.missing_patterns) + r.complete_row_count == n
    assert r.complete_row_count == sum(all(data[k][i] is not None for k in data) for i in range(n))


@SETTINGS
@given(frames(cell=any_floats, max_cols=3, max_rows=30))
def test_never_leaks_nan(data):
    t = table({k: pl.Series(v, dtype=pl.Float64) for k, v in data.items()})
    r = analyze(t)
    for c in r.columns:
        finite = [v for v in data[c.name] if v is not None and np.isfinite(v)]
        if c.numeric is None:  # all-null column is 'empty'
            assert all(v is None for v in data[c.name])
        else:
            assert c.numeric.count == len(finite)
    assert_json_safe(compare_datasets(t, t))


@SETTINGS
@given(st.lists(st.text(alphabet=st.sampled_from(
    list("aAbB ßSsΣσς\t\n\r\x0b\x0c\x1c\x1f  İiKK")), max_size=8), max_size=30))
def test_vectorised_normalisation_equals_python(values):
    from app.engines.data_intelligence.quality import normalize_category, normalized_keys
    got = normalized_keys(pl.Series(values, dtype=pl.String)).to_list()
    assert got == [normalize_category(v) for v in values]


@SETTINGS
@given(st.lists(st.one_of(st.none(), st.integers(min_value=-5, max_value=5)), min_size=1, max_size=50),
       st.data())
def test_subset_ranks_equal_scipy_rankdata(values, draw):
    from scipy import stats as sps

    from app.engines.data_intelligence import stats as dis
    x = np.array([np.nan if v is None else float(v) for v in values])
    valid = np.isfinite(x)
    mask = valid & np.array(draw.draw(st.lists(st.booleans(), min_size=len(values),
                                               max_size=len(values))))
    order = dis.sort_order(x, valid)
    ranks = dis.subset_ranks(x, order, mask)
    if mask.any():
        np.testing.assert_allclose(ranks[mask], sps.rankdata(x[mask], method="average"))
    assert np.isnan(ranks[~mask]).all()
