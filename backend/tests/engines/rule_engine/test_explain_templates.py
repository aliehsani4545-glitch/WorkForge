"""Explanations (exact strings) and templates."""

from __future__ import annotations

from datetime import date, datetime

import polars as pl

from app.engines.rule_engine import TEMPLATES, evaluate_rule, explain_rule, validate_rule
from app.models.rules import RuleCreate

from .helpers import arith, cmp, col, fn, lit, logic, make_rule, row


def ex(body):
    return explain_rule(make_rule(body))


def test_row_with_when():
    body = row(cmp("le", fn("hours_between", col("Start"), col("End")), lit(12)),
               when=cmp("eq", col("Shift"), lit("Night")))
    assert ex(body) == "For rows where Shift = 'Night': hours_between(Start, End) must be ≤ 12."


def test_row_variants():
    assert ex(row(cmp("between", col("Hours"), lit(0), lit(24)))) == "Hours must be between 0 and 24."
    assert ex(row(cmp("in", col("S"), lit(["a", "b"]), case_sensitive=False))) == \
        "S must be one of ('a', 'b') (case-insensitive)."
    assert ex(row(cmp("not_null", col("Employee ID")))) == "Employee ID must not be empty."
    assert ex(row(cmp("ne", col("x"), lit("it's")))) == "x must not equal 'it\\'s'."
    assert ex(row(logic("or", cmp("gt", col("a"), lit(1.5)), cmp("is_null", col("b"))))) == \
        "(a > 1.5) or (b is empty) must be true."
    assert ex(row(cmp("eq", arith("*", arith("+", col("a"), col("b")), lit(2)), lit(10)))) == \
        "(a + b) * 2 must equal 10."
    assert ex(row(cmp("matches", col("e"), lit("^x$")))) == "e must match pattern '^x$'."


def test_aggregate():
    base = {"kind": "aggregate", "aggregate": "sum", "column": "Hours", "op": "le", "value": 40.0}
    assert ex({**base, "group_by": ["Employee"]}) == "Per Employee: sum of Hours must be ≤ 40."
    assert ex(base) == "Sum of Hours must be ≤ 40."
    assert ex({**base, "group_by": ["Employee"], "when": cmp("eq", col("Shift"), lit("Night"))}) == \
        "For rows where Shift = 'Night', per Employee: sum of Hours must be ≤ 40."
    assert ex({"kind": "aggregate", "aggregate": "count", "group_by": ["E", "W"], "op": "lt", "value": 5}) == \
        "Per E, W: number of rows must be < 5."


def test_unique():
    assert ex({"kind": "unique", "columns": ["Employee ID"]}) == "Employee ID must be unique (nulls ignored)."
    assert ex({"kind": "unique", "columns": ["a", "b"], "ignore_nulls": False}) == \
        "The combination of a, b must be unique (nulls count as equal values)."


def test_reference():
    body = {"kind": "reference", "columns": ["Department"],
            "reference": {"file_id": "f", "table_id": "sheet:Departments"}, "reference_columns": ["Name"]}
    assert ex(body) == "Every non-null Department must exist in Departments.Name."


def test_explain_deterministic():
    body = row(cmp("le", col("x"), lit(1)))
    assert ex(body) == ex(body)


# ---------------------------------------------------------------- templates
SAMPLE = pl.DataFrame({
    "Employee ID": ["E1", "E2", "E2", None],
    "Employee": ["A", "A", "B", "B"],
    "Department": ["Sales", "Ops", None, "Sales"],
    "Email": ["a@x.com", "bad", "c@y.org", "d@z.se"],
    "Status": ["active", "Terminated", "Gone", "On leave"],
    "Hours": [20.0, 22.0, 12.0, -1.0],
    "Start Date": [date(2026, 1, 1), date(2026, 1, 5), date(2026, 1, 9), date(2026, 1, 9)],
    "End Date": [date(2026, 1, 2), date(2026, 1, 4), date(2026, 1, 9), date(2026, 1, 10)],
    "Shift Start": [datetime(2026, 1, 1, 8)] * 4,
    "Shift End": [datetime(2026, 1, 1, 16), datetime(2026, 1, 1, 22), datetime(2026, 1, 1, 9),
                  datetime(2026, 1, 1, 20)],
})
DEPTS = pl.DataFrame({"Name": ["Sales", "HR"]})

EXPECTED_BAD = {
    "not_null": [3], "numeric_range": [3], "allowed_values": [2], "regex_format": [1],
    "unique_key": [1, 2], "reference_integrity": [1], "date_order": [1], "max_duration_hours": [1],
}


def test_required_templates_present():
    ids = {t.template_id for t in TEMPLATES}
    assert {"not_null", "numeric_range", "allowed_values", "regex_format", "unique_key", "reference_integrity",
            "max_per_group", "max_rows_per_group", "date_order", "max_duration_hours"} <= ids


def test_templates_validate_and_evaluate():
    for t in TEMPLATES:
        RuleCreate.model_validate(t.example.model_dump())
        assert t.parameters_schema["type"] == "object"
        ref_cols = DEPTS.schema if t.example.body.kind == "reference" else None
        assert validate_rule(t.example, SAMPLE.schema, ref_cols) == [], t.template_id
        rule = make_rule(t.example.model_dump()["body"], **{k: v for k, v in t.example.model_dump().items()
                                                            if k not in ("body",)})
        res = evaluate_rule(rule, SAMPLE, reference_df=DEPTS if ref_cols else None)
        assert res.status in ("passed", "violated"), (t.template_id, res.error)
        if t.template_id in EXPECTED_BAD:
            assert [v.row_index for v in res.violations] == EXPECTED_BAD[t.template_id], t.template_id
    by_id = {t.template_id: t for t in TEMPLATES}
    group = evaluate_rule(make_rule(by_id["max_per_group"].example.body.model_dump()), SAMPLE)
    assert [v.group for v in group.violations] == [{"Employee": "A"}]
    rows = evaluate_rule(make_rule(by_id["max_rows_per_group"].example.body.model_dump()), SAMPLE)
    assert rows.status == "passed"
