"""Shared column profiling, type inference and duplicate detection.

Two profilers produce the same :class:`ProfileResult`:

* :func:`profile_python_rows` works on rows of plain Python values (Excel cells,
  JSON records). Types are inferred per *value* from its Python type, so a
  column can legitimately be ``mixed``.
* :func:`profile_frame` works on a Polars ``DataFrame`` (CSV/TSV, Parquet).
  Types come from the column dtype, so a column is never ``mixed``.

Shared definitions (exact, no sampling):

* **null**: ``None`` (Polars null). NaN/inf floats are *not* null: they count as
  ``float`` values in ``type_counts``/``non_null_count`` and are rendered as
  ``null`` in previews/samples (JSON has no NaN). A ``non_finite_values``
  diagnostic reports how many there are.
* **empty row**: every value is null (and, for Excel, no cell holds a formula).
  Empty rows are counted in ``empty_row_count`` and excluded from ``row_count``,
  column statistics, duplicates and the preview.
* **duplicate row**: a non-empty data row equal, value by value, to an earlier
  non-empty data row. ``duplicate_row_count = rows - distinct rows``. Equality is
  type-aware: ``1``, ``1.0`` and ``True`` are different values (plain Python
  tuple equality would merge them).
* **distinct_count**: exact number of distinct non-null values (type-aware).

Memory: the Python profiler keeps one hash key per distinct value per column
and one per distinct row, i.e. O(distinct) memory.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import polars as pl

from app.models.files import ColumnProfile, Diagnostic, DiagnosticLevel, InferredType

from .jsonsafe import to_json_safe

SAMPLE_SIZE = 5
CANCEL_EVERY_ROWS = 5000

_NUMERIC_TEXT = re.compile(r"^\s*[+-]?(\d+([.,]\d+)?|[.,]\d+)([eE][+-]?\d+)?\s*$")


@dataclass
class ProfileResult:
    """Profiling output for one table region."""

    columns: list[ColumnProfile]
    row_count: int
    empty_row_count: int
    duplicate_row_count: int
    preview: list[list[Any]]
    preview_truncated: bool
    formula_cells: int = 0
    literal_cells: int = 0
    diagnostics: list[Diagnostic] = field(default_factory=list)


# ---------------------------------------------------------------- typing
def python_value_type(value: Any) -> InferredType:
    """Classify a non-null Python value. ``bool`` is checked before ``int`` and
    ``datetime`` before ``date`` because of subclassing."""
    if isinstance(value, bool):
        return InferredType.boolean
    if isinstance(value, int):
        return InferredType.integer
    if isinstance(value, (float, Decimal)):
        return InferredType.float
    if isinstance(value, datetime):
        return InferredType.datetime
    if isinstance(value, date):
        return InferredType.date
    if isinstance(value, time):
        return InferredType.time
    if isinstance(value, timedelta):
        return InferredType.duration
    return InferredType.string


def combine_types(observed: Iterable[str]) -> InferredType:
    """Reduce the set of observed value types to one :class:`InferredType`.

    No types -> ``empty``; a single type -> that type; exactly
    ``{integer, float}`` -> ``float`` (numeric widening); anything else ->
    ``mixed``.
    """
    kinds = set(observed)
    if not kinds:
        return InferredType.empty
    if len(kinds) == 1:
        return InferredType(next(iter(kinds)))
    if kinds == {InferredType.integer.value, InferredType.float.value}:
        return InferredType.float
    return InferredType.mixed


def value_key(value: Any) -> Any:
    """Hashable, type-aware identity key for distinct/duplicate computations."""
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value):
            return ("float", "nan")
        return ("float", value)
    if isinstance(value, (dict, list, tuple)):
        return ("json", json.dumps(to_json_safe(value), sort_keys=True))
    try:
        hash(value)
    except TypeError:
        return ("repr", type(value).__name__, repr(value))
    return (type(value).__name__, value)


def looks_numeric(text: str) -> bool:
    """True if ``text`` is a plain number (``12``, ``-1.5``, ``1,5``, ``2e3``)."""
    return bool(_NUMERIC_TEXT.match(text))


def _is_non_finite(value: Any) -> bool:
    return isinstance(value, float) and not math.isfinite(value)


# ---------------------------------------------------------------- python rows
def profile_python_rows(
    names: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    formulas: Iterable[Sequence[bool]] | None = None,
    preview_rows: int = 200,
    cancel_check: Callable[[], None] | None = None,
    location: dict[str, Any] | None = None,
    check_numeric_text: bool = False,
) -> ProfileResult:
    """Profile rows of Python values. Each row is padded/truncated to ``len(names)``.

    ``formulas`` (Excel only) yields a parallel boolean row per data row telling
    which cells hold formulas. ``check_numeric_text`` enables the
    ``numeric_text`` diagnostic (columns where >50% of strings parse as numbers).
    """
    n = len(names)
    type_counts: list[dict[str, int]] = [{} for _ in range(n)]
    null_counts = [0] * n
    distinct: list[set[Any]] = [set() for _ in range(n)]
    samples: list[list[Any]] = [[] for _ in range(n)]
    sample_keys: list[set[Any]] = [set() for _ in range(n)]
    formula_counts = [0] * n
    numeric_text = [0] * n
    string_counts = [0] * n
    non_finite = [0] * n
    seen_rows: set[tuple[Any, ...]] = set()
    row_count = empty = dups = 0
    formula_cells = literal_cells = 0
    preview: list[list[Any]] = []
    truncated = False

    formula_iter = iter(formulas) if formulas is not None else None
    for physical, raw in enumerate(rows):
        if cancel_check is not None and physical % CANCEL_EVERY_ROWS == 0:
            cancel_check()
        values = list(raw[:n]) + [None] * (n - len(raw)) if len(raw) != n else list(raw)
        flags: list[bool]
        if formula_iter is not None:
            f = list(next(formula_iter))
            flags = f[:n] + [False] * (n - len(f))
        else:
            flags = [False] * n
        has_formula = any(flags)
        if not has_formula and all(v is None for v in values):
            empty += 1
            continue
        row_count += 1
        key = tuple(value_key(v) for v in values)
        if key in seen_rows:
            dups += 1
        else:
            seen_rows.add(key)
        if len(preview) < preview_rows:
            preview.append([to_json_safe(v) for v in values])
        else:
            truncated = True
        for i, v in enumerate(values):
            if flags[i]:
                formula_counts[i] += 1
                formula_cells += 1
            elif v is not None:
                literal_cells += 1
            if v is None:
                null_counts[i] += 1
                continue
            t = python_value_type(v).value
            type_counts[i][t] = type_counts[i].get(t, 0) + 1
            k = value_key(v)
            distinct[i].add(k)
            if _is_non_finite(v):
                non_finite[i] += 1
            elif len(samples[i]) < SAMPLE_SIZE and k not in sample_keys[i]:
                sample_keys[i].add(k)
                samples[i].append(to_json_safe(v))
            if check_numeric_text and isinstance(v, str):
                string_counts[i] += 1
                if looks_numeric(v):
                    numeric_text[i] += 1

    diagnostics: list[Diagnostic] = []
    columns: list[ColumnProfile] = []
    for i, name in enumerate(names):
        non_null = row_count - null_counts[i]
        columns.append(ColumnProfile(
            index=i, name=name, inferred_type=combine_types(type_counts[i].keys()),
            type_counts=type_counts[i], null_count=null_counts[i], non_null_count=non_null,
            distinct_count=len(distinct[i]), sample_values=samples[i],
            formula_count=formula_counts[i]))
        loc = {**(location or {}), "column": name}
        if check_numeric_text and string_counts[i] and numeric_text[i] * 2 > string_counts[i]:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="numeric_text", location=loc,
                message=(f"Column '{name}': {numeric_text[i]} of {string_counts[i]} text values look "
                         "numeric. They are stored as text in the file and are reported as strings.")))
        if non_finite[i]:
            diagnostics.append(_non_finite_diag(name, non_finite[i], loc))
    return ProfileResult(columns=columns, row_count=row_count, empty_row_count=empty,
                         duplicate_row_count=dups, preview=preview, preview_truncated=truncated,
                         formula_cells=formula_cells, literal_cells=literal_cells,
                         diagnostics=diagnostics)


def _non_finite_diag(name: str, count: int, loc: dict[str, Any]) -> Diagnostic:
    return Diagnostic(
        level=DiagnosticLevel.warning, code="non_finite_values", location=loc,
        message=(f"Column '{name}' contains {count} NaN/infinite float value(s). They count as float "
                 "values (not nulls) and are shown as null in previews and samples."))


# ---------------------------------------------------------------- polars
_INTEGER_DTYPES = (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64)


def polars_dtype_type(dtype: pl.DataType) -> tuple[InferredType, bool]:
    """Map a Polars dtype to ``(InferredType, is_complex)``.

    ``is_complex`` is True for dtypes without an :class:`InferredType`
    equivalent (Binary, List, Array, Struct, Object). These are reported as
    ``string`` (previews render them as JSON values / ``<binary N bytes>``) and
    callers emit a ``complex_type`` diagnostic.
    """
    base = dtype.base_type() if hasattr(dtype, "base_type") else dtype
    if base in _INTEGER_DTYPES or (hasattr(pl, "Int128") and base == pl.Int128):
        return InferredType.integer, False
    if base in (pl.Float32, pl.Float64, pl.Decimal):
        return InferredType.float, False
    if base == pl.Boolean:
        return InferredType.boolean, False
    if base == pl.Datetime:
        return InferredType.datetime, False
    if base == pl.Date:
        return InferredType.date, False
    if base == pl.Time:
        return InferredType.time, False
    if base == pl.Duration:
        return InferredType.duration, False
    if base in (pl.String, pl.Categorical, pl.Enum):
        return InferredType.string, False
    if base == pl.Null:
        return InferredType.empty, False
    return InferredType.string, True


def _hashable_frame(df: pl.DataFrame) -> pl.DataFrame:
    """Cast nested/binary/object columns to strings so ``unique`` always works."""
    casts = []
    for name, dtype in df.schema.items():
        _, complex_ = polars_dtype_type(dtype)
        if complex_:
            casts.append(pl.col(name).map_elements(
                lambda v: json.dumps(to_json_safe(v), sort_keys=True), return_dtype=pl.String))
    return df.with_columns(casts) if casts else df


def profile_frame(
    df: pl.DataFrame,
    *,
    preview_rows: int = 200,
    cancel_check: Callable[[], None] | None = None,
    location: dict[str, Any] | None = None,
) -> ProfileResult:
    """Profile a Polars DataFrame exactly (all rows, vectorised)."""
    if df.width == 0:
        return ProfileResult(columns=[], row_count=0, empty_row_count=0, duplicate_row_count=0,
                             preview=[], preview_truncated=False)
    empty_mask = pl.all_horizontal([pl.col(c).is_null() for c in df.columns])
    empty = int(df.select(empty_mask.sum()).item())
    data = df.filter(~empty_mask) if empty else df
    if cancel_check is not None:
        cancel_check()
    row_count = data.height
    try:
        unique_rows = data.unique().height
    except Exception:
        unique_rows = _hashable_frame(data).unique().height
    dups = row_count - unique_rows

    diagnostics: list[Diagnostic] = []
    columns: list[ColumnProfile] = []
    for i, name in enumerate(data.columns):
        if cancel_check is not None:
            cancel_check()
        s = data.get_column(name)
        inferred, complex_ = polars_dtype_type(s.dtype)
        nulls = s.null_count()
        non_null = row_count - nulls
        loc = {**(location or {}), "column": name}
        non_null_s = s.drop_nulls()
        try:
            distinct = non_null_s.n_unique()
        except Exception:
            distinct = _hashable_frame(non_null_s.to_frame()).get_column(name).n_unique()
        non_finite = 0
        if s.dtype in (pl.Float32, pl.Float64):
            non_finite = int((non_null_s.is_nan() | non_null_s.is_infinite()).sum())
        samples: list[Any] = []
        seen: set[Any] = set()
        for v in non_null_s.head(10_000).to_list():
            if len(samples) >= SAMPLE_SIZE:
                break
            if _is_non_finite(v):
                continue
            k = value_key(v)
            if k not in seen:
                seen.add(k)
                samples.append(to_json_safe(v))
        if complex_:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="complex_type", location=loc,
                message=(f"Column '{name}' has type {s.dtype} which has no direct inferred type; "
                         "it is reported as 'string' and previewed as JSON/text.")))
        if non_finite:
            diagnostics.append(_non_finite_diag(name, non_finite, loc))
        columns.append(ColumnProfile(
            index=i, name=name,
            inferred_type=inferred if non_null else InferredType.empty,
            type_counts={inferred.value: non_null} if non_null else {},
            null_count=nulls, non_null_count=non_null, distinct_count=distinct,
            sample_values=samples))
    preview = [[to_json_safe(v) for v in row] for row in data.head(preview_rows).rows()]
    return ProfileResult(columns=columns, row_count=row_count, empty_row_count=empty,
                         duplicate_row_count=dups, preview=preview,
                         preview_truncated=row_count > preview_rows, diagnostics=diagnostics)
