from __future__ import annotations

import math

import numpy as np
import polars as pl
import pytest
from hypothesis import given, settings, strategies as st

from app.engines.cross_validation import verify
from app.engines.workbook_xray import analyze_workbook
from app.models.reviews import VerificationStatus as S

from .conftest import DATA_ID, WB_ID, check_outcome
from .fakes import FakeContext, make_finding


def formula_finding(cell: str, **loc):
    location = {"file": "schedule.xlsx", "sheet": "Personschema", "cell": cell, **loc}
    return make_finding(category="formula_anomaly", location=location,
                        suggested_method="formula_pattern_comparison")


# ---------------------------------------------------------------- CLAIM 002: formula pattern
def test_g24_confirmed_with_real_xray(ctx):
    out = check_outcome(verify(formula_finding("G24"), ctx))
    assert out.status == S.CONFIRMED
    assert out.method_id == "formula_pattern_comparison" and out.method_version == "1.0"
    assert out.parameters == {"file_id": WB_ID, "sheet": "Personschema", "cell": "G24", "min_neighbors": 2}
    assert out.tested_proposition == ("The formula at Personschema!G24 differs from the majority pattern of "
                                      "comparable adjacent formula cells.")
    assert out.criteria["min_neighbors"] == 2
    cell_ev = out.evidence[0].values
    assert cell_ev == {"formula": "=SUM(B24:E24)", "normalized": "=SUM(R[0]C[-5]:R[0]C[-2])"}
    inc = out.evidence[1].values
    assert inc["cell"] == "G24" and inc["expected_normalized"] == "=SUM(R[0]C[-5]:R[0]C[-1])"
    assert inc["matching_neighbors"] == 29
    col_run = next(r for r in out.calculation_details["runs"] if r["direction"] == "column")
    assert col_run["range"] == "G4:G33" and col_run["majority_count"] == 29 and col_run["own_form_count"] == 1
    comparable = next(e for e in out.evidence if e.description.startswith("Comparable cells")).values
    assert len(comparable) == 20 and comparable[0]["cell"] == "G23"
    assert out.data_references[0] == {"file_id": WB_ID, "file": "schedule.xlsx", "sha256": ctx.xrays[WB_ID].sha256,
                                      "sheet": "Personschema", "cell": "G24"}
    assert out.calculation_details["parameter_sources"] == {
        "file_id": "location", "sheet": "location", "cell": "location", "min_neighbors": "default"}
    assert out.calculation_details["stored_xray_flags_cell"] is True


def test_g10_contradicted(ctx):
    out = check_outcome(verify(formula_finding("G10"), ctx))
    assert out.status == S.CONTRADICTED
    assert "G4:G33: 29 of 30" in out.status_reason


def test_cell_without_formula_not_verifiable(ctx):
    out = check_outcome(verify(formula_finding("B10"), ctx))
    assert out.status == S.NOT_VERIFIABLE and "holds no formula" in out.status_reason


def test_unknown_sheet_not_verifiable(ctx):
    out = check_outcome(verify(formula_finding("G24", sheet="Nope"), ctx))
    assert out.status == S.NOT_VERIFIABLE and "does not exist" in out.status_reason


def test_no_xray_requires_running_xray(ctx):
    del ctx.xrays[WB_ID]
    out = check_outcome(verify(formula_finding("G24"), ctx))
    assert out.status == S.NOT_VERIFIABLE
    assert out.additional_requirements == ["Run Workbook X-Ray on schedule.xlsx"]


def test_truncated_xray_not_verifiable(ctx, workbook):
    ctx.xrays[WB_ID] = analyze_workbook(workbook, max_formulas=5)
    out = check_outcome(verify(formula_finding("G24"), ctx))
    assert out.status == S.NOT_VERIFIABLE and "formulas_truncated" in out.status_reason
    assert "max_formulas" in out.additional_requirements[0]


def test_partially_confirmed_majority_not_adjacent(ctx):
    out = check_outcome(verify(formula_finding("H7"), ctx))
    assert out.status == S.PARTIALLY_CONFIRMED
    assert "does not flag it" in out.status_reason
    # H6 sits next to a run of 2 majority cells -> flagged
    assert verify(formula_finding("H6"), ctx).status == S.CONFIRMED


