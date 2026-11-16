"""Whitelist compiler: rule expression tree -> Polars expressions.

Security model
--------------
Rules are typed data (:mod:`app.models.rules`). This module turns them into
Polars expressions using explicit dispatch tables keyed by the contract's
``Literal`` whitelists (node ``type``, comparison ``op``, function ``name``,
arithmetic ``op``). Nothing from a rule is ever passed to ``eval``/``exec``,
``getattr``, SQL text or a shell. A node or operator outside the tables is a
compile error.

* Column names are **never** passed to ``pl.col``: Polars interprets
  ``^...$`` and ``*`` as patterns. The frame is renamed positionally to
  internal names (``__wf_c0``, ``__wf_c1``, ...) and the compiler refers to
  those; user names only appear in error messages and in result payloads.
* Literal values become ``pl.lit`` values with an explicit dtype (a literal
  string is never treated as a column name).
* Regular expressions (``matches``) run on Polars' Rust regex engine, which
  matches in linear time (no catastrophic backtracking). Patterns are
  compile-checked during validation.

Type system
-----------
Each compiled node carries a *kind* (see :mod:`.kinds`). Type errors are
reported as plain-language messages; compilation continues after an error
(the failing node gets kind ``unknown``) so validation can list every
problem at once.

Literals
--------
``value_type='auto'`` adopts the kind of the expression it is compared with
(or combined with): ``'2026-01-05'`` compared to a Date column is parsed as a
date, ``'12'`` compared to a numeric column as a number, ``'true'`` against a
Boolean column as a boolean. Without such context the kind follows the JSON
type (str -> string, int/float -> number, bool -> boolean). An explicit
``value_type`` forces parsing to that kind; the result must still be
compatible with the other side. Parse failures are validation errors. A
naive datetime literal compared with a time-zone-aware column is interpreted
in that column's time zone. A list literal is only allowed as the right side
of ``in``/``not_in``; ``null`` entries in such lists are ignored (use
``is_null`` to test for missing values).

Operators
---------
* ``eq ne lt le gt ge``: operands must have compatible kinds (equal kinds,
  or date vs datetime where the date is promoted to midnight). Ordering
  operators are not allowed on booleans.
* ``between``: ``right <= left <= upper`` (both bounds inclusive).
* ``in``/``not_in``: right must be a list literal.
* ``is_null``/``not_null``: take no right operand; never produce null.
* ``matches``: right must be a string literal regex; uses
  ``str.contains(pattern)`` (a *search*, anchor with ``^``/``$`` for a full
  match). ``case_sensitive=False`` prefixes ``(?i)``.
* ``contains``/``starts_with``/``ends_with``: literal (not regex) substring
  tests on strings.
* ``case_sensitive=False`` applies to every string comparison (both sides are
  lower-cased) and is ignored for non-string operands.

Arithmetic and functions
------------------------
``+ - * /`` work on numbers only. Integer operands are widened to Int64
first (so Int8/UInt32 columns cannot wrap around; UInt64 values beyond the
Int64 range become null). Integer literals beyond the Int64 range are used
as floats. ``/`` is float division; division by zero
yields null (which the evaluator treats fail-closed, see
:mod:`.evaluator`). Functions:

* ``abs(x)``, ``round(x[, n])`` (``n`` an integer literal 0..15, default 0).
* ``length(s)`` (characters), ``lower``, ``upper``, ``trim`` - strings only.
* ``year``, ``month``, ``day``, ``weekday`` (ISO: Monday=1 .. Sunday=7) on
  date/datetime; ``hour``, ``minute`` on datetime/time.
* ``date(x)``: datetime -> date; date unchanged; string parsed as
  ``YYYY-MM-DD`` (unparseable -> null).
* ``days_between(a, b)`` = ``b - a`` in days: whole days when both are
  dates, fractional days when either is a datetime.
* ``hours_between(a, b)`` = ``b - a`` in hours as a float. Dates/datetimes
  are subtracted directly (can be negative). For two **time** values, if
  ``b < a`` the interval is assumed to cross midnight and 24 h is added
  (``hours_between(22:00, 06:00) == 8``).
* ``coalesce(a, ...)``: first non-null argument; arguments must share a kind.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from app.models.rules import (
    AggregateRule,
    Arithmetic,
    ColumnRef,
    Comparison,
    FunctionCall,
    Literal_,
    Logical,
    ReferenceRule,
    RowRule,
    UniqueRule,
)

from .kinds import (
    BOOLEAN,
    DATE,
    DATETIME,
    DURATION,
    NULL,
    NUMERIC,
    ORDERED_KINDS,
    OTHER,
    STRING,
    TIME,
    UNKNOWN,
    WILDCARD_KINDS,
    compatible,
    kind_of,
    time_zone_of,
)

MAX_DEPTH = 64
_INT64_MIN, _INT64_MAX = -(2**63), 2**63 - 1
_US_PER_HOUR = 3_600_000_000.0
_US_PER_DAY = 86_400_000_000.0
_NS_PER_HOUR = 3_600_000_000_000.0
_NS_PER_DAY = 86_400_000_000_000

_VALUE_TYPE_KIND = {"string": STRING, "number": NUMERIC, "boolean": BOOLEAN,
                    "date": DATE, "datetime": DATETIME, "time": TIME}

_KIND_LABEL = {NUMERIC: "number", STRING: "text", BOOLEAN: "boolean", DATE: "date",
               DATETIME: "date-time", TIME: "time", DURATION: "duration", NULL: "empty",
               OTHER: "unsupported", UNKNOWN: "unknown"}


def internal_name(index: int) -> str:
    """Internal (pattern-safe) name of the column at ``index``."""
    return f"__wf_c{index}"


@dataclass
class Typed:
    """A compiled sub-expression with its kind (and dtype when known)."""

    expr: pl.Expr
    kind: str
    dtype: pl.DataType | None = None


class _CoerceError(ValueError):
    pass


def _label(kind: str) -> str:
    return _KIND_LABEL.get(kind, kind)


def _show(value: Any) -> str:
    return repr(value) if isinstance(value, str) else str(value)


# ---------------------------------------------------------------- literal coercion
def _natural_kind(value: Any) -> str:
    if value is None:
        return NULL
    if isinstance(value, bool):
        return BOOLEAN
    if isinstance(value, (int, float)):
        return NUMERIC
    return STRING


def _coerce(value: Any, kind: str) -> Any:
    """Convert a JSON scalar to a Python value of ``kind`` or raise _CoerceError."""
    if kind == NUMERIC:
        if isinstance(value, bool):
            raise _CoerceError(f"Value {_show(value)} is a boolean, not a number.")
        if isinstance(value, int):
            return value if _INT64_MIN <= value <= _INT64_MAX else float(value)
        if isinstance(value, float):
            return value
        if isinstance(value, str):
            text = value.strip()
            try:
                as_int = int(text)
                return as_int if _INT64_MIN <= as_int <= _INT64_MAX else float(as_int)
            except ValueError:
                pass
            try:
                return float(text)
            except ValueError:
                raise _CoerceError(f"Value {_show(value)} is not a valid number.") from None
    elif kind == STRING:
        if isinstance(value, str):
            return value
        raise _CoerceError(f"Value {_show(value)} is not text.")
    elif kind == BOOLEAN:
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise _CoerceError(f"Value {_show(value)} is not a valid boolean (expected true or false).")
    elif kind == DATE:
        if isinstance(value, str):
            try:
                return date.fromisoformat(value.strip())
            except ValueError:
                pass
        raise _CoerceError(f"Value {_show(value)} is not a valid date (expected YYYY-MM-DD).")
    elif kind == DATETIME:
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.strip())
            except ValueError:
                pass
        raise _CoerceError(f"Value {_show(value)} is not a valid date-time (expected YYYY-MM-DD HH:MM[:SS]).")
    elif kind == TIME:
        if isinstance(value, str):
            try:
                return time.fromisoformat(value.strip())
            except ValueError:
                pass
        raise _CoerceError(f"Value {_show(value)} is not a valid time (expected HH:MM[:SS]).")
    raise _CoerceError(f"Values cannot be compared with a {_label(kind)} column.")


def _target_kind(lit: Literal_, value: Any, hint: Typed | None) -> str:
    if lit.value_type != "auto":
        return _VALUE_TYPE_KIND[lit.value_type]
    natural = _natural_kind(value)
    if hint is None or hint.kind in WILDCARD_KINDS:
        return natural
    if natural == STRING and hint.kind in (NUMERIC, BOOLEAN, DATE, DATETIME, TIME):
        return hint.kind
    return natural


def _naive_in_zone(value: datetime, tz: str | None) -> datetime:
    """Return a naive datetime expressing ``value`` as wall-clock time in ``tz``."""
    if value.tzinfo is None:
        return value
    if tz is None:
        raise _CoerceError(f"Value {value.isoformat()!r} has a time-zone offset but the column has no time zone.")
    return value.astimezone(ZoneInfo(tz)).replace(tzinfo=None)


# ---------------------------------------------------------------- compiler
@dataclass
class RuleCompiler:
    """Compiles expression nodes against a table schema.

    ``columns`` maps user column names (in frame order) to Polars dtypes.
    Compile errors are collected in :attr:`errors`; referenced columns, in
    first-use order, in :attr:`used`.
    """

    columns: Mapping[str, pl.DataType]
    errors: list[str] = field(default_factory=list)
    used: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._index = {name: i for i, name in enumerate(self.columns)}

    # ---- helpers
    def error(self, message: str) -> Typed:
        if message not in self.errors:
            self.errors.append(message)
        return Typed(pl.lit(None), UNKNOWN, None)

    def has_column(self, name: str) -> bool:
        return name in self._index

    def column(self, name: str) -> pl.Expr:
        """Internal column expression for a user column name (must exist)."""
        return pl.col(internal_name(self._index[name]))

    def note_used(self, name: str) -> None:
        if name not in self.used:
            self.used.append(name)

    # ---- entry point
    def expr(self, node: Any, hint: Typed | None = None, depth: int = 0) -> Typed:
        if depth > MAX_DEPTH:
            return self.error(f"Expression is nested more than {MAX_DEPTH} levels deep.")
        if not isinstance(node, _NODE_CLASSES):
            return self.error("Unsupported expression node.")
        handler = _NODE_HANDLERS.get(node.type)
        if handler is None:
            return self.error("Unsupported expression node.")
        return handler(self, node, hint, depth)

    def boolean(self, node: Any, what: str) -> Typed:
        t = self.expr(node)
        if t.kind not in (BOOLEAN, NULL, UNKNOWN):
            return self.error(f"The {what} must be a true/false test, but it produces a {_label(t.kind)}.")
        return t

    def pair(self, a: Any, b: Any, depth: int) -> tuple[Typed, Typed]:
        """Compile two operands so that a literal adopts the other side's kind."""
        if isinstance(a, Literal_) and not isinstance(b, Literal_):
            tb = self.expr(b, depth=depth + 1)
            ta = self.expr(a, tb, depth + 1)
        else:
            ta = self.expr(a, depth=depth + 1)
            tb = self.expr(b, ta, depth + 1)
        return ta, tb


