"""compare_datasets: schema diff, KS + PSI, chi-square."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import stats as sps

from app.core.errors import ValidationFailed
from app.engines.data_intelligence import compare_datasets, psi

from .helpers import assert_json_safe, table


def _drift(cmp, name):
    return next(d for d in cmp.drift if d.column == name)


def test_identical_numeric_data() -> None:
    rng = np.random.default_rng(3)
    x = list(rng.normal(size=300))
    t = table({"x": x})
    cmp = compare_datasets(t, t)
    d = _drift(cmp, "x")
    assert d.test == "ks_2samp" and d.kind == "numeric"
    assert d.statistic == 0.0 and d.p_value == pytest.approx(1.0)
    assert d.psi == pytest.approx(0.0, abs=1e-12)
    assert cmp.findings == []
    assert_json_safe(cmp)


def test_shifted_numeric_data_detected() -> None:
    rng = np.random.default_rng(4)
    a, b = rng.normal(size=500), rng.normal(loc=1.0, size=500)
    cmp = compare_datasets(table({"x": list(a)}), table({"x": list(b)}), alpha=0.01)
    d = _drift(cmp, "x")
    ref = sps.ks_2samp(a, b)
    assert d.statistic == pytest.approx(ref.statistic) and d.p_value == pytest.approx(ref.pvalue)
    assert d.p_value < 0.01 and d.psi > 0.25
    f = cmp.findings[0]
    assert f.finding_id == "DQ-drift-x" and f.finding_class == "potential_problem"
    assert "statistically significant difference at alpha=0.01" in f.claim
    assert "not proof of a data error" in f.claim
    assert_json_safe(cmp)


def test_psi_hand_computed() -> None:
    base = np.arange(1, 11, dtype=float)  # deciles 1.9, 2.8, ... 9.1 -> one value per bin
    cur = np.array([1.0] * 5 + [10.0] * 5)
    b = np.full(10, 0.1)
    c = np.array([0.5] + [1e-6] * 8 + [0.5])
    expected = float(np.sum((c - b) * np.log(c / b)))
    assert psi(base, cur) == pytest.approx(expected)
    assert psi(base, base) == 0.0
    # ties: baseline with few distinct values -> de-duplicated edges, still finite
    assert math.isfinite(psi(np.array([1.0] * 50 + [2.0] * 50), np.array([2.0] * 100)))


def test_categorical_chi2_matches_scipy() -> None:
    base = ["A"] * 40 + ["B"] * 35 + ["C"] * 25
    cur = ["A"] * 20 + ["B"] * 30 + ["C"] * 50 + [None] * 3
    cmp = compare_datasets(table({"c": base}), table({"c": cur}))
    d = _drift(cmp, "c")
    ref = sps.chi2_contingency([[40, 35, 25], [20, 30, 50]], correction=False)
    assert d.test == "chi2_contingency" and d.kind == "categorical"
    assert d.statistic == pytest.approx(ref.statistic) and d.p_value == pytest.approx(ref.pvalue)
    assert d.current_summary["null_count"] == 3
    assert any(f.finding_id == "DQ-drift-c" for f in cmp.findings)


def test_categorical_identical_and_pooling() -> None:
    base = ["A"] * 30 + ["B"] * 30 + ["r1", "r2", "r3"]
    t = table({"c": base})
    d = _drift(compare_datasets(t, t), "c")
    assert d.p_value == pytest.approx(1.0) and d.statistic == pytest.approx(0.0)
    assert "__other__" in d.note
    ref = sps.chi2_contingency([[30, 30, 3], [30, 30, 3]], correction=False)
    assert d.statistic == pytest.approx(ref.statistic)


def test_categorical_insufficient_categories() -> None:
    d = _drift(compare_datasets(table({"c": ["A"] * 10}), table({"c": ["A"] * 12})), "c")
    assert d.test == "none" and d.p_value is None and "Fewer than 2 categories" in d.note


def test_schema_diff_and_type_changes() -> None:
    base = table({"id": [1, 2, 3], "old": ["a", "b", "c"], "v": [1, 2, 3], "s": ["x", "y", "z"]})
    cur = table({"id": [1, 2, 3], "new": [1.0, 2.0, 3.0], "v": [1.5, 2.5, 3.5], "s": [1, 2, 3]})
    cmp = compare_datasets(base, cur)
    assert cmp.columns_added == ["new"] and cmp.columns_removed == ["old"]
    assert cmp.type_changes == [{"column": "v", "baseline_type": "integer", "current_type": "float"},
                                {"column": "s", "baseline_type": "string", "current_type": "integer"}]
    assert _drift(cmp, "v").test == "ks_2samp"  # integer -> float still numeric
    assert _drift(cmp, "s").test == "none"
    ids = [f.finding_id for f in cmp.findings]
    assert {"DQ-schema-columns-removed", "DQ-schema-columns-added", "DQ-schema-type-changes"} <= set(ids)
    assert_json_safe(cmp)


def test_alpha_validation() -> None:
    t = table({"x": [1, 2]})
    for bad in (0, 1, -0.1, 1.5):
        with pytest.raises(ValidationFailed):
            compare_datasets(t, t, alpha=bad)


def test_numeric_without_values_and_nonfinite() -> None:
    base = table({"x": [float("nan"), None]})
    cur = table({"x": [1.0, 2.0, float("inf")]})
    d = _drift(compare_datasets(base, cur), "x")
    assert d.test == "none" and d.current_summary["non_finite_count"] == 1
    assert_json_safe(compare_datasets(base, cur))
