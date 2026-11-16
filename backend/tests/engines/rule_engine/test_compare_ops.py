"""Comparison, logical and arithmetic operators."""

from __future__ import annotations

from datetime import date, datetime

import polars as pl
import pytest

from .helpers import arith, bad_rows, cmp, col, lit, logic, row, run


@pytest.fixture()
def df() -> pl.DataFrame:
    return pl.DataFrame({
        "n": [1, 5, 10, 15],
        "f": [0.5, 2.5, 3.5, 10.0],
        "s": ["apple", "Banana", "cherry", "date"],
        "b": [True, False, True, False],
        "d": [date(2026, 1, 1), date(2026, 1, 5), date(2026, 2, 1), date(2026, 3, 1)],
    })


@pytest.mark.parametrize(("op", "value", "expected_bad"), [
    ("eq", 5, [0, 2, 3]),
    ("ne", 5, [1]),
    ("lt", 10, [2, 3]),
    ("le", 10, [3]),
    ("gt", 5, [0, 1]),
    ("ge", 5, [0]),
])
def test_ordering_ops(df, op, value, expected_bad):
    assert bad_rows(row(cmp(op, col("n"), lit(value))), df) == expected_bad


def test_literal_on_left_adopts_column_kind(df):
    # '2026-01-05' <= d  (literal on the left, parsed as a date)
    assert bad_rows(row(cmp("le", lit("2026-01-05"), col("d"))), df) == [0]


def test_between_inclusive(df):
    assert bad_rows(row(cmp("between", col("n"), lit(5), lit(10))), df) == [0, 3]


def test_between_dates_auto_parse(df):
    assert bad_rows(row(cmp("between", col("d"), lit("2026-01-02"), lit("2026-02-01"))), df) == [0, 3]


def test_in_and_not_in(df):
    assert bad_rows(row(cmp("in", col("s"), lit(["apple", "date"]))), df) == [1, 2]
    assert bad_rows(row(cmp("not_in", col("s"), lit(["apple", "date"]))), df) == [0, 3]
    assert bad_rows(row(cmp("in", col("n"), lit([1, 15]))), df) == [1, 2]
    assert bad_rows(row(cmp("in", col("n"), lit([1.0, 5.5]))), df) == [1, 2, 3]


def test_in_case_insensitive(df):
    assert bad_rows(row(cmp("in", col("s"), lit(["banana"]))), df) == [0, 1, 2, 3]
    assert bad_rows(row(cmp("in", col("s"), lit(["banana"]), case_sensitive=False)), df) == [0, 2, 3]


def test_in_ignores_null_entries(df):
    assert bad_rows(row(cmp("in", col("n"), lit([1, None]))), df) == [1, 2, 3]


def test_in_dates(df):
    assert bad_rows(row(cmp("in", col("d"), lit(["2026-01-01", "2026-03-01"]))), df) == [1, 2]


def test_eq_case_insensitive(df):
    assert bad_rows(row(cmp("eq", col("s"), lit("BANANA"))), df) == [0, 1, 2, 3]
    assert bad_rows(row(cmp("eq", col("s"), lit("BANANA"), case_sensitive=False)), df) == [0, 2, 3]


def test_regex_matches_and_case_insensitive(df):
    assert bad_rows(row(cmp("matches", col("s"), lit("^[a-c]"))), df) == [1, 3]
    assert bad_rows(row(cmp("matches", col("s"), lit("^[a-c]"), case_sensitive=False)), df) == [3]


def test_contains_is_literal_not_regex():
    df = pl.DataFrame({"s": ["a.b", "axb"]})
    assert bad_rows(row(cmp("contains", col("s"), lit("."))), df) == [1]


def test_starts_ends_with(df):
    assert bad_rows(row(cmp("starts_with", col("s"), lit("b"))), df) == [0, 1, 2, 3]
    assert bad_rows(row(cmp("starts_with", col("s"), lit("b"), case_sensitive=False)), df) == [0, 2, 3]
    assert bad_rows(row(cmp("ends_with", col("s"), lit("e"))), df) == [1, 2]
    assert bad_rows(row(cmp("contains", col("s"), lit("AN"), case_sensitive=False)), df) == [0, 2, 3]


def test_is_null_not_null():
    df = pl.DataFrame({"x": [1, None, 3]})
    assert bad_rows(row(cmp("is_null", col("x"))), df) == [0, 2]
    assert bad_rows(row(cmp("not_null", col("x"))), df) == [1]


def test_boolean_column_and_literal(df):
    assert bad_rows(row(cmp("eq", col("b"), lit(True))), df) == [1, 3]
    assert bad_rows(row(cmp("eq", col("b"), lit("true"))), df) == [1, 3]
    assert bad_rows(row(col("b")), df) == [1, 3]


def test_logical_and_or_not(df):
    gt1 = cmp("gt", col("n"), lit(1))
    lt15 = cmp("lt", col("n"), lit(15))
    assert bad_rows(row(logic("and", gt1, lt15)), df) == [0, 3]
    assert bad_rows(row(logic("or", cmp("eq", col("n"), lit(1)), cmp("eq", col("n"), lit(15)))), df) == [1, 2]
    assert bad_rows(row(logic("not", gt1)), df) == [1, 2, 3]


def test_arithmetic(df):
    assert bad_rows(row(cmp("le", arith("+", col("n"), col("f")), lit(10))), df) == [2, 3]
    assert bad_rows(row(cmp("eq", arith("-", col("n"), lit(1)), lit(0))), df) == [1, 2, 3]
    assert bad_rows(row(cmp("ge", arith("*", col("n"), lit(2)), lit(20))), df) == [0, 1]
    assert bad_rows(row(cmp("eq", arith("/", col("n"), lit(5)), lit(2))), df) == [0, 1, 3]


def test_division_by_zero_is_null_and_violates():
    df = pl.DataFrame({"a": [10, 10, 0], "b": [2, 0, 0]})
    res = run(row(cmp("le", arith("/", col("a"), col("b")), lit(100))), df)
    assert [v.row_index for v in res.violations] == [1, 2]
    assert res.explanation.endswith("count as violations)")


def test_datetime_literal_against_tz_aware_column():
    df = pl.DataFrame({"t": [datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 12)]}).with_columns(
        pl.col("t").dt.replace_time_zone("Europe/Stockholm"))
    assert bad_rows(row(cmp("lt", col("t"), lit("2026-01-01 10:00"))), df) == [1]


def test_date_vs_datetime_comparison():
    df = pl.DataFrame({"d": [date(2026, 1, 1), date(2026, 1, 3)],
                       "t": [datetime(2026, 1, 2, 9), datetime(2026, 1, 2, 9)]})
    assert bad_rows(row(cmp("le", col("d"), col("t"))), df) == [1]