# ---------------------------------------------------------------- node handlers
def _column(c: RuleCompiler, node: ColumnRef, hint: Typed | None, depth: int) -> Typed:
    if not c.has_column(node.name):
        return c.error(f"Unknown column {node.name!r}.")
    c.note_used(node.name)
    dtype = c.columns[node.name]
    kind = kind_of(dtype)
    expr = c.column(node.name)
    if kind == STRING and dtype != pl.String:
        expr = expr.cast(pl.String)
        dtype = pl.String()
    return Typed(expr, kind, dtype)


def _literal_expr(value: Any, kind: str, hint: Typed | None) -> Typed:
    if kind == NUMERIC:
        dt: pl.DataType = pl.Int64() if isinstance(value, int) else pl.Float64()
        return Typed(pl.lit(value, dtype=dt), NUMERIC, dt)
    if kind == STRING:
        return Typed(pl.lit(value, dtype=pl.String), STRING, pl.String())
    if kind == BOOLEAN:
        return Typed(pl.lit(value, dtype=pl.Boolean), BOOLEAN, pl.Boolean())
    if kind == DATE:
        return Typed(pl.lit(value, dtype=pl.Date), DATE, pl.Date())
    if kind == TIME:
        return Typed(pl.lit(value, dtype=pl.Time), TIME, pl.Time())
    if kind == DATETIME:
        hint_dt = hint.dtype if hint is not None and isinstance(hint.dtype, pl.Datetime) else None
        unit = hint_dt.time_unit if hint_dt is not None else "us"
        tz = hint_dt.time_zone if hint_dt is not None else None
        if value.tzinfo is not None and hint_dt is None:
            tz = "UTC"
        naive = _naive_in_zone(value, tz)
        expr = pl.lit(naive, dtype=pl.Datetime(unit))
        if tz is not None:
            expr = expr.dt.replace_time_zone(tz)
        return Typed(expr, DATETIME, pl.Datetime(unit, tz))
    raise _CoerceError("Unsupported literal.")  # pragma: no cover - guarded by caller