def test_tied_forms_require_human_review(ctx):
    out = check_outcome(verify(formula_finding("J6"), ctx))
    assert out.status == S.REQUIRES_HUMAN_REVIEW
    assert "No strict majority" in out.status_reason


def test_short_run_not_verifiable(ctx):
    out = check_outcome(verify(formula_finding("K4"), ctx))
    assert out.status == S.NOT_VERIFIABLE and "fewer than" in out.status_reason


def test_dollar_and_lowercase_cell(ctx):
    out = check_outcome(verify(formula_finding("$g$24"), ctx))
    assert out.status == S.CONFIRMED


def test_min_neighbors_param_recorded(ctx):
    out = check_outcome(verify(formula_finding("H6"), ctx, parameters={"min_neighbors": 3}))
    # A run of 2 matching cells no longer satisfies min_neighbors=3 -> differs but not flagged
    assert out.status == S.PARTIALLY_CONFIRMED
    assert out.criteria["min_neighbors"] == 3
    assert out.calculation_details["parameter_sources"]["min_neighbors"] == "explicit"


# ---------------------------------------------------------------- CLAIM 001: workload
ACTUAL = np.array([40.0, 38.0, 20.0, 42.0])  # Anna, Bertil, Cecilia, David
REF_STD = math.sqrt(308 / 3)
REF_CV = REF_STD / 35.0
REF_GINI = 136 / 1120


def workload_finding(**params):
    return make_finding(category="workload_distribution", location={"file": "staffing.xlsx", "table": "Hours"},
                        suggested_method="workload_distribution",
                        suggested_parameters={"entity_column": "Employee", "value_column": "Hours", **params})


def test_workload_without_threshold_requires_human_review(ctx):
    out = check_outcome(verify(workload_finding(), ctx))
    assert out.status == S.REQUIRES_HUMAN_REVIEW
    assert "requires a defined threshold" in out.status_reason
    st = out.evidence[0].values
    assert st["n_entities"] == 4 and st["mean"] == pytest.approx(35.0) and st["median"] == pytest.approx(39.0)
    assert st["std"] == pytest.approx(REF_STD, rel=1e-12)
    assert st["cv"] == pytest.approx(REF_CV, rel=1e-12)
    assert st["gini"] == pytest.approx(REF_GINI, rel=1e-12)
    assert st["min_entity"] == "Cecilia" and st["max_entity"] == "David"
    assert st["max_to_min_ratio"] == pytest.approx(2.1)
    assert out.criteria is None
    assert out.tested_proposition == "Workload (sum of Hours per Employee) is unevenly distributed"
    assert out.parameters["aggregate"] == "sum"


def test_workload_confirmed_below_actual_cv(ctx):
    out = check_outcome(verify(workload_finding(cv_threshold=0.25), ctx))
    assert out.status == S.CONFIRMED
    assert out.criteria["cv_threshold"] == 0.25
    assert out.criteria["checks"][0]["exceeded"] is True
    assert out.tested_proposition.endswith(": CV > 0.25")


def test_workload_contradicted_above_actual_cv(ctx):
    out = check_outcome(verify(workload_finding(cv_threshold=0.3, max_to_min_ratio_threshold=2.5), ctx))
    assert out.status == S.CONTRADICTED
    assert [c["exceeded"] for c in out.criteria["checks"]] == [False, False]


def test_workload_ratio_threshold_confirms(ctx):
    out = check_outcome(verify(workload_finding(cv_threshold=0.9, max_to_min_ratio_threshold=2.0), ctx))
    assert out.status == S.CONFIRMED and "max_to_min_ratio" in out.status_reason


def test_workload_count_and_mean(ctx):
    out = check_outcome(verify(workload_finding(aggregate="count"), ctx))
    per = {d["entity"]: d["value"] for d in out.evidence[1].values}
    assert per == {"Anna": 2, "David": 2, "Bertil": 1, "Cecilia": 1}
    out = check_outcome(verify(workload_finding(aggregate="mean"), ctx))
    per = {d["entity"]: d["value"] for d in out.evidence[1].values}
    assert per == {"Anna": 20, "David": 21, "Bertil": 38, "Cecilia": 20}


