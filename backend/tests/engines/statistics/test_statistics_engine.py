"""Statistics engine: exact values on small hand-checkable data, cross-checked against scipy/statsmodels."""

from __future__ import annotations

import datetime as dt
import json
import math

import numpy as np
import polars as pl
import pytest
import statsmodels.api as sm
from scipy import stats as st

from app.engines.datasets import LoadedTable
from app.engines.statistics import analyze, quality_context
from app.engines.statistics.common import col_key, make_key
from app.models.files import InferredType
from app.models.statistics import StatisticsReport, StatisticsRequest

F = "pfl_0123456789abcdef"
X = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]  # mean 5, sample sd sqrt(32/7)


def _run(df: pl.DataFrame, types: dict[str, InferredType] | None = None, **req) -> StatisticsReport:
    table = LoadedTable.from_frame(df, column_types=types)
    report = analyze(table, StatisticsRequest(file_id=F, table_id="data", **req), file_name="t.csv", sha256="0" * 64)
    json.dumps(report.model_dump(mode="json"), allow_nan=False)  # strict JSON always
    return report


def _m(report: StatisticsReport) -> dict:
    return {m.key: m.value for m in report.metrics}


def _test(report: StatisticsReport, tid: str):
    return next(t for t in report.tests if t.id == tid)


def _classes(report: StatisticsReport) -> set[str]:
    return {f.finding_class for f in report.findings}


# ---------------------------------------------------------------- descriptive
def test_descriptive_exact_values():
    r = _run(pl.DataFrame({"x": X}), analysis="descriptive", variables=["x"])
    m = _m(r)
    assert r.status == "completed"
    assert m["x.n"] == 8 and m["x.mean"] == 5.0
    assert m["x.std"] == pytest.approx(math.sqrt(32 / 7), abs=1e-12)
    assert m["x.median"] == 4.5 and m["x.q1"] == 4.0 and m["x.q3"] == 5.5
    assert m["x.min"] == 2.0 and m["x.max"] == 9.0 and m["x.iqr"] == 1.5
    se = math.sqrt(32 / 7) / math.sqrt(8)
    assert m["x.se"] == pytest.approx(se, abs=1e-12)
    t = st.t.ppf(0.975, 7)
    assert m["x.ci_low"] == pytest.approx(5 - t * se, abs=1e-12) and m["x.ci_high"] == pytest.approx(5 + t * se, abs=1e-12)
    assert m["x.skewness"] == pytest.approx(st.skew(X, bias=False), abs=1e-12)
    assert m["x.kurtosis"] == pytest.approx(st.kurtosis(X, bias=False), abs=1e-12)
    assert {c.kind for c in r.charts} == {"histogram", "box"}
    assert sum(b.count for b in r.charts[0].bins) == 8
    assert "calculation" in _classes(r)


def test_missing_nonfinite_and_text_are_excluded_never_zero():
    df = pl.DataFrame({"x": ["2", "4", "4", "4", "5", "5", "7", "9", None, "n/a", "<5"]})
    r = _run(df, types={"x": InferredType.mixed}, analysis="descriptive", variables=["x"])
    m = _m(r)
    assert m["x.n"] == 8 and m["x.mean"] == 5.0 and m["x.missing"] == 3
    v = r.variables[0]
    assert (v.missing, v.non_numeric, v.used) == (1, 2, 8)
    assert any("mixes numbers and text" in f.statement for f in r.findings)
    nan = _run(pl.DataFrame({"x": [*X, float("nan"), float("inf")]}), analysis="descriptive", variables=["x"])
    assert _m(nan)["x.mean"] == 5.0 and nan.variables[0].non_finite == 2


def test_non_numeric_variable_is_skipped_partial():
    r = _run(pl.DataFrame({"x": X, "g": list("abcdefgh")}), analysis="descriptive", variables=["x", "g"])
    assert r.status == "partial" and "g" in (r.status_explanation or "")
    assert "g.mean" not in _m(r)