def _literal(c: RuleCompiler, node: Literal_, hint: Typed | None, depth: int) -> Typed:
    value = node.value
    if isinstance(value, list):
        return c.error("A list of values is only allowed with 'in' / 'not in'.")
    if value is None:
        dt = hint.dtype if hint is not None and hint.dtype is not None else pl.Null()
        return Typed(pl.lit(None, dtype=dt), NULL, dt)
    kind = _target_kind(node, value, hint)
    try:
        coerced = _coerce(value, kind)
        return _literal_expr(coerced, kind, hint)
    except _CoerceError as exc:
        return c.error(str(exc))


def _promote(t: Typed, other: Typed) -> Typed:
    """Promote a date operand to the datetime dtype of ``other`` (else unchanged)."""
    if t.kind == DATE and other.kind == DATETIME:
        target = other.dtype if isinstance(other.dtype, pl.Datetime) else pl.Datetime("us")
        expr = t.expr.cast(pl.Datetime(target.time_unit))
        if target.time_zone is not None:
            expr = expr.dt.replace_time_zone(target.time_zone)
        return Typed(expr, DATETIME, target)
    return t


def _check_tz(c: RuleCompiler, a: Typed, b: Typed, what: str) -> bool:
    if a.kind == DATETIME and b.kind == DATETIME and time_zone_of(a.dtype) != time_zone_of(b.dtype):
        c.error(f"Cannot combine date-times with different time zones in {what} "
                f"({time_zone_of(a.dtype) or 'none'} vs {time_zone_of(b.dtype) or 'none'}).")
        return False
    return True


