"""Null fail-closed semantics and static validation."""

from __future__ import annotations

from datetime import date

import polars as pl

from app.engines.rule_engine import NULL_SUFFIX, validate_rule

from .helpers import arith, cmp, col, fn, lit, logic, make_rule, row, run

SCHEMA = {"name": pl.String, "n": pl.Int64, "d": pl.Date, "b": pl.Boolean, "t": pl.Time}


def errors(body, schema=SCHEMA, ref=None):
    return validate_rule(make_rule(body), schema, ref)


# ---------------------------------------------------------------- nulls
def test_null_condition_counts_as_violation_with_suffix():
    df = pl.DataFrame({"x": [1, None, 50]})
    res = run(row(cmp("le", col("x"), lit(10))), df)
    assert res.status == "violated"
    assert [v.row_index for v in res.violations] == [1, 2]
    assert res.explanation == "x must be ≤ 10." + NULL_SUFFIX


def test_no_suffix_when_violations_are_not_null_caused():
    df = pl.DataFrame({"x": [1, None, 50]})
    res = run(row(cmp("le", fn("coalesce", col("x"), lit(0)), lit(10))), df)
    assert [v.row_index for v in res.violations] == [2]
    assert res.explanation == "coalesce(x, 0) must be ≤ 10."


def test_when_null_excludes_row():
    df = pl.DataFrame({"g": ["a", None, "b"], "x": [100, 100, 100]})
    res = run(row(cmp("le", col("x"), lit(10)), when=cmp("ne", col("g"), lit("b"))), df)
    assert res.evaluated_count == 1  # row 1 (null when) and row 2 (false when) excluded
    assert [v.row_index for v in res.violations] == [0]


def test_kleene_or_with_null_can_pass():
    df = pl.DataFrame({"x": [None], "y": [1]})
    assert run(row(logic("or", cmp("gt", col("x"), lit(0)), cmp("eq", col("y"), lit(1)))), df).status == "passed"
    assert run(row(logic("and", cmp("gt", col("x"), lit(0)), cmp("eq", col("y"), lit(1)))), df).status == "violated"


def test_violation_values_json_safe():
    df = pl.DataFrame({"d": [date(2026, 1, 2)], "x": [float("nan")]})
    res = run(row(logic("and", cmp("lt", col("d"), lit("2026-01-01")), cmp("is_null", col("x")))), df)
    assert res.violations[0].values == {"d": "2026-01-02", "x": None}


# ---------------------------------------------------------------- validation
def test_valid_rule_has_no_errors():
    assert errors(row(cmp("eq", col("name"), lit("x")))) == []


def test_unknown_column():
    errs = errors(row(cmp("eq", col("nope"), lit(1))))
    assert errs == ["Unknown column 'nope'."]


def test_numeric_comparison_on_string_column():
    errs = errors(row(cmp("lt", col("name"), lit(5))))
    assert len(errs) == 1 and "Type mismatch" in errs[0]


def test_unparseable_date_literal():
    errs = errors(row(cmp("eq", col("d"), lit("2026-13-45"))))
    assert errs and "not a valid date" in errs[0]


def test_explicit_value_type_mismatch():
    assert errors(row(cmp("eq", col("d"), lit("x", "string"))))
    assert errors(row(cmp("eq", col("n"), lit("abc", "number"))))
    assert errors(row(cmp("eq", col("n"), lit("12")))) == []  # auto parses numeric text


def test_missing_right_and_between_upper():
    assert "needs a value" in errors(row(cmp("eq", col("n"))))[0]
    assert "upper bound" in errors(row(cmp("between", col("n"), lit(1))))[0]
    assert errors(row(cmp("is_null", col("n"), lit(1))))


def test_in_requires_list():
    assert "list" in errors(row(cmp("in", col("n"), lit(1))))[0]
    assert "list" in errors(row(cmp("eq", col("n"), lit([1, 2]))))[0]


def test_function_arity_and_types():
    assert "takes 2 argument" in errors(row(cmp("eq", fn("hours_between", col("t")), lit(1))))[0]
    assert "expects" in errors(row(cmp("eq", fn("length", col("n")), lit(1))))[0]
    assert "expects" in errors(row(cmp("eq", fn("year", col("name")), lit(1))))[0]
    assert errors(row(cmp("eq", fn("round", col("n"), lit(99)), lit(1))))
    assert errors(row(cmp("eq", fn("hours_between", col("t"), col("d")), lit(1))))


def test_arithmetic_on_strings_rejected():
    assert "numbers only" in errors(row(cmp("eq", arith("+", col("name"), lit(1)), lit(1))))[0]


def test_condition_must_be_boolean():
    assert "true/false" in errors(row(col("n")))[0]
    assert errors(row(logic("and", col("n"), col("b"))))


def test_ordering_on_boolean_rejected():
    assert errors(row(cmp("lt", col("b"), lit(True))))


def test_regex_compile_check():
    errs = errors(row(cmp("matches", col("name"), lit("(unclosed"))))
    assert errs and errs[0].startswith("Invalid regular expression")
    assert errors(row(cmp("matches", col("n"), lit("x"))))
    assert errors(row(cmp("matches", col("name"), col("name"))))


def test_aggregate_validation():
    assert "needs a column" in errors({"kind": "aggregate", "aggregate": "sum", "op": "le", "value": 1})[0]
    assert errors({"kind": "aggregate", "aggregate": "count", "op": "le", "value": 1}) == []
    assert "number column" in errors({"kind": "aggregate", "aggregate": "sum", "column": "name",
                                      "op": "le", "value": 1})[0]
    assert errors({"kind": "aggregate", "group_by": ["zz"], "aggregate": "count", "op": "le", "value": 1})


def test_unique_and_reference_validation():
    assert errors({"kind": "unique", "columns": ["zz"]})
    ref = {"kind": "reference", "columns": ["name"], "reference": {"file_id": "f", "table_id": "t"},
           "reference_columns": ["Name"]}
    assert errors(ref) == []  # reference side unknown -> not checked
    assert errors(ref, ref={"Name": pl.String}) == []
    assert "Unknown column" in errors(ref, ref={"Other": pl.String})[0]
    assert "Type mismatch" in errors(ref, ref={"Name": pl.Int64})[0]


def test_oversized_integer_literals_do_not_raise():
    assert errors(row(cmp("eq", col("n"), lit(10**30)))) == []
    assert errors(row(cmp("in", col("n"), lit([10**30, 1])))) == []
    df = pl.DataFrame({"n": [1]})
    assert run(row(cmp("lt", col("n"), lit(10**30))), df).status == "passed"


def test_invalid_rule_returns_error_result_not_exception():
    df = pl.DataFrame({"x": [1]})
    res = run(row(cmp("eq", col("missing"), lit(1))), df)
    assert res.status == "error"
    assert res.error == {"code": "invalid_rule", "message": "Unknown column 'missing'."}
    assert res.violation_count == 0