def test_constant_and_tiny_inputs_give_none_not_nan():
    r = _run(pl.DataFrame({"x": [3.0, 3.0]}), analysis="descriptive", variables=["x"])
    m = _m(r)
    assert m["x.std"] == 0.0 and m["x.skewness"] is None and m["x.kurtosis"] is None and m["x.cv"] == 0.0
    one = _run(pl.DataFrame({"x": [3.0]}), analysis="descriptive", variables=["x"])
    assert _m(one)["x.std"] is None and _m(one)["x.ci_low"] is None


def test_reproducible():
    df = pl.DataFrame({"x": X, "y": [1.0, 3, 2, 5, 4, 6, 8, 9]})
    a = _run(df, analysis="correlation", variables=["x", "y"]).model_dump(mode="json")
    b = _run(df, analysis="correlation", variables=["x", "y"]).model_dump(mode="json")
    assert a == b


# ---------------------------------------------------------------- distribution
def test_distribution_fits_match_closed_forms_and_scipy():
    rng = np.random.default_rng(3)
    x = rng.lognormal(1.0, 0.4, 60)
    r = _run(pl.DataFrame({"x": x}), analysis="distribution", variables=["x"])
    fits = {row["distribution"]: row for row in r.tables[0].rows}
    assert fits["Normal"]["params"] == f"{np.mean(x):.4g}, {np.std(x):.4g}"
    assert fits["Exponential"]["params"] == f"0, {np.mean(x):.4g}"
    s, loc, scale = st.lognorm.fit(x, floc=0)
    assert fits["Log-normal"]["log_likelihood"] == pytest.approx(np.sum(st.lognorm.logpdf(x, s, loc, scale)), rel=1e-9)
    assert fits["Log-normal"]["aic"] == pytest.approx(4 - 2 * fits["Log-normal"]["log_likelihood"], rel=1e-12)
    assert _test(r, "shapiro").p_value == pytest.approx(st.shapiro(x).pvalue, abs=1e-12)
    assert {c.kind for c in r.charts} == {"histogram", "qq"}
    assert _m(r)["x.best_fit"] in fits


def test_distribution_rejects_inapplicable_families():
    r = _run(pl.DataFrame({"x": [-1.0, 0, 1, 2, 3, 4, 5, 6, 7]}), analysis="distribution", variables=["x"])
    rows = {row["distribution"]: row for row in r.tables[0].rows}
    assert rows["Log-normal"]["applicable"] == "no" and rows["Normal"]["applicable"] == "yes"


def test_distribution_needs_eight_values():
    r = _run(pl.DataFrame({"x": [1.0, 2, 3]}), analysis="distribution", variables=["x"])
    assert r.status == "not_computable" and "at least 8" in r.status_explanation


# ---------------------------------------------------------------- frequency / aggregate
def test_frequency_counts_and_missing_row():
    r = _run(pl.DataFrame({"c": ["a", "b", "a", None]}), analysis="frequency", variables=["c"])
    rows = r.tables[0].rows
    assert rows[0] == {"value": "a", "count": 2, "percent_valid": pytest.approx(2 / 3), "percent_total": 0.5,
                       "cumulative_percent_valid": pytest.approx(2 / 3)}
    assert rows[-1]["value"] == "(missing)" and rows[-1]["percent_valid"] is None
    m = _m(r)
    assert m["c.mode"] == "a" and m["c.distinct"] == 2 and m["c.missing"] == 1
    assert m["c.entropy_bits"] == pytest.approx(-(2 / 3) * math.log2(2 / 3) - (1 / 3) * math.log2(1 / 3))


