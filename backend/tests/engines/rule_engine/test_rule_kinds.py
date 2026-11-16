"""Aggregate, unique and reference rules; multi-rule evaluation."""

from __future__ import annotations

import polars as pl
import pytest

from app.engines.rule_engine import evaluate_rule, evaluate_rules

from .helpers import BINDING, cmp, col, lit, make_rule, row, run


@pytest.fixture()
def shifts() -> pl.DataFrame:
    return pl.DataFrame({
        "Employee": ["A", "A", "B", "B", "C", None],
        "Hours": [30.0, 15.0, 20.0, None, 50.0, 1.0],
        "Shift": ["Day", "Night", "Day", "Day", "Night", "Day"],
    })


def agg(**kw):
    return {"kind": "aggregate", **kw}


# ---------------------------------------------------------------- aggregate
def test_aggregate_per_group(shifts):
    res = run(agg(group_by=["Employee"], aggregate="sum", column="Hours", op="le", value=40), shifts)
    assert res.status == "violated"
    assert res.evaluated_count == 4  # A, B, C, null
    assert [v.group for v in res.violations] == [{"Employee": "A"}, {"Employee": "C"}]
    assert res.violations[0].row_index is None
    assert res.violations[0].values == {"Employee": "A", "sum(Hours)": 45.0}


def test_aggregate_global(shifts):
    res = run(agg(aggregate="sum", column="Hours", op="le", value=100), shifts)
    assert res.evaluated_count == 1
    assert res.violations[0].group == {} and res.violations[0].values == {"sum(Hours)": 116.0}


def test_aggregate_count_with_when(shifts):
    res = run(agg(when=cmp("eq", col("Shift"), lit("Day")), group_by=["Employee"], aggregate="count",
                  op="le", value=1), shifts)
    assert [v.group for v in res.violations] == [{"Employee": "B"}]
    assert res.violations[0].values == {"Employee": "B", "count": 2}


def test_aggregate_mean_min_max_distinct(shifts):
    assert run(agg(aggregate="mean", column="Hours", op="eq", value=23.2), shifts).status == "passed"
    assert run(agg(aggregate="min", column="Hours", op="ge", value=1), shifts).status == "passed"
    assert run(agg(aggregate="max", column="Hours", op="lt", value=50), shifts).status == "violated"
    assert run(agg(aggregate="distinct_count", column="Employee", op="eq", value=3), shifts).status == "passed"
    assert run(agg(aggregate="count", column="Hours", op="eq", value=5), shifts).status == "passed"


def test_aggregate_all_null_mean_is_violation_fail_closed():
    df = pl.DataFrame({"x": pl.Series([None, None], dtype=pl.Float64)})
    res = run(agg(aggregate="mean", column="x", op="le", value=1), df)
    assert res.status == "violated" and res.explanation.endswith("count as violations)")


# ---------------------------------------------------------------- unique
def test_unique_ignores_nulls():
    df = pl.DataFrame({"id": [1, 2, 1, None, None, 3]})
    res = run({"kind": "unique", "columns": ["id"]}, df)
    assert res.evaluated_count == 4
    assert [v.row_index for v in res.violations] == [0, 2]
    assert res.violations[0].values == {"id": 1}


def test_unique_nulls_equal_when_not_ignored():
    df = pl.DataFrame({"id": [1, 2, 1, None, None, 3]})
    res = run({"kind": "unique", "columns": ["id"], "ignore_nulls": False}, df)
    assert res.evaluated_count == 6
    assert [v.row_index for v in res.violations] == [0, 2, 3, 4]


def test_unique_multi_column():
    df = pl.DataFrame({"a": [1, 1, 1], "b": ["x", "y", "x"]})
    assert [v.row_index for v in run({"kind": "unique", "columns": ["a", "b"]}, df).violations] == [0, 2]


# ---------------------------------------------------------------- reference
REF = {"kind": "reference", "columns": ["Department"],
       "reference": {"file_id": "fil_a", "table_id": "sheet:Departments"}, "reference_columns": ["Name"]}


def test_reference_integrity_with_nulls():
    df = pl.DataFrame({"Department": ["Sales", "Ops", None, "HR", "Sales"]})
    ref = pl.DataFrame({"Name": ["Sales", "HR", None]})
    res = evaluate_rule(make_rule(REF), df, reference_df=ref)
    assert res.evaluated_count == 4
    assert [v.row_index for v in res.violations] == [1]
    assert res.violations[0].values == {"Department": "Ops"}


def test_reference_numeric_type_widening():
    df = pl.DataFrame({"Department": pl.Series([1, 2], dtype=pl.Int32)})
    ref = pl.DataFrame({"Name": pl.Series([1.0], dtype=pl.Float64)})
    assert [v.row_index for v in evaluate_rule(make_rule(REF), df, reference_df=ref).violations] == [1]


