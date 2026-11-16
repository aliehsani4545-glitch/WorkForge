"""Security (strings are data only) and property-based tests."""

from __future__ import annotations

import time

import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from app.engines.rule_engine import validate_rule

from .helpers import cmp, col, lit, make_rule, row, run

EVIL = "__import__('os').system('x')"
DROP = "; DROP TABLE rules; --"


def test_malicious_column_names_and_literals_are_data(monkeypatch):
    import os

    called = []
    monkeypatch.setattr(os, "system", lambda *a: called.append(a) or 0)
    df = pl.DataFrame({EVIL: [EVIL, "safe"], DROP: [1, 2]})
    res = run(row(cmp("eq", col(EVIL), lit(EVIL))), df)
    assert [v.row_index for v in res.violations] == [1]
    assert res.violations[0].values == {EVIL: "safe"}
    res2 = run(row(cmp("ne", col(DROP), lit(DROP, "string"))), df)
    assert res2.status == "error" and res2.error["code"] == "invalid_rule"
    res3 = run(row(cmp("contains", col(EVIL), lit(DROP))), df)
    assert res3.violation_count == 2
    assert called == []


def test_pattern_like_column_names_are_not_patterns():
    # pl.col would treat these as regex / wildcard; the engine must not.
    df = pl.DataFrame({"^.*$": [1, 2], "*": [10, 20], "a": [100, 100]})
    assert [v.row_index for v in run(row(cmp("le", col("^.*$"), lit(1))), df).violations] == [1]
    res = run(row(cmp("le", col("*"), lit(10))), df)
    assert [v.row_index for v in res.violations] == [1]
    assert res.violations[0].values == {"*": 20}
    assert run({"kind": "unique", "columns": ["*"]}, df).status == "passed"
    assert validate_rule(make_rule(row(cmp("eq", col("^a$"), lit(1)))), df.schema) == ["Unknown column '^a$'."]


def test_literal_string_is_not_a_column_reference():
    df = pl.DataFrame({"a": ["b", "x"], "b": ["x", "x"]})
    # 'b' is a text value, not column b
    assert [v.row_index for v in run(row(cmp("eq", col("a"), lit("b"))), df).violations] == [1]


def test_catastrophic_regex_is_linear():
    df = pl.DataFrame({"s": ["a" * 200_000 + "!"] * 5})
    start = time.perf_counter()
    res = run(row(cmp("matches", col("s"), lit("(a+)+$"))), df)
    assert time.perf_counter() - start < 2.0
    assert res.status in ("passed", "violated")


@settings(deadline=None, max_examples=60)
@given(values=st.lists(st.one_of(st.none(), st.integers(-1000, 1000)), min_size=0, max_size=60),
       threshold=st.integers(-1100, 1100))
def test_partition_property(values, threshold):
    df = pl.DataFrame({"x": pl.Series(values, dtype=pl.Int64)})
    le = run(row(cmp("le", col("x"), lit(threshold))), df)
    gt = run(row(cmp("gt", col("x"), lit(threshold))), df)
    nulls = sum(v is None for v in values)
    non_null = len(values) - nulls
    assert (le.violation_count - nulls) + (gt.violation_count - nulls) == non_null
    null_idx = {i for i, v in enumerate(values) if v is None}
    assert null_idx <= {v.row_index for v in le.violations}
    assert null_idx <= {v.row_index for v in gt.violations}