def test_aggregate_all_missing_group_has_no_sum():
    df = pl.DataFrame({"g": ["a", "a", "b", None], "v": [None, None, 4.0, 6.0]})
    r = _run(df, analysis="aggregate", variables=["v"], group_by=["g"],
             options={"aggregations": ["count", "sum", "mean"]})
    rows = {row["g"]: row for row in r.tables[0].rows}
    assert rows["a"]["v::count"] == 0 and rows["a"]["v::sum"] is None and rows["a"]["v::mean"] is None
    assert rows["b"]["v::sum"] == 4.0 and rows["(missing)"]["v::sum"] == 6.0
    assert _m(r)["v.sum:g:b"] == 4.0
    assert _m(r)["v.sum:g:a"] is None


# ---------------------------------------------------------------- outliers / missing / quality
def test_outliers_iqr_bounds():
    r = _run(pl.DataFrame({"x": [1.0, 2, 3, 4, 5, 100]}), analysis="outliers", variables=["x"])
    row = r.tables[0].rows[0]
    assert row["lower"] == pytest.approx(2.25 - 3.75) and row["upper"] == pytest.approx(4.75 + 3.75)
    assert row["outliers"] == 1 and r.tables[1].rows == [{"column": "x", "row": 6, "value": 100.0}]
    assert any("not proof of error" in f.statement for f in r.findings)


def test_outliers_mad_zero_is_not_computable_bounds():
    r = _run(pl.DataFrame({"x": [1.0, 1, 1, 1, 9]}), analysis="outliers", variables=["x"], options={"outlier_method": "mad"})
    assert r.tables[0].rows[0]["lower"] is None


def test_missing_analysis_counts_and_patterns():
    df = pl.DataFrame({"a": [1.0, None, 3, None], "b": ["x", None, "z", "w"]})
    r = _run(df, analysis="missing")
    m = _m(r)
    assert m["a.missing"] == 2 and m["b.missing"] == 1 and m["table.complete_rows"] == 2
    patterns = {row["pattern"]: row["rows"] for row in r.tables[1].rows}
    assert patterns == {"(complete)": 2, "a, b": 1, "a": 1}
    assert any("Little's MCAR" in f.statement for f in r.findings)


def test_quality_indicators_rse_and_grade():
    r = _run(pl.DataFrame({"x": X}), analysis="quality_indicators", variables=["x"])
    m = _m(r)
    assert m["x.rse"] == pytest.approx(math.sqrt(32 / 7) / math.sqrt(8) / 5)
    assert m["x.reliability"] == "unreliable"  # n = 8 < 10
    assert m["x.completeness"] == 1.0


# ---------------------------------------------------------------- correlation
def test_pearson_exact_and_causation_warning():
    df = pl.DataFrame({"x": [1.0, 2, 3, 4, 5], "y": [2.0, 4, 5, 4, 5]})
    r = _run(df, analysis="correlation", variables=["x", "y"])
    m = _m(r)
    assert m["corr.pearson:x:y"] == pytest.approx(6 / math.sqrt(60), abs=1e-12)
    assert m["corr.pearson:x:y.p_value"] == pytest.approx(st.pearsonr(df["x"], df["y"]).pvalue, abs=1e-12)
    assert any("Correlation is not causation" in f.statement and f.finding_class == "limitation" for f in r.findings)
    assert r.charts[0].kind == "scatter" and len(r.charts[0].series) == 2


def test_correlation_multiple_comparisons_holm():
    rng = np.random.default_rng(1)
    df = pl.DataFrame({k: rng.normal(size=30) for k in "abc"})
    r = _run(df, analysis="correlation", variables=["a", "b", "c"], options={"correlation_method": "spearman"})
    rows = r.tables[0].rows
    ps = [row["p"] for row in rows]
    from statsmodels.stats.multitest import multipletests
    expected = dict(zip(ps, multipletests(ps, method="holm")[1]))
    for row in rows:
        assert row["p_adjusted"] == pytest.approx(expected[row["p"]])
    assert any("3 correlations were tested" in f.statement for f in r.findings)


