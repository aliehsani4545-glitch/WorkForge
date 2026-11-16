from __future__ import annotations

from datetime import time

import polars as pl
import pytest

from app.engines.cross_validation import verify
from app.models.reviews import VerificationStatus as S

from .conftest import DATA_ID, WB_ID, check_outcome, dt, make_rule
from .fakes import make_finding

LOC = {"file": "staffing.xlsx", "table": "Shifts"}


def run(ctx, method_id, location=None, **params):
    return check_outcome(verify(make_finding(location=location or LOC), ctx, method_id=method_id, parameters=params))


# ---------------------------------------------------------------- CLAIM 003: interval overlap
OV = dict(start_column="Start", end_column="End", group_column="Employee")


def test_overlapping_shifts_confirmed_with_exact_pairs(ctx):
    out = run(ctx, "interval_overlap", id_columns=["ShiftId"], **OV)
    assert out.status == S.CONFIRMED
    assert out.tested_proposition == "At least one pair of intervals for the same Employee overlaps"
    pairs = out.evidence[0].values
    assert pairs == [{"group": "Anna",
                      "a": {"row": 0, "start": "2026-11-16T08:00:00", "end": "2026-11-16T13:00:00",
                            "ids": {"ShiftId": "S1"}},
                      "b": {"row": 1, "start": "2026-11-16T12:00:00", "end": "2026-11-16T16:00:00",
                            "ids": {"ShiftId": "S2"}}}]
    assert out.calculation_details["intervals_checked"] == 6
    assert out.criteria["allow_touching"] is True
    assert {"file_id": DATA_ID, "file": "staffing.xlsx", "sha256": "b" * 64, "table": "Shifts",
            "row": 0} in out.data_references


def test_touching_intervals(ctx):
    out = run(ctx, "interval_overlap", allow_touching=False, **OV)
    assert out.status == S.CONFIRMED
    assert [(p["a"]["row"], p["b"]["row"]) for p in out.evidence[0].values] == [(0, 1), (3, 4)]


def test_non_overlapping_contradicted(ctx):
    out = run(ctx, "interval_overlap", entities=["Bertil", "Cecilia"], **OV)
    assert out.status == S.CONTRADICTED
    assert out.calculation_details["intervals_checked"] == 3
    assert "3 valid intervals" in out.status_reason


def test_invalid_and_null_intervals_excluded(ctx):
    ctx.add_table(DATA_ID, "Bad", pl.DataFrame({
        "Employee": ["A", "A", "A", None],
        "Start": [dt(16, 8), dt(16, 20), None, dt(16, 8)],
        "End": [dt(16, 10), dt(16, 9), dt(16, 9), dt(16, 9)],
    }))
    out = run(ctx, "interval_overlap", location={"file": "staffing.xlsx", "table": "Bad"}, **OV)
    assert out.status == S.CONTRADICTED
    assert out.calculation_details["excluded_reversed_rows"] == 1
    assert out.calculation_details["excluded_null_rows"] == 2
    assert any("end before start" in lim for lim in out.limitations)
    rev = next(e for e in out.evidence if "end before start" in e.description).values
    assert rev[0]["row"] == 1


def test_many_pairs_capped_but_counted(ctx):
    n = 30  # 30 identical intervals in one group -> 435 overlapping pairs
    ctx.add_table(DATA_ID, "Many", pl.DataFrame({"Employee": ["A"] * n, "Start": [dt(16, 8)] * n,
                                                 "End": [dt(16, 9)] * n}))
    out = run(ctx, "interval_overlap", location={"file": "staffing.xlsx", "table": "Many"}, **OV)
    assert out.calculation_details["overlapping_pair_count"] == n * (n - 1) // 2
    shown = out.evidence[0].values
    assert len(shown) == 200 and (shown[0]["a"]["row"], shown[0]["b"]["row"]) == (0, 1)
    assert any("Only the first 200 of 435" in lim for lim in out.limitations)


def test_time_only_columns_not_verifiable(ctx):
    ctx.add_table(DATA_ID, "Times", pl.DataFrame({
        "Employee": ["A", "A"], "Start": [time(8), time(12)], "End": [time(13), time(16)]}))
    out = run(ctx, "interval_overlap", location={"file": "staffing.xlsx", "table": "Times"}, **OV)
    assert out.status == S.NOT_VERIFIABLE
    assert "times of day only" in out.status_reason
    assert "date" in out.additional_requirements[0]