def _harmonize(c: RuleCompiler, a: Typed, b: Typed, what: str, *, ordered: bool) -> tuple[Typed, Typed] | None:
    if not compatible(a.kind, b.kind):
        c.error(f"Type mismatch in {what}: cannot compare {_label(a.kind)} with {_label(b.kind)}.")
        return None
    if ordered:
        for t in (a, b):
            if t.kind not in ORDERED_KINDS and t.kind not in WILDCARD_KINDS:
                c.error(f"Type mismatch in {what}: {_label(t.kind)} values cannot be ordered.")
                return None
    else:
        for t in (a, b):
            if t.kind == OTHER:
                c.error(f"Type mismatch in {what}: {_label(t.kind)} values cannot be compared.")
                return None
    a, b = _promote(a, b), _promote(b, a)
    if not _check_tz(c, a, b, what):
        return None
    return a, b


def _fold(t: Typed, case_sensitive: bool) -> pl.Expr:
    if not case_sensitive and t.kind == STRING:
        return t.expr.str.to_lowercase()
    return t.expr


_ORDER_OPS: dict[str, Callable[[pl.Expr, pl.Expr], pl.Expr]] = {
    "eq": operator.eq, "ne": operator.ne, "lt": operator.lt,
    "le": operator.le, "gt": operator.gt, "ge": operator.ge,
}