# ---------------------------------------------------------------- group comparison
def test_two_group_comparison_exact():
    df = pl.DataFrame({"y": [1.0, 2, 3, 4, 5, 3, 4, 5, 6, 7], "g": ["a"] * 5 + ["b"] * 5})
    r = _run(df, analysis="group_comparison", variables=["y"], group_by=["g"])
    w = _test(r, "welch_t")
    assert w.statistic == pytest.approx(-2.0) and w.df == pytest.approx(8.0)
    assert w.p_value == pytest.approx(2 * st.t.sf(2, 8), abs=1e-12)
    assert w.estimate == -2.0
    d = -2 / math.sqrt(2.5)
    assert w.effect_size == pytest.approx(d * (1 - 3 / 31), abs=1e-12)
    assert _test(r, "student_t").effect_size == pytest.approx(d, abs=1e-12)
    mw = _test(r, "mann_whitney")
    ref = st.mannwhitneyu([1, 2, 3, 4, 5], [3, 4, 5, 6, 7], alternative="two-sided")
    assert mw.p_value == pytest.approx(ref.pvalue) and mw.effect_size == pytest.approx(2 * ref.statistic / 25 - 1)
    assert all(t.assumptions for t in r.tests)
    assert sum(t.recommended for t in r.tests) == 1
    assert _m(r)["y.mean:g:a"] == 3.0


def test_three_group_anova_effects():
    groups = [[1.0, 2, 3], [2.0, 3, 4], [5.0, 6, 7]]
    df = pl.DataFrame({"y": sum(groups, []), "g": ["a"] * 3 + ["b"] * 3 + ["c"] * 3})
    r = _run(df, analysis="group_comparison", variables=["y"], group_by=["g"])
    a = _test(r, "anova")
    ref = st.f_oneway(*groups)
    assert a.statistic == pytest.approx(ref.statistic) and a.p_value == pytest.approx(ref.pvalue)
    # SS_between = 3((2-11/3)^2 + (3-11/3)^2 + (6-11/3)^2) = 26/... computed directly
    allv = np.array(sum(groups, []))
    ssb = sum(3 * (np.mean(g) - allv.mean()) ** 2 for g in groups)
    assert a.effect_size == pytest.approx(ssb / np.sum((allv - allv.mean()) ** 2))
    kw = _test(r, "kruskal")
    assert kw.effect_size == pytest.approx(st.kruskal(*groups).statistic / 8)
    assert r.tables[1].id == "posthoc" and len(r.tables[1].rows) == 3
    assert any("smallest group has 3" in f.statement for f in r.findings)


def test_group_with_single_value_is_not_computable():
    r = _run(pl.DataFrame({"y": [1.0, 2, 3], "g": ["a", "a", "b"]}), analysis="group_comparison", variables=["y"], group_by=["g"])
    assert r.status == "not_computable"


# ---------------------------------------------------------------- hypothesis tests
def test_one_sample_and_paired():
    r = _run(pl.DataFrame({"x": X}), analysis="hypothesis_test", variables=["x"], options={"test": "one_sample", "mu0": 4})
    t = _test(r, "one_sample_t")
    assert t.statistic == pytest.approx(1 / (math.sqrt(32 / 7) / math.sqrt(8)), abs=1e-12) and t.df == 7
    assert t.effect_size == pytest.approx(1 / math.sqrt(32 / 7))
    assert _test(r, "wilcoxon").p_value == pytest.approx(st.wilcoxon(np.array(X) - 4).pvalue)
    df = pl.DataFrame({"a": [1.0, 2, 3, 4, 5], "b": [2.0, 2, 4, 5, 7]})
    p = _run(df, analysis="hypothesis_test", variables=["a", "b"], options={"test": "paired"})
    pt = _test(p, "paired_t")
    assert pt.estimate == -1.0 and pt.effect_size == pytest.approx(-1 / math.sqrt(0.5))
    assert pt.p_value == pytest.approx(st.ttest_rel(df["a"], df["b"]).pvalue)