def test_workload_entities_filter_and_too_few(ctx):
    out = check_outcome(verify(workload_finding(entities=["Anna", "Bertil", "Zed"]), ctx))
    assert out.evidence[0].values["n_entities"] == 2
    assert out.calculation_details["missing_requested_entities"] == ["Zed"]
    out = check_outcome(verify(workload_finding(entities=["Anna"]), ctx))
    assert out.status == S.NOT_VERIFIABLE and "Fewer than 2" in out.status_reason


def test_workload_undefined_ratio_never_contradicts(ctx):
    ctx.add_table(DATA_ID, "Zero", pl.DataFrame({"E": ["a", "b", "c"], "V": [0.0, 1.0, 2.0]}))
    f = make_finding(location={"file": "staffing.xlsx", "table": "Zero"})
    out = check_outcome(verify(f, ctx, method_id="workload_distribution",
                               parameters={"entity_column": "E", "value_column": "V",
                                           "max_to_min_ratio_threshold": 5}))
    assert out.status == S.REQUIRES_HUMAN_REVIEW and "undefined" in out.status_reason


def test_workload_text_value_column_rejected(ctx):
    out = check_outcome(verify(workload_finding(value_column="Employee"), ctx))
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("column_not_numeric")


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(["a", "b", "c", "d", "e"]),
                          st.floats(0.5, 1000, allow_nan=False, allow_infinity=False)), min_size=1, max_size=60))
def test_workload_cv_matches_numpy(rows):
    ents = [e for e, _ in rows]
    values = np.array([v for _, v in rows])
    if len(set(ents)) < 2:
        return
    ctx = FakeContext()
    ctx.add_file("f", "t.csv")
    ctx.add_table("f", "data", pl.DataFrame({"E": ents, "V": values}))
    f = make_finding(location={"file": "t.csv", "table": "data"})
    out = check_outcome(verify(f, ctx, method_id="workload_distribution",
                               parameters={"entity_column": "E", "value_column": "V"}))
    sums = np.array([values[[i for i in range(len(ents)) if ents[i] == e]].sum() for e in sorted(set(ents))])
    st = out.evidence[0].values
    assert st["cv"] == pytest.approx(sums.std(ddof=1) / sums.mean(), rel=1e-9)
    assert st["std"] == pytest.approx(sums.std(ddof=1), rel=1e-9, abs=1e-9)
    diffs = np.abs(sums[:, None] - sums[None, :]).sum()
    assert st["gini"] == pytest.approx(diffs / (2 * len(sums) ** 2 * sums.mean()), rel=1e-9, abs=1e-12)


def test_workload_all_null_entity_is_not_zero(ctx):
    ctx.add_table(DATA_ID, "Nulls", pl.DataFrame({"E": ["a", "a", "b", "c", "d"],
                                                  "V": [10.0, None, 11.0, 12.0, None]}))
    f = make_finding(location={"file": "staffing.xlsx", "table": "Nulls"})
    out = check_outcome(verify(f, ctx, method_id="workload_distribution",
                               parameters={"entity_column": "E", "value_column": "V", "cv_threshold": 0.5}))
    # 'd' has only nulls: excluded, not a zero that would inflate the CV
    assert out.evidence[0].values["n_entities"] == 3
    assert out.calculation_details["null_value_rows"] == 2
    assert out.calculation_details["entities_excluded_all_null"] == 1
    assert out.status == S.CONTRADICTED


def test_workload_negative_mean_cv_undefined(ctx):
    ctx.add_table(DATA_ID, "Neg", pl.DataFrame({"E": ["a", "b", "c"], "V": [-5.0, -1.0, -9.0]}))
    f = make_finding(location={"file": "staffing.xlsx", "table": "Neg"})
    out = check_outcome(verify(f, ctx, method_id="workload_distribution",
                               parameters={"entity_column": "E", "value_column": "V", "cv_threshold": 0.1}))
    assert out.evidence[0].values["cv"] is None
    assert out.status == S.REQUIRES_HUMAN_REVIEW


@pytest.mark.parametrize("params", [{"cv_threshold": float("nan")}, {"cv_threshold": float("inf")},
                                    {"max_to_min_ratio_threshold": float("inf")}])
def test_non_finite_thresholds_rejected(ctx, params):
    out = check_outcome(verify(workload_finding(), ctx, parameters=params))
    assert out.status == S.NOT_VERIFIABLE
    assert any("finite number" in r and next(iter(params)) in r for r in out.additional_requirements)