def test_reference_missing_table():
    res = evaluate_rule(make_rule(REF), pl.DataFrame({"Department": ["x"]}))
    assert res.status == "error" and res.error["code"] == "table_not_available"


# ---------------------------------------------------------------- result handling
def test_disabled_rule_skipped():
    res = evaluate_rule(make_rule(row(cmp("eq", col("x"), lit(1))), enabled=False), pl.DataFrame({"x": [2]}))
    assert res.status == "skipped" and res.violation_count == 0


def test_soft_penalty_and_hard_zero():
    df = pl.DataFrame({"x": [1, 2, 3]})
    body = row(cmp("eq", col("x"), lit(1)))
    soft = evaluate_rule(make_rule(body, constraint="soft", weight=2.5), df)
    hard = evaluate_rule(make_rule(body, constraint="hard", weight=2.5), df)
    assert soft.penalty == 5.0 and hard.penalty == 0.0


def test_max_violations_truncation():
    df = pl.DataFrame({"x": list(range(50))})
    res = run(row(cmp("lt", col("x"), lit(0))), df, max_violations=10)
    assert res.violation_count == 50 and len(res.violations) == 10 and res.violations_truncated
    full = run(row(cmp("lt", col("x"), lit(0))), df)
    assert not full.violations_truncated and len(full.violations) == 50


def test_passed_status():
    res = run(row(cmp("ge", col("x"), lit(0))), pl.DataFrame({"x": [1, 2]}))
    assert res.status == "passed" and res.evaluated_count == 2 and res.violations == []


def test_runtime_failure_becomes_error_result(monkeypatch):
    from app.engines.rule_engine import evaluator

    real = evaluator._execute

    def boom(body, compiled, frame, *a, **k):
        if frame.height > 0:  # let the empty-frame dry run in validate_rule pass
            raise pl.exceptions.ComputeError("kaboom")
        return real(body, compiled, frame, *a, **k)

    monkeypatch.setattr(evaluator, "_execute", boom)
    res = run(row(cmp("ge", col("x"), lit(0))), pl.DataFrame({"x": [1]}))
    assert res.status == "error"
    assert res.error == {"code": "evaluation_failed", "message": "The rule could not be evaluated: kaboom"}


def test_narrow_integer_arithmetic_does_not_wrap():
    df = pl.DataFrame({"a": pl.Series([120], dtype=pl.Int8),
                       "u": pl.Series([1], dtype=pl.UInt32), "v": pl.Series([2], dtype=pl.UInt32)})
    from .helpers import arith
    assert run(row(cmp("le", arith("+", col("a"), col("a")), lit(200))), df).status == "violated"
    assert run(row(cmp("ge", arith("-", col("u"), col("v")), lit(0))), df).status == "violated"


def test_categorical_columns():
    df = pl.DataFrame({"c": pl.Series(["x", "y"], dtype=pl.Categorical)})
    assert [v.row_index for v in run(row(cmp("eq", col("c"), lit("x"))), df).violations] == [1]
    assert [v.row_index for v in run(row(cmp("in", col("c"), lit(["y"]))), df).violations] == [0]
    body = {**REF, "columns": ["c"]}
    res = evaluate_rule(make_rule(body), df, reference_df=pl.DataFrame({"Name": ["x"]}))
    assert [v.row_index for v in res.violations] == [1]


def test_cancel_check_propagates():
    class Cancelled(Exception):
        pass

    def cancel():
        raise Cancelled()

    with pytest.raises(Cancelled):
        run(row(cmp("ge", col("x"), lit(0))), pl.DataFrame({"x": [1]}), cancel_check=cancel)


def test_evaluate_rules_ordering_and_missing_table():
    df = pl.DataFrame({"x": [1]})
    r1 = make_rule(row(cmp("eq", col("x"), lit(1))), name="b", priority=5)
    r2 = make_rule(row(cmp("eq", col("x"), lit(1))), name="a", priority=5)
    r3 = make_rule(row(cmp("eq", col("x"), lit(1))), name="z", priority=1)
    r4 = make_rule(row(cmp("eq", col("x"), lit(1))), name="c", priority=0,
                   binding={"file_id": "fil_other", "table_id": "data"})
    results = evaluate_rules([r1, r2, r3, r4], {(BINDING["file_id"], BINDING["table_id"]): df})
    assert [r.rule_name for r in results] == ["c", "z", "a", "b"]
    assert results[0].status == "error" and results[0].error["code"] == "table_not_available"
    assert all(r.status == "passed" for r in results[1:])


def test_evaluate_rules_reference_lookup():
    df = pl.DataFrame({"Department": ["Sales", "Ops"]})
    ref = pl.DataFrame({"Name": ["Sales"]})
    results = evaluate_rules([make_rule(REF)], {("fil_a", "data"): df, ("fil_a", "sheet:Departments"): ref})
    assert results[0].violation_count == 1