def test_text_columns_not_parsed(ctx):
    ctx.add_table(DATA_ID, "Text", pl.DataFrame({
        "Employee": ["A"], "Start": ["2026-11-16 08:00"], "End": ["2026-11-16 09:00"]}))
    out = run(ctx, "interval_overlap", location={"file": "staffing.xlsx", "table": "Text"}, **OV)
    assert out.status == S.NOT_VERIFIABLE and "not parsed" in out.status_reason


# ---------------------------------------------------------------- duplicates / missing / outliers
def test_duplicates_confirmed_and_contradicted(ctx):
    out = run(ctx, "duplicate_records", location={"file": "staffing.xlsx", "table": "Hours"},
              key_columns=["Employee", "Hours"])
    assert out.status == S.CONFIRMED
    assert out.evidence[0].values == [{"key": {"Employee": "Anna", "Hours": 20.0}, "row_indices": [0, 1],
                                       "count": 2}]
    out = run(ctx, "duplicate_records", key_columns=["ShiftId"])
    assert out.status == S.CONTRADICTED
    out = run(ctx, "duplicate_records")  # whole row
    assert out.status == S.CONTRADICTED and out.parameters["key_columns"] == []


def test_missing_values(ctx):
    ctx.add_table(DATA_ID, "Gaps", pl.DataFrame({"A": [1.0, None, float("nan"), 4.0], "B": [1, 2, 3, 4]}))
    loc = {"file": "staffing.xlsx", "table": "Gaps", "column": "A"}
    out = run(ctx, "missing_values", location=loc)
    assert out.status == S.CONFIRMED
    assert out.calculation_details["missing_count"] == 1  # NaN is a value
    assert out.calculation_details["missing_fraction"] == 0.25
    assert out.parameters["column"] == "A" and out.calculation_details["parameter_sources"]["column"] == "location"
    assert run(ctx, "missing_values", location=loc, min_fraction=0.25).status == S.CONTRADICTED
    assert run(ctx, "missing_values", location={**loc, "column": "B"}).status == S.CONTRADICTED
    out = run(ctx, "missing_values", location=loc, min_fraction=float("nan"))
    assert out.status == S.NOT_VERIFIABLE and "finite number" in out.status_reason


def test_missing_values_empty_table_not_verifiable(ctx):
    ctx.add_table(DATA_ID, "Empty", pl.DataFrame({"A": pl.Series([], dtype=pl.Float64)}))
    out = run(ctx, "missing_values", location={"file": "staffing.xlsx", "table": "Empty", "column": "A"})
    assert out.status == S.NOT_VERIFIABLE


def test_outliers(ctx):
    ctx.add_table(DATA_ID, "Num", pl.DataFrame({"V": [10.0, 11, 12, 11, 10, 12, 11, 100], "W": [1.0] * 7 + [2.0],
                                                 "U": [1.0, 2, 3, 4, 5, 6, 7, 8]}))
    loc = {"file": "staffing.xlsx", "table": "Num"}
    out = run(ctx, "outlier_presence", location={**loc, "column": "V"}, method="iqr")
    assert out.status == S.CONFIRMED
    assert out.evidence[0].values["outlier_rows"] == [7]
    assert out.parameters["threshold"] == 1.5
    assert out.calculation_details["parameter_sources"]["threshold"] == "default"
    assert "not proof of error" in out.limitations[0]
    out = run(ctx, "outlier_presence", location={**loc, "column": "V"}, method="mad")
    assert out.status == S.CONFIRMED and out.parameters["threshold"] == 3.5
    assert run(ctx, "outlier_presence", location={**loc, "column": "U"}, method="iqr").status == S.CONTRADICTED
    out = run(ctx, "outlier_presence", location={**loc, "column": "W"}, method="mad")
    assert out.status == S.NOT_VERIFIABLE and "MAD" in out.status_reason