def _cmp_order(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.right is None:
        return c.error(f"Comparison '{n.op}' needs a value to compare with.")
    if n.upper is not None:
        return c.error(f"Comparison '{n.op}' does not take an upper bound.")
    a, b = c.pair(n.left, n.right, depth)
    h = _harmonize(c, a, b, f"'{n.op}' comparison", ordered=n.op not in ("eq", "ne"))
    if h is None:
        return Typed(pl.lit(None), UNKNOWN)
    a, b = h
    return Typed(_ORDER_OPS[n.op](_fold(a, n.case_sensitive), _fold(b, n.case_sensitive)), BOOLEAN, pl.Boolean())


def _cmp_between(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.right is None or n.upper is None:
        return c.error("'between' needs both a lower bound and an upper bound.")
    a, lo = c.pair(n.left, n.right, depth)
    if isinstance(n.left, Literal_) and not isinstance(n.upper, Literal_):
        hi = c.expr(n.upper, depth=depth + 1)
    else:
        hi = c.expr(n.upper, a, depth + 1)
    h1 = _harmonize(c, a, lo, "'between' lower bound", ordered=True)
    h2 = _harmonize(c, a, hi, "'between' upper bound", ordered=True)
    if h1 is None or h2 is None:
        return Typed(pl.lit(None), UNKNOWN)
    a1, lo = h1
    a2, hi = h2
    cs = n.case_sensitive
    return Typed((_fold(a1, cs) >= _fold(lo, cs)) & (_fold(a2, cs) <= _fold(hi, cs)), BOOLEAN, pl.Boolean())


def _cmp_null(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.right is not None or n.upper is not None:
        return c.error(f"'{n.op}' does not take a value to compare with.")
    a = c.expr(n.left, depth=depth + 1)
    expr = a.expr.is_null() if n.op == "is_null" else a.expr.is_not_null()
    return Typed(expr, BOOLEAN, pl.Boolean())


def _cmp_in(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.upper is not None:
        return c.error(f"'{n.op}' does not take an upper bound.")
    if not isinstance(n.right, Literal_) or not isinstance(n.right.value, list):
        return c.error(f"'{n.op}' needs a list of values.")
    a = c.expr(n.left, depth=depth + 1)
    lit = n.right
    raw = [v for v in lit.value if v is not None]
    if a.kind in (DURATION, OTHER, UNKNOWN):
        if a.kind != UNKNOWN:
            c.error(f"'{n.op}' is not supported for {_label(a.kind)} values.")
        return Typed(pl.lit(None), UNKNOWN)
    hint = a if a.kind != NULL else None
    values: list[Any] = []
    kinds: set[str] = set()
    for v in raw:
        kind = _target_kind(lit, v, hint)
        try:
            values.append(_coerce(v, kind))
        except _CoerceError as exc:
            return c.error(str(exc))
        kinds.add(kind)
    if len(kinds) > 1:
        return c.error(f"The list for '{n.op}' mixes values of different types.")
    vkind = kinds.pop() if kinds else (a.kind if a.kind != NULL else STRING)
    if not compatible(a.kind, vkind) or (a.kind == DATE and vkind == DATETIME):
        return c.error(f"Type mismatch in '{n.op}': cannot compare {_label(a.kind)} with {_label(vkind)}.")
    left = a.expr
    if vkind == NUMERIC:
        int_left = a.dtype is not None and a.dtype.is_integer()
        if int_left and all(isinstance(v, int) for v in values):
            series = pl.Series(values, dtype=pl.Int64)
            left = left.cast(pl.Int64)
        else:
            series = pl.Series([float(v) for v in values], dtype=pl.Float64)
            left = left.cast(pl.Float64)
    elif vkind == STRING:
        if not n.case_sensitive:
            values = [v.lower() for v in values]
            left = left.cast(pl.String).str.to_lowercase()
        series = pl.Series(values, dtype=pl.String)
        left = left.cast(pl.String)
    elif vkind == BOOLEAN:
        series = pl.Series(values, dtype=pl.Boolean)
    elif vkind == DATE:
        if a.kind == DATETIME:  # date list vs datetime column: compare at midnight
            values = [datetime.combine(v, time()) for v in values]
            vkind = DATETIME
        else:
            series = pl.Series(values, dtype=pl.Date)
    if vkind == DATETIME:
        tz = time_zone_of(a.dtype)
        try:
            values = [_naive_in_zone(v, tz) for v in values]
        except _CoerceError as exc:
            return c.error(str(exc))
        if tz is not None:  # compare wall-clock time in the column's zone
            left = left.dt.replace_time_zone(None)
        series = pl.Series(values, dtype=pl.Datetime("us"))
        left = left.cast(pl.Datetime("us"))
    elif vkind == TIME:
        series = pl.Series(values, dtype=pl.Time)
    expr = left.is_in(series.implode())
    if n.op == "not_in":
        expr = ~expr
    return Typed(expr, BOOLEAN, pl.Boolean())


def _check_regex(pattern: str) -> str | None:
    try:
        pl.Series([""], dtype=pl.String).str.contains(pattern)
    except Exception as exc:  # polars ComputeError on invalid/oversized patterns
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return f"Invalid regular expression {pattern!r}: {first}"
    return None


def _cmp_matches(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.upper is not None:
        return c.error("'matches' does not take an upper bound.")
    if (not isinstance(n.right, Literal_) or not isinstance(n.right.value, str)
            or n.right.value_type not in ("auto", "string")):
        return c.error("'matches' needs a text pattern (regular expression) as its value.")
    a = c.expr(n.left, depth=depth + 1)
    if a.kind not in (STRING, NULL, UNKNOWN):
        return c.error(f"Type mismatch in 'matches': {_label(a.kind)} values cannot be matched against a pattern.")
    pattern = n.right.value if n.case_sensitive else "(?i)" + n.right.value
    problem = _check_regex(pattern)
    if problem:
        return c.error(problem)
    return Typed(a.expr.cast(pl.String).str.contains(pattern), BOOLEAN, pl.Boolean())


def _cmp_text(c: RuleCompiler, n: Comparison, depth: int) -> Typed:
    if n.right is None:
        return c.error(f"'{n.op}' needs a value to compare with.")
    if n.upper is not None:
        return c.error(f"'{n.op}' does not take an upper bound.")
    a, b = c.pair(n.left, n.right, depth)
    for t in (a, b):
        if t.kind not in (STRING, NULL, UNKNOWN):
            return c.error(f"Type mismatch in '{n.op}': works on text only, got {_label(t.kind)}.")
    left = _fold(a, n.case_sensitive).cast(pl.String)
    right = _fold(b, n.case_sensitive).cast(pl.String)
    if n.op == "contains":
        expr = left.str.contains(right, literal=True)
    elif n.op == "starts_with":
        expr = left.str.starts_with(right)
    else:
        expr = left.str.ends_with(right)
    return Typed(expr, BOOLEAN, pl.Boolean())


_COMPARISONS: dict[str, Callable[[RuleCompiler, Comparison, int], Typed]] = {
    "eq": _cmp_order, "ne": _cmp_order, "lt": _cmp_order, "le": _cmp_order,
    "gt": _cmp_order, "ge": _cmp_order,
    "between": _cmp_between,
    "in": _cmp_in, "not_in": _cmp_in,
    "is_null": _cmp_null, "not_null": _cmp_null,
    "matches": _cmp_matches,
    "contains": _cmp_text, "starts_with": _cmp_text, "ends_with": _cmp_text,
}


def _comparison(c: RuleCompiler, node: Comparison, hint: Typed | None, depth: int) -> Typed:
    handler = _COMPARISONS.get(node.op)
    if handler is None:
        return c.error(f"Unsupported comparison {node.op!r}.")
    return handler(c, node, depth)


def _logical(c: RuleCompiler, node: Logical, hint: Typed | None, depth: int) -> Typed:
    if node.op not in ("and", "or", "not"):
        return c.error(f"Unsupported logical operator {node.op!r}.")
    if node.op == "not" and len(node.args) != 1:
        return c.error("'not' takes exactly one condition.")
    parts: list[pl.Expr] = []
    for arg in node.args:
        t = c.expr(arg, depth=depth + 1)
        if t.kind not in (BOOLEAN, NULL, UNKNOWN):
            c.error(f"'{node.op}' combines true/false tests, but one part produces a {_label(t.kind)}.")
        parts.append(t.expr.cast(pl.Boolean) if t.kind == NULL else t.expr)
    if node.op == "not":
        return Typed(~parts[0], BOOLEAN, pl.Boolean())
    combined = parts[0]
    for p in parts[1:]:
        combined = (combined & p) if node.op == "and" else (combined | p)  # Kleene logic
    return Typed(combined, BOOLEAN, pl.Boolean())


def _numeric_operands(c: RuleCompiler, a: Typed, b: Typed, what: str) -> bool:
    ok = True
    for t in (a, b):
        if t.kind not in (NUMERIC, NULL, UNKNOWN):
            c.error(f"Arithmetic '{what}' works on numbers only, got {_label(t.kind)}.")
            ok = False
    return ok


def _divide(left: pl.Expr, right: pl.Expr) -> pl.Expr:
    r = right.cast(pl.Float64)
    return pl.when(r == 0).then(pl.lit(None, dtype=pl.Float64)).otherwise(left.cast(pl.Float64) / r)


_ARITHMETIC: dict[str, Callable[[pl.Expr, pl.Expr], pl.Expr]] = {
    "+": operator.add, "-": operator.sub, "*": operator.mul, "/": _divide,
}


def _arithmetic(c: RuleCompiler, node: Arithmetic, hint: Typed | None, depth: int) -> Typed:
    fn = _ARITHMETIC.get(node.op)
    if fn is None:
        return c.error(f"Unsupported arithmetic operator {node.op!r}.")
    num_hint = Typed(pl.lit(None), NUMERIC, pl.Float64())
    if isinstance(node.left, Literal_) and isinstance(node.right, Literal_):
        a, b = c.expr(node.left, num_hint, depth + 1), c.expr(node.right, num_hint, depth + 1)
    else:
        a, b = c.pair(node.left, node.right, depth)
    if not _numeric_operands(c, a, b, node.op):
        return Typed(pl.lit(None), UNKNOWN)
    return Typed(fn(_widen(a), _widen(b)), NUMERIC, pl.Float64() if node.op == "/" else None)


def _widen(t: Typed) -> pl.Expr:
    """Widen integer operands to Int64 so narrow/unsigned types cannot wrap around.

    UInt64 values above the Int64 range become null (fail-closed).
    """
    if t.dtype is not None and t.dtype.is_integer():
        return t.expr.cast(pl.Int64, strict=False)
    return t.expr


# ---------------------------------------------------------------- functions
_ARITY: dict[str, tuple[int, int]] = {
    "abs": (1, 1), "length": (1, 1), "lower": (1, 1), "upper": (1, 1), "trim": (1, 1),
    "year": (1, 1), "month": (1, 1), "day": (1, 1), "weekday": (1, 1),
    "hour": (1, 1), "minute": (1, 1), "date": (1, 1),
    "days_between": (2, 2), "hours_between": (2, 2), "coalesce": (1, 4), "round": (1, 2),
}


def _expect(c: RuleCompiler, name: str, t: Typed, kinds: tuple[str, ...]) -> bool:
    if t.kind in kinds or t.kind in WILDCARD_KINDS:
        return True
    allowed = " or ".join(_label(k) for k in kinds)
    c.error(f"Function {name}() expects a {allowed} value, got {_label(t.kind)}.")
    return False


def _fn_unary(c: RuleCompiler, n: FunctionCall, depth: int) -> Typed:
    spec = _UNARY[n.name]
    a = c.expr(n.args[0], depth=depth + 1)
    if not _expect(c, n.name, a, spec[0]):
        return Typed(pl.lit(None), UNKNOWN)
    return spec[1](a)


def _fn_date(a: Typed) -> Typed:
    if a.kind == STRING:
        expr = a.expr.str.to_date(format="%Y-%m-%d", strict=False)
    elif a.kind == DATETIME:
        expr = a.expr.dt.date()
    elif a.kind == NULL:
        expr = a.expr.cast(pl.Date)
    else:
        expr = a.expr
    return Typed(expr, DATE, pl.Date())


def _int(expr: pl.Expr) -> Typed:
    return Typed(expr.cast(pl.Int64), NUMERIC, pl.Int64())


_UNARY: dict[str, tuple[tuple[str, ...], Callable[[Typed], Typed]]] = {
    "abs": ((NUMERIC,), lambda a: Typed(a.expr.abs(), NUMERIC, a.dtype)),
    "length": ((STRING,), lambda a: _int(a.expr.cast(pl.String).str.len_chars())),
    "lower": ((STRING,), lambda a: Typed(a.expr.cast(pl.String).str.to_lowercase(), STRING, pl.String())),
    "upper": ((STRING,), lambda a: Typed(a.expr.cast(pl.String).str.to_uppercase(), STRING, pl.String())),
    "trim": ((STRING,), lambda a: Typed(a.expr.cast(pl.String).str.strip_chars(), STRING, pl.String())),
    "year": ((DATE, DATETIME), lambda a: _int(a.expr.dt.year())),
    "month": ((DATE, DATETIME), lambda a: _int(a.expr.dt.month())),
    "day": ((DATE, DATETIME), lambda a: _int(a.expr.dt.day())),
    "weekday": ((DATE, DATETIME), lambda a: _int(a.expr.dt.weekday())),  # ISO Mon=1..Sun=7
    "hour": ((DATETIME, TIME), lambda a: _int(a.expr.dt.hour())),
    "minute": ((DATETIME, TIME), lambda a: _int(a.expr.dt.minute())),
    "date": ((DATE, DATETIME, STRING), _fn_date),
}


def _fn_between(c: RuleCompiler, n: FunctionCall, depth: int) -> Typed:
    a, b = c.pair(n.args[0], n.args[1], depth)
    allowed = (DATE, DATETIME, TIME) if n.name == "hours_between" else (DATE, DATETIME)
    if not (_expect(c, n.name, a, allowed) and _expect(c, n.name, b, allowed)):
        return Typed(pl.lit(None), UNKNOWN)
    if TIME in (a.kind, b.kind):
        if {a.kind, b.kind} - {TIME, NULL, UNKNOWN}:
            return c.error(f"Function {n.name}() cannot mix a time of day with a date or date-time.")
        start = a.expr.cast(pl.Time).cast(pl.Int64)
        end = b.expr.cast(pl.Time).cast(pl.Int64)
        diff = end - start
        diff = pl.when(diff < 0).then(diff + _NS_PER_DAY).otherwise(diff)  # overnight
        return Typed(diff.cast(pl.Float64) / _NS_PER_HOUR, NUMERIC, pl.Float64())
    a, b = _promote(a, b), _promote(b, a)
    if not _check_tz(c, a, b, f"{n.name}()"):
        return Typed(pl.lit(None), UNKNOWN)
    if n.name == "days_between" and a.kind != DATETIME and b.kind != DATETIME:
        return _int((b.expr.cast(pl.Date) - a.expr.cast(pl.Date)).dt.total_days())
    if a.kind == NULL and b.kind == NULL:
        return Typed(pl.lit(None, dtype=pl.Float64), NUMERIC, pl.Float64())
    micros = (b.expr - a.expr).dt.total_microseconds().cast(pl.Float64)
    divisor = _US_PER_HOUR if n.name == "hours_between" else _US_PER_DAY
    return Typed(micros / divisor, NUMERIC, pl.Float64())


def _fn_coalesce(c: RuleCompiler, n: FunctionCall, depth: int) -> Typed:
    anchor: Typed | None = None
    compiled: list[Typed | None] = [None] * len(n.args)
    for i, arg in enumerate(n.args):
        if not isinstance(arg, Literal_):
            compiled[i] = c.expr(arg, depth=depth + 1)
            if anchor is None and compiled[i].kind not in WILDCARD_KINDS:
                anchor = compiled[i]
    for i, arg in enumerate(n.args):
        if compiled[i] is None:
            compiled[i] = c.expr(arg, anchor, depth + 1)
            if anchor is None and compiled[i].kind not in WILDCARD_KINDS:
                anchor = compiled[i]
    typed = [t for t in compiled if t is not None]
    kinds = {t.kind for t in typed} - WILDCARD_KINDS
    if len(kinds) > 1:
        return c.error("Function coalesce() needs arguments of the same type, got "
                       + ", ".join(sorted(_label(k) for k in kinds)) + ".")
    if anchor is None:
        return Typed(pl.lit(None), NULL, pl.Null())
    if anchor.kind == DATETIME:
        for t in typed:
            if t.kind == DATETIME and not _check_tz(c, anchor, t, "coalesce()"):
                return Typed(pl.lit(None), UNKNOWN)
    exprs = [t.expr if t.kind != NULL else t.expr.cast(anchor.dtype) if anchor.dtype is not None else t.expr
             for t in typed]
    if anchor.kind == NUMERIC:
        exprs = [e.cast(pl.Float64) for e in exprs]
        return Typed(pl.coalesce(exprs), NUMERIC, pl.Float64())
    return Typed(pl.coalesce(exprs), anchor.kind, anchor.dtype)


def _fn_round(c: RuleCompiler, n: FunctionCall, depth: int) -> Typed:
    a = c.expr(n.args[0], depth=depth + 1)
    if not _expect(c, "round", a, (NUMERIC,)):
        return Typed(pl.lit(None), UNKNOWN)
    digits = 0
    if len(n.args) == 2:
        d = n.args[1]
        if (not isinstance(d, Literal_) or isinstance(d.value, bool) or not isinstance(d.value, int)
                or not 0 <= d.value <= 15):
            return c.error("Function round() expects the number of decimals as a whole number from 0 to 15.")
        digits = d.value
    return Typed(a.expr.cast(pl.Float64).round(digits), NUMERIC, pl.Float64())


_FUNCTIONS: dict[str, Callable[[RuleCompiler, FunctionCall, int], Typed]] = {
    **{name: _fn_unary for name in _UNARY},
    "days_between": _fn_between, "hours_between": _fn_between,
    "coalesce": _fn_coalesce, "round": _fn_round,
}


def _function(c: RuleCompiler, node: FunctionCall, hint: Typed | None, depth: int) -> Typed:
    handler = _FUNCTIONS.get(node.name)
    arity = _ARITY.get(node.name)
    if handler is None or arity is None:
        return c.error(f"Unknown function {node.name!r}.")
    lo, hi = arity
    if not lo <= len(node.args) <= hi:
        expected = str(lo) if lo == hi else f"{lo} to {hi}"
        return c.error(f"Function {node.name}() takes {expected} argument(s), got {len(node.args)}.")
    return handler(c, node, depth)


_NODE_HANDLERS: dict[str | None, Callable[[RuleCompiler, Any, Typed | None, int], Typed]] = {
    "column": _column,
    "literal": _literal,
    "function": _function,
    "arithmetic": _arithmetic,
    "compare": _comparison,
    "logical": _logical,
}
_NODE_CLASSES = (ColumnRef, Literal_, FunctionCall, Arithmetic, Comparison, Logical)


# ---------------------------------------------------------------- rule plans
@dataclass
class CompiledRule:
    """Result of compiling a rule body: errors, or what the evaluator needs."""

    kind: str
    errors: list[str]
    used: list[str] = field(default_factory=list)
    when: pl.Expr | None = None
    condition: pl.Expr | None = None
    aggregate: pl.Expr | None = None


_AGG_KINDS = {"sum": (NUMERIC,), "mean": (NUMERIC,), "min": (NUMERIC,), "max": (NUMERIC,)}


def _check_columns(c: RuleCompiler, names: list[str], what: str) -> None:
    for name in names:
        if not c.has_column(name):
            c.error(f"Unknown column {name!r} in {what}.")
        else:
            c.note_used(name)


def compile_rule(body: Any, columns: Mapping[str, pl.DataType],
                 reference_columns: Mapping[str, pl.DataType] | None = None) -> CompiledRule:
    """Type-check and compile a rule body against ``columns``.

    ``reference_columns`` is the schema of the referenced table for reference
    rules; when ``None`` the reference side is not checked.
    """
    c = RuleCompiler(columns)
    out = CompiledRule(kind=getattr(body, "kind", "?"), errors=c.errors, used=c.used)
    try:
        if isinstance(body, RowRule):
            if body.when is not None:
                out.when = c.boolean(body.when, "'when' filter").expr
            out.condition = c.boolean(body.condition, "condition").expr
        elif isinstance(body, AggregateRule):
            if body.when is not None:
                out.when = c.boolean(body.when, "'when' filter").expr
            _check_columns(c, list(body.group_by), "group by")
            if len(set(body.group_by)) != len(body.group_by):
                c.error("Group-by columns must not repeat.")
            if body.column is None:
                if body.aggregate != "count":
                    c.error(f"Aggregate '{body.aggregate}' needs a column.")
                out.aggregate = pl.len()
            elif not c.has_column(body.column):
                c.error(f"Unknown column {body.column!r} in aggregate.")
            else:
                c.note_used(body.column)
                kind = kind_of(columns[body.column])
                col = c.column(body.column)
                allowed = _AGG_KINDS.get(body.aggregate)
                if allowed is not None and kind not in allowed and kind not in WILDCARD_KINDS:
                    c.error(f"Aggregate '{body.aggregate}' needs a number column, but "
                            f"{body.column!r} holds {_label(kind)} values.")
                if body.aggregate == "count":
                    out.aggregate = col.count()  # non-null values
                elif body.aggregate == "distinct_count":
                    out.aggregate = col.drop_nulls().n_unique()
                elif body.aggregate == "sum":
                    out.aggregate = col.cast(pl.Float64).sum()
                elif body.aggregate == "mean":
                    out.aggregate = col.cast(pl.Float64).mean()
                elif body.aggregate == "min":
                    out.aggregate = col.cast(pl.Float64).min()
                elif body.aggregate == "max":
                    out.aggregate = col.cast(pl.Float64).max()
                else:  # pragma: no cover - whitelist exhausted
                    c.error(f"Unsupported aggregate {body.aggregate!r}.")
        elif isinstance(body, UniqueRule):
            _check_columns(c, list(body.columns), "unique key")
            if len(set(body.columns)) != len(body.columns):
                c.error("Unique-key columns must not repeat.")
        elif isinstance(body, ReferenceRule):
            _check_columns(c, list(body.columns), "reference rule")
            if len(body.columns) != len(body.reference_columns):
                c.error("A reference rule needs the same number of columns on both sides "
                        f"({len(body.columns)} vs {len(body.reference_columns)}).")
            elif reference_columns is not None:
                for mine, theirs in zip(body.columns, body.reference_columns):
                    if theirs not in reference_columns:
                        c.error(f"Unknown column {theirs!r} in the reference table.")
                        continue
                    if mine not in columns:
                        continue
                    ka, kb = kind_of(columns[mine]), kind_of(reference_columns[theirs])
                    if ka != kb and ka not in WILDCARD_KINDS and kb not in WILDCARD_KINDS:
                        c.error(f"Type mismatch in reference rule: {mine!r} holds {_label(ka)} values "
                                f"but {theirs!r} holds {_label(kb)} values.")
                    elif ka in (OTHER,):
                        c.error(f"Reference rule cannot match {_label(ka)} values in {mine!r}.")
        else:
            c.error("Unsupported rule kind.")
    except RecursionError:
        c.error(f"Expression is nested more than {MAX_DEPTH} levels deep.")
    return out
