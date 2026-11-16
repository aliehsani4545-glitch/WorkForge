"""Value kinds: the coarse type system the rule compiler checks against.

Every Polars dtype is classified into one *kind*:

==========  =====================================================
kind        Polars dtypes
==========  =====================================================
numeric     all integer and float types, Decimal
string      String, Categorical, Enum (cast to String when used)
boolean     Boolean
date        Date
datetime    Datetime (any unit, with or without time zone)
time        Time
duration    Duration
null        Null (a column with no values: compatible with all)
other       List, Struct, Binary, Object, ... (only null checks)
unknown     internal: produced after a compile error so one bad
            sub-expression does not cascade into many errors
==========  =====================================================
"""

from __future__ import annotations

import polars as pl

NUMERIC = "numeric"
STRING = "string"
BOOLEAN = "boolean"
DATE = "date"
DATETIME = "datetime"
TIME = "time"
DURATION = "duration"
NULL = "null"
OTHER = "other"
UNKNOWN = "unknown"

#: kinds that support <, <=, >, >= and between
ORDERED_KINDS = frozenset({NUMERIC, STRING, DATE, DATETIME, TIME, DURATION})
#: kinds that never produce a type error (they adapt to their counterpart)
WILDCARD_KINDS = frozenset({NULL, UNKNOWN})


def kind_of(dtype: pl.DataType | type[pl.DataType]) -> str:
    """Classify a Polars dtype (instance or class) into a kind."""
    if dtype == pl.Boolean:
        return BOOLEAN
    if dtype == pl.Null:
        return NULL
    if dtype.is_numeric():
        return NUMERIC
    if dtype == pl.String or dtype == pl.Categorical or isinstance(dtype, pl.Enum) or dtype == pl.Enum:
        return STRING
    if dtype == pl.Date:
        return DATE
    if dtype == pl.Datetime:
        return DATETIME
    if dtype == pl.Time:
        return TIME
    if dtype == pl.Duration:
        return DURATION
    return OTHER


def time_zone_of(dtype: pl.DataType | None) -> str | None:
    """Time zone of a Datetime dtype instance (None for naive or non-datetime)."""
    if dtype is not None and isinstance(dtype, pl.Datetime):
        return dtype.time_zone
    return None


def compatible(a: str, b: str) -> bool:
    """Can values of kind ``a`` be compared with values of kind ``b``?

    Equal kinds are compatible; null/unknown are compatible with everything;
    date and datetime are compatible (the date side is promoted to midnight).
    """
    if a in WILDCARD_KINDS or b in WILDCARD_KINDS or a == b:
        return True
    return {a, b} == {DATE, DATETIME}