# ---------------------------------------------------------------- rule_check
def test_rule_check(ctx):
    max_hours = {"kind": "row", "condition": {"type": "compare", "op": "le",
                                              "left": {"type": "column", "name": "Hours"},
                                              "right": {"type": "literal", "value": 6}}}
    ctx.rules["rul_viol"] = make_rule("rul_viol", "Max 6h per shift", max_hours)
    loose = dict(max_hours, condition={**max_hours["condition"], "right": {"type": "literal", "value": 12}})
    ctx.rules["rul_ok"] = make_rule("rul_ok", "Max 12h per shift", loose)
    ctx.rules["rul_off"] = make_rule("rul_off", "Disabled", loose, enabled=False)
    ctx.rules["rul_bad"] = make_rule("rul_bad", "Bad table", loose, table_id="Missing")
    out = run(ctx, "rule_check", rule_id="rul_viol")
    assert out.status == S.CONFIRMED and out.tested_proposition == "Rule 'Max 6h per shift' is violated by the data"
    assert out.calculation_details["violation_count"] == 2
    assert run(ctx, "rule_check", rule_id="rul_ok").status == S.CONTRADICTED
    assert run(ctx, "rule_check", rule_id="rul_off").status == S.NOT_VERIFIABLE
    out = run(ctx, "rule_check", rule_id="rul_bad")
    assert out.status == S.NOT_VERIFIABLE and "table_not_found" in out.status_reason
    assert run(ctx, "rule_check", rule_id="rul_none").status == S.NOT_VERIFIABLE


def test_rule_id_from_location(ctx):
    ctx.rules["rul_viol"] = make_rule("rul_viol", "Max 6h", {
        "kind": "row", "condition": {"type": "compare", "op": "le", "left": {"type": "column", "name": "Hours"},
                                     "right": {"type": "literal", "value": 6}}})
    out = check_outcome(verify(make_finding(location={"rule_id": "rul_viol"}, suggested_method="rule_check"), ctx))
    assert out.status == S.CONFIRMED and out.calculation_details["parameter_sources"] == {"rule_id": "location"}


# ---------------------------------------------------------------- cell_value_check
WB_LOC = {"file": "schedule.xlsx", "sheet": "Personschema"}


@pytest.mark.parametrize("cell,op,expected,tol,status", [
    ("L2", "eq", 42, None, S.CONFIRMED),
    ("L2", "eq", 41, None, S.CONTRADICTED),
    ("L2", "eq", 41.5, 0.5, S.CONFIRMED),
    ("L2", "gt", 40, None, S.CONFIRMED),
    ("L2", "lt", 40, None, S.CONTRADICTED),
    ("L3", "eq", "text value", None, S.CONFIRMED),
    ("L3", "ne", "text value", None, S.CONTRADICTED),
    ("L4", "eq", True, None, S.CONFIRMED),
    ("L4", "eq", 1, None, S.NOT_VERIFIABLE),     # bool is not a number
    ("L3", "lt", "z", None, S.NOT_VERIFIABLE),   # ordering on text undefined
    ("L5", "le", 7.5, None, S.CONFIRMED),
])
def test_cell_value_check(ctx, cell, op, expected, tol, status):
    params = {"operator": op, "expected": expected}
    if tol is not None:
        params["tolerance"] = tol
    out = run(ctx, "cell_value_check", location={**WB_LOC, "cell": cell}, **params)
    assert out.status == status, out.status_reason
    assert any("cached value" in lim for lim in out.limitations)


def test_cell_value_formula_without_cache_not_verifiable(ctx):
    # openpyxl-written formulas have no cached value
    out = run(ctx, "cell_value_check", location={**WB_LOC, "cell": "G24"}, operator="eq", expected=39)
    assert out.status == S.NOT_VERIFIABLE and "no cached value" in out.status_reason
    assert any("not recalculated" in lim for lim in out.limitations)


def test_cell_value_unknown_sheet(ctx):
    out = run(ctx, "cell_value_check", location={"file": "schedule.xlsx", "sheet": "X", "cell": "A1"},
              operator="eq", expected=1)
    assert out.status == S.NOT_VERIFIABLE and out.status_reason.startswith("sheet_not_found")
    assert out.data_references == [{"file_id": WB_ID, "file": "schedule.xlsx", "sha256": ctx.xrays[WB_ID].sha256}]