def test_chi_square_2x2_with_cramers_v_and_fisher():
    a = ["x"] * 30 + ["y"] * 30
    b = ["p"] * 10 + ["q"] * 20 + ["p"] * 20 + ["q"] * 10
    r = _run(pl.DataFrame({"a": a, "b": b}), analysis="hypothesis_test", variables=["a", "b"], options={"test": "chi_square"})
    chi = _test(r, "chi_square")
    assert chi.statistic == pytest.approx(5.4)  # Yates: 4 x 4.5^2 / 15
    assert chi.effect_size == pytest.approx(math.sqrt((20 / 3) / 60))
    assert _test(r, "fisher_exact").p_value == pytest.approx(st.fisher_exact([[10, 20], [20, 10]]).pvalue)
    assert chi.assumptions[1].status == "met"


def test_chi_square_small_expected_counts_flagged():
    r = _run(pl.DataFrame({"a": ["x", "x", "y", "z"], "b": ["p", "q", "p", "q"]}), analysis="hypothesis_test",
             variables=["a", "b"], options={"test": "chi_square"})
    assert _test(r, "chi_square").assumptions[1].status == "violated"


# ---------------------------------------------------------------- trend / time series
def test_trend_exact_on_row_order():
    r = _run(pl.DataFrame({"y": [1.0, 2, 3, 4, 5, 6.5]}), analysis="trend", variables=["y"])
    lr = st.linregress(np.arange(6), [1.0, 2, 3, 4, 5, 6.5])
    assert _test(r, "ols_trend").estimate == pytest.approx(lr.slope)
    mk = _test(r, "mann_kendall")
    assert mk.statistic == pytest.approx(1.0) and mk.estimate == pytest.approx(1.0)  # Theil-Sen median slope
    assert any(f.finding_class == "assumption" and "time order" in f.statement for f in r.findings)


def test_trend_on_dates_uses_days():
    d = [dt.date(2024, 1, 1) + dt.timedelta(days=2 * i) for i in range(6)]
    r = _run(pl.DataFrame({"d": d, "y": [0.0, 2, 4, 6, 8, 10]}), analysis="trend", variables=["y"], x_column="d")
    assert _test(r, "ols_trend").estimate == pytest.approx(1.0)  # 2 per 2 days
    assert r.charts[0].x_is_time


def test_timeseries_resampling_keeps_gaps_missing():
    d = [dt.date(2024, 1, 5), dt.date(2024, 1, 20), dt.date(2024, 3, 3)]
    df = pl.DataFrame({"d": d, "v": [1.0, 3.0, 5.0]})
    r = _run(df, analysis="timeseries", variables=["v"], x_column="d", options={"period": "month"})
    rows = r.tables[0].rows
    assert [(row["period"], row["value"]) for row in rows] == [("2024-01", 2.0), ("2024-02", None), ("2024-03", 5.0)]
    c = _run(df, analysis="timeseries", variables=[], x_column="d", options={"period": "month"})
    assert [row["value"] for row in c.tables[0].rows] == [2.0, 0.0, 1.0]


