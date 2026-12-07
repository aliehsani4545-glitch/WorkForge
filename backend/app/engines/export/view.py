"""Declarative "current view" specification, applied to one table of an export document.

The frontend sends the filters, sort and selection it shows on screen (never pre-filtered rows). The same rules
are implemented in ``frontend/src/lib/exportView.ts``; both are tested against
``shared/fixtures/export-view-parity.json`` so the screen and the export cannot drift apart.

Rules
-----
* ``filters`` are combined with AND. Ops: ``eq`` / ``ne`` (string comparison of the cell text, case-sensitive),
  ``in`` (cell text in the list), ``contains`` (case-insensitive substring of the cell text), ``gte`` / ``lte``
  (numeric; non-numeric or missing cells never match), ``is_null`` / ``not_null``.
* ``search``: case-insensitive substring over ``search_columns`` (all columns when empty); a row matches when any
  column matches.
* ``row_keys``: when given, only rows whose ``key_column`` text is in the list (the on-screen selection).
* ``sort``: stable, applied last key first; missing values sort last in both directions; numbers compare
  numerically, everything else by text (code-point order, not locale order).
* ``columns``: when given, only these columns, in this order.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.models.exports import ExportView, ViewFilter

_EXP = re.compile(r"e([+-])0*(\d)")


def cell_text(value: Any) -> str:
    """Text used for comparison; identical to JavaScript ``String(value)`` for numbers (30.0 -> '30', 1e-07 -> '1e-7')."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        if value.is_integer() and abs(value) < 1e21:
            return str(int(value))
        return _EXP.sub(lambda m: "e" + m.group(1) + m.group(2), repr(value))
    return str(value)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value))
    except ValueError:
        return None


def _match(f: ViewFilter, value: Any) -> bool:
    text = cell_text(value)
    if f.op == "eq":
        return text == cell_text(f.value)
    if f.op == "ne":
        return text != cell_text(f.value)
    if f.op == "in":
        return text in {cell_text(v) for v in (f.values or [])}
    if f.op == "contains":
        return cell_text(f.value).lower() in text.lower()
    if f.op in ("gte", "lte"):
        a, b = _num(value), _num(f.value)
        if a is None or b is None:
            return False
        return a >= b if f.op == "gte" else a <= b
    if f.op == "is_null":
        return value is None or text == ""
    if f.op == "not_null":
        return not (value is None or text == "")
    return False


def apply_view(columns: list[str], rows: list[list[Any]], view: ExportView,
               key_column: str | None = None) -> tuple[list[str], list[list[Any]]]:
    """Return (columns, rows) after filters, search, selection, sort and column choice."""
    ix = {c: i for i, c in enumerate(columns)}
    for f in view.filters:
        if f.column not in ix:
            raise KeyError(f.column)
    for s in view.sort:
        if s.column not in ix:
            raise KeyError(s.column)
    out = rows
    for f in view.filters:
        i = ix[f.column]
        out = [r for r in out if _match(f, r[i])]
    if view.search:
        needle = view.search.lower()
        cols = [ix[c] for c in view.search_columns if c in ix] or list(range(len(columns)))
        out = [r for r in out if any(needle in cell_text(r[i]).lower() for i in cols)]
    key = view.key_column or key_column
    if view.row_keys is not None:
        if key is None or key not in ix:
            raise KeyError(key or "key_column")
        wanted = set(view.row_keys)
        ki = ix[key]
        out = [r for r in out if cell_text(r[ki]) in wanted]
    for s in reversed(view.sort):
        i = ix[s.column]
        present = [r for r in out if r[i] is not None and cell_text(r[i]) != ""]
        missing = [r for r in out if r[i] is None or cell_text(r[i]) == ""]
        numeric = all(_num(r[i]) is not None for r in present)
        keyf = (lambda r: _num(r[i])) if numeric else (lambda r: cell_text(r[i]))
        present.sort(key=keyf, reverse=s.desc)  # type: ignore[arg-type]
        out = present + missing
    if view.columns:
        for c in view.columns:
            if c not in ix:
                raise KeyError(c)
        sel = [ix[c] for c in view.columns]
        return list(view.columns), [[r[i] for i in sel] for r in out]
    return list(columns), list(out)


def describe(view: ExportView, shown: int, total: int, table_title: str) -> str:
    parts = [f"CURRENT VIEW (filtered export): {shown:,} of {total:,} rows of '{table_title}'."]
    if view.description:
        parts.append(f"On screen: {view.description}.")
    if view.filters:
        parts.append("Filters: " + "; ".join(
            f"{f.column} {f.op} {', '.join(cell_text(v) for v in f.values) if f.values else cell_text(f.value)}".strip()
            for f in view.filters) + ".")
    if view.search:
        parts.append(f"Search: '{view.search}'.")
    if view.row_keys is not None:
        parts.append(f"Selection: {len(view.row_keys)} row(s).")
    if view.sort:
        parts.append("Sort: " + ", ".join(f"{s.column} {'descending' if s.desc else 'ascending'}" for s in view.sort)
                     + ".")
    parts.append("Rows outside this view are not included; export the full report for everything the engine "
                 "produced.")
    return " ".join(parts)
