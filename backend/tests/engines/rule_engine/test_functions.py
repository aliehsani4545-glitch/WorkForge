"""Every whitelisted function."""

from __future__ import annotations

from datetime import date, datetime, time

import polars as pl
import pytest

from .helpers import bad_rows, cmp, col, fn, lit, row


@pytest.fixture()
def df() -> pl.DataFrame:
    return pl.DataFrame({
        "n": [-3.0, 2.0],
        "x": [1.236, 2.0],
        "s": ["  Ab ", "cd"],
        "d": [date(2026, 11, 16), date(2026, 11, 22)],  # Monday, Sunday
        "t": [datetime(2026, 3, 4, 7, 30), datetime(2027, 5, 6, 23, 15)],
        "tm": [time(22, 0), time(8, 0)],
        "tm2": [time(6, 0), time(17, 30)],
        "a": [None, "x"],
        "b": ["fallback", "y"],
        "ds": ["2026-11-16", "not a date"],
    })


def ok(df, condition):
    """Indices of rows *passing* the condition."""
    bad = set(bad_rows(row(condition), df))
    return [i for i in range(df.height) if i not in bad]


def test_abs(df):
    assert ok(df, cmp("eq", fn("abs", col("n")), lit(3))) == [0]


def test_round(df):
    assert ok(df, cmp("eq", fn("round", col("x"), lit(2)), lit(1.24))) == [0]
    assert ok(df, cmp("eq", fn("round", col("x")), lit(1))) == [0]


def test_string_functions(df):
    assert ok(df, cmp("eq", fn("length", col("s")), lit(5))) == [0]
    assert ok(df, cmp("eq", fn("lower", col("s")), lit("  ab "))) == [0]
    assert ok(df, cmp("eq", fn("upper", col("s")), lit("CD"))) == [1]
    assert ok(df, cmp("eq", fn("trim", col("s")), lit("Ab"))) == [0]


def test_date_parts(df):
    assert ok(df, cmp("eq", fn("year", col("t")), lit(2027))) == [1]
    assert ok(df, cmp("eq", fn("month", col("d")), lit(11))) == [0, 1]
    assert ok(df, cmp("eq", fn("day", col("d")), lit(22))) == [1]
    assert ok(df, cmp("eq", fn("hour", col("t")), lit(7))) == [0]
    assert ok(df, cmp("eq", fn("minute", col("tm2")), lit(30))) == [1]


def test_weekday_iso(df):
    assert ok(df, cmp("eq", fn("weekday", col("d")), lit(1))) == [0]  # Monday = 1
    assert ok(df, cmp("eq", fn("weekday", col("d")), lit(7))) == [1]  # Sunday = 7


def test_date_function(df):
    assert ok(df, cmp("eq", fn("date", col("t")), lit("2026-03-04"))) == [0]
    assert ok(df, cmp("eq", fn("date", col("ds")), lit("2026-11-16", "date"))) == [0]


def test_days_between(df):
    frame = pl.DataFrame({"a": [date(2026, 1, 1)], "b": [date(2026, 1, 31)]})
    assert ok(frame, cmp("eq", fn("days_between", col("a"), col("b")), lit(30))) == [0]
    frame2 = pl.DataFrame({"a": [datetime(2026, 1, 1)], "b": [datetime(2026, 1, 2, 12)]})
    assert ok(frame2, cmp("eq", fn("days_between", col("a"), col("b")), lit(1.5))) == [0]


def test_hours_between_datetimes_fractional():
    frame = pl.DataFrame({"a": [datetime(2026, 1, 1, 8)], "b": [datetime(2026, 1, 1, 17, 30)]})
    assert ok(frame, cmp("eq", fn("hours_between", col("a"), col("b")), lit(9.5))) == [0]


def test_hours_between_time_overnight(df):
    # 22:00 -> 06:00 is 8 hours overnight; 08:00 -> 17:30 is 9.5 hours
    assert ok(df, cmp("eq", fn("hours_between", col("tm"), col("tm2")), lit(8))) == [0]
    assert ok(df, cmp("eq", fn("hours_between", col("tm"), col("tm2")), lit(9.5))) == [1]


def test_hours_between_time_literal(df):
    assert ok(df, cmp("eq", fn("hours_between", col("tm"), lit("23:00")), lit(1))) == [0]


def test_coalesce(df):
    assert ok(df, cmp("eq", fn("coalesce", col("a"), col("b")), lit("fallback"))) == [0]
    assert ok(df, cmp("eq", fn("coalesce", col("a"), lit("z")), lit("z"))) == [0]