def test_timeseries_seasonality_with_two_cycles():
    d = [dt.date(2020 + i // 12, i % 12 + 1, 1) for i in range(36)]
    v = [10 + (5 if i % 12 in (5, 6, 7) else 0) + 0.1 * i for i in range(36)]
    r = _run(pl.DataFrame({"d": d, "v": v}), analysis="timeseries", variables=["v"], x_column="d", options={"period": "month"})
    m = _m(r)
    assert m["v.seasonal_strength:month"] > 0.9
    assert {t.id for t in r.tests} >= {"ols_trend", "mann_kendall", "ljung_box", "adf"}
    assert any(t.id == "seasonal" for t in r.tables)


# ---------------------------------------------------------------- regression
def test_ols_matches_statsmodels():
    df = pl.DataFrame({"x": [1.0, 2, 3, 4, 5], "y": [3.0, 5, 7, 9, 12]})
    r = _run(df, analysis="regression", variables=["y"], predictors=["x"])
    m = _m(r)
    assert m["ols:y.coef:x"] == pytest.approx(2.2) and m["ols:y.coef:intercept"] == pytest.approx(0.6)
    ref = sm.OLS(df["y"].to_numpy(), sm.add_constant(df["x"].to_numpy())).fit()
    assert m["ols:y.r2"] == pytest.approx(ref.rsquared) and m["ols:y.p:x"] == pytest.approx(ref.pvalues[1])
    f = _test(r, "ols_f")
    assert {a.assumption.split(" (")[0] for a in f.assumptions} >= {"Constant residual variance", "Normally distributed residuals"}
    assert {c.id for c in r.charts} == {"resid", "fit", "qq"}
    assert any("not causation" in x.statement for x in r.findings)


def test_ols_categorical_dummy_and_robust():
    rng = np.random.default_rng(5)
    g = ["a", "b", "c"] * 10
    x = rng.normal(size=30)
    y = 1 + 2 * x + np.array([{"a": 0, "b": 1, "c": 3}[k] for k in g]) + rng.normal(scale=0.1, size=30)
    r = _run(pl.DataFrame({"y": y, "x": x, "g": g}), analysis="regression", variables=["y"], predictors=["x", "g"],
             options={"robust_se": True})
    terms = [row["term"] for row in r.tables[0].rows]
    assert terms == ["(intercept)", "x", "g[b]", "g[c]"]
    exog = sm.add_constant(np.column_stack([x, [k == "b" for k in g], [k == "c" for k in g]]).astype(float))
    ref = sm.OLS(y, exog).fit(cov_type="HC3")
    assert [row["se"] for row in r.tables[0].rows] == pytest.approx(list(ref.bse))


def test_ols_too_few_rows():
    r = _run(pl.DataFrame({"x": [1.0, 2, 3], "y": [1.0, 2, 4]}), analysis="regression", variables=["y"], predictors=["x"])
    assert r.status == "not_computable"


# ---------------------------------------------------------------- keys, quality context, request validation
def test_metric_keys_are_stable_and_collision_free():
    assert col_key("Salary") == "Salary"
    assert col_key("a b") != col_key("a_b") and col_key("a b").startswith("a_b-h")
    assert len(make_key("x" * 300)) <= 120


def test_quality_context_findings():
    class Rec:
        quality_id = "dqr_1"
        sha256 = "1" * 64
        created_at = dt.datetime(2026, 1, 1)

        class report:
            row_count = 8

            class _F:
                category, severity, columns, claim = "missing_values", "high", ["x"], "x has 40% missing."
            findings = [_F()]
    qc = quality_context(Rec(), "0" * 64, ["x"])
    assert qc.available and qc.stale and len(qc.relevant_findings) == 1
    table = LoadedTable.from_frame(pl.DataFrame({"x": X}))
    r = analyze(table, StatisticsRequest(file_id=F, table_id="data", analysis="descriptive", variables=["x"]),
                file_name="t.csv", sha256="0" * 64, quality=qc)
    texts = " ".join(f.statement for f in r.findings)
    assert "different version of the file" in texts and "40% missing" in texts
    none = quality_context(None, "0" * 64, ["x"])
    assert not none.available


@pytest.mark.parametrize("body", [
    {"analysis": "correlation", "variables": ["x"]},
    {"analysis": "group_comparison", "variables": ["y"]},
    {"analysis": "timeseries", "variables": ["y"]},
    {"analysis": "regression", "variables": ["y"]},
    {"analysis": "descriptive", "variables": ["x", "x"]},
    {"analysis": "hypothesis_test", "variables": ["x"], "options": {"test": "paired"}},
    {"analysis": "descriptive", "variables": ["x"], "x_column": "d"},
])
def test_request_role_validation(body):
    with pytest.raises(ValueError):
        StatisticsRequest(file_id=F, table_id="data", **body)


# ---------------------------------------------------------------- results-index contract and capability coverage
def _unfriendly_frame() -> pl.DataFrame:
    rng = np.random.default_rng(11)
    n = 40
    x = rng.normal(5, 1, n)
    return pl.DataFrame({
        "Ålder (år)": x,
        "x.y": 2 * x + rng.normal(0, 0.5, n),
        "Dept #": [["Försäljning", "Drift"][i % 2] for i in range(n)],
        "Kön": [["k", "m", "a"][i % 3] for i in range(n)],
        "Datum": [dt.date(2023, 1, 1) + dt.timedelta(days=10 * i) for i in range(n)],
    })


@pytest.mark.parametrize("req", [
    {"analysis": "descriptive", "variables": ["Ålder (år)", "x.y"]},
    {"analysis": "distribution", "variables": ["Ålder (år)"]},
    {"analysis": "frequency", "variables": ["Dept #"]},
    {"analysis": "aggregate", "variables": ["x.y"], "group_by": ["Dept #", "Kön"]},
    {"analysis": "outliers", "variables": ["x.y"], "options": {"outlier_method": "zscore"}},
    {"analysis": "correlation", "variables": ["Ålder (år)", "x.y"], "options": {"correlation_method": "kendall"}},
    {"analysis": "trend", "variables": ["x.y"], "x_column": "Ålder (år)"},
    {"analysis": "timeseries", "variables": ["x.y"], "x_column": "Datum", "options": {"period": "month"}},
    {"analysis": "group_comparison", "variables": ["x.y"], "group_by": ["Kön"]},
    {"analysis": "missing"},
    {"analysis": "quality_indicators", "variables": ["x.y", "Dept #"]},
    {"analysis": "hypothesis_test", "variables": ["Dept #", "Kön"], "options": {"test": "chi_square"}},
    {"analysis": "hypothesis_test", "variables": ["Ålder (år)"], "options": {"test": "normality"}},
    {"analysis": "regression", "variables": ["x.y"], "predictors": ["Ålder (år)", "Dept #"]},
])
def test_every_analysis_builds_a_valid_results_envelope(req):
    from app.storage.statistics_store import StatisticsService
    body = dict(req)
    r = _run(_unfriendly_frame(), analysis=body.pop("analysis"), **body)
    assert r.status == "completed", r.status_explanation
    env = StatisticsService._envelope(r.request, r, "t.csv")  # validates the Metric / Finding key patterns
    assert len(env.metrics) == len(r.metrics) and len({m.key for m in env.metrics}) == len(env.metrics)


def test_kendall_zscore_normality_and_fdr_capabilities():
    rng = np.random.default_rng(2)
    a, b, c = rng.normal(size=25), rng.normal(size=25), rng.normal(size=25)
    df = pl.DataFrame({"a": a, "b": b, "c": c})
    k = _run(df, analysis="correlation", variables=["a", "b"], options={"correlation_method": "kendall"})
    assert _m(k)["corr.kendall:a:b"] == pytest.approx(st.kendalltau(a, b).statistic)
    z = _run(pl.DataFrame({"x": X}), analysis="outliers", variables=["x"], options={"outlier_method": "zscore"})
    sd = math.sqrt(32 / 7)
    assert z.tables[0].rows[0]["lower"] == pytest.approx(5 - 3 * sd) and z.tables[0].rows[0]["upper"] == pytest.approx(5 + 3 * sd)
    nt = _run(pl.DataFrame({"x": X}), analysis="hypothesis_test", variables=["x"], options={"test": "normality"})
    assert _test(nt, "shapiro:x").p_value == pytest.approx(st.shapiro(X).pvalue)
    f = _run(df, analysis="correlation", variables=["a", "b", "c"], options={"multiple_comparison": "fdr_bh"})
    from statsmodels.stats.multitest import multipletests
    rows = f.tables[0].rows
    expected = dict(zip([r["p"] for r in rows], multipletests([r["p"] for r in rows], method="fdr_bh")[1]))
    for row in rows:
        assert row["p_adjusted"] == pytest.approx(expected[row["p"]])
