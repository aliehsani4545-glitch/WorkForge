"""Deterministic plain-language rendering of rules.

Examples::

    For rows where Shift = 'Night': hours_between(Start, End) must be ≤ 12.
    Per Employee: sum of Hours must be ≤ 40.
    Employee ID must be unique (nulls ignored).
    Every non-null Department must exist in Departments.Name.

Rendering conventions:

* Column names are shown bare and never re-cased; text literals in single
  quotes with ``'`` escaped as ``\\'`` (backslashes, e.g. in regex patterns,
  are shown verbatim); numbers without a trailing ``.0``;
  booleans as ``true``/``false``; ``null`` for missing; lists as
  ``('a', 'b')``.
* Row rules: ``[For rows where <when>: ]<condition in "must" form>.`` A
  top-level comparison is phrased "X must be ≤ 12"; any other condition is
  phrased "<condition> must be true".
* Aggregates: ``[For rows where <when>, ][per <group, ...>: ]<agg> must ...``.
* Reference rules only know the reference ``table_id``; a leading
  ``sheet:``/``table:`` prefix is dropped, so ``sheet:Departments`` renders
  as ``Departments``.
* ``case_sensitive=False`` adds ``(case-insensitive)`` after string tests.
"""

from __future__ import annotations

from typing import Any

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

_SYMBOL = {"eq": "=", "ne": "≠", "lt": "<", "le": "≤", "gt": ">", "ge": "≥"}
_MUST_ORDER = {"eq": "must equal", "ne": "must not equal", "lt": "must be <", "le": "must be ≤",
               "gt": "must be >", "ge": "must be ≥"}
_CASE_OPS = frozenset({"eq", "ne", "lt", "le", "gt", "ge", "between", "in", "not_in",
                       "matches", "contains", "starts_with", "ends_with"})
_AGG_PHRASE = {"sum": "sum of {c}", "mean": "average of {c}", "min": "minimum of {c}",
               "max": "maximum of {c}", "distinct_count": "number of distinct {c} values",
               "count": "number of non-null {c} values"}


def format_number(value: float | int) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value) if isinstance(value, int) else repr(value)


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return format_number(value)
    text = str(value).replace("'", "\\'")
    return f"'{text}'"


def render_expr(node: Any, parent: str | None = None) -> str:
    """Inline rendering of an expression node."""
    if isinstance(node, ColumnRef):
        return node.name
    if isinstance(node, Literal_):
        if isinstance(node.value, list):
            return "(" + ", ".join(_scalar(v) for v in node.value) + ")"
        return _scalar(node.value)
    if isinstance(node, FunctionCall):
        return f"{node.name}(" + ", ".join(render_expr(a) for a in node.args) + ")"
    if isinstance(node, Arithmetic):
        text = f"{render_expr(node.left, 'arith')} {node.op} {render_expr(node.right, 'arith')}"
        return f"({text})" if parent == "arith" else text
    if isinstance(node, Comparison):
        text = _render_compare(node)
        return f"({text})" if parent == "logical" else text
    if isinstance(node, Logical):
        if node.op == "not":
            return f"not ({render_expr(node.args[0])})"
        text = f" {node.op} ".join(render_expr(a, "logical") for a in node.args)
        return f"({text})" if parent == "logical" and len(node.args) > 1 else text
    return "?"


def _case_suffix(node: Comparison) -> str:
    return " (case-insensitive)" if not node.case_sensitive and node.op in _CASE_OPS else ""


def _render_compare(n: Comparison) -> str:
    left = render_expr(n.left)
    right = render_expr(n.right) if n.right is not None else "?"
    op = n.op
    if op in _SYMBOL:
        text = f"{left} {_SYMBOL[op]} {right}"
    elif op == "between":
        upper = render_expr(n.upper) if n.upper is not None else "?"
        text = f"{left} is between {right} and {upper}"
    elif op == "in":
        text = f"{left} is one of {right}"
    elif op == "not_in":
        text = f"{left} is not one of {right}"
    elif op == "is_null":
        text = f"{left} is empty"
    elif op == "not_null":
        text = f"{left} is not empty"
    elif op == "matches":
        text = f"{left} matches pattern {right}"
    elif op == "contains":
        text = f"{left} contains {right}"
    elif op == "starts_with":
        text = f"{left} starts with {right}"
    elif op == "ends_with":
        text = f"{left} ends with {right}"
    else:
        text = f"{left} {op} {right}"
    return text + _case_suffix(n)


def _must(n: Any) -> str:
    """Render a condition in 'must' form."""
    if not isinstance(n, Comparison):
        return f"{render_expr(n)} must be true"
    left = render_expr(n.left)
    right = render_expr(n.right) if n.right is not None else "?"
    op = n.op
    if op in _MUST_ORDER:
        text = f"{left} {_MUST_ORDER[op]} {right}"
    elif op == "between":
        upper = render_expr(n.upper) if n.upper is not None else "?"
        text = f"{left} must be between {right} and {upper}"
    elif op == "in":
        text = f"{left} must be one of {right}"
    elif op == "not_in":
        text = f"{left} must not be one of {right}"
    elif op == "is_null":
        text = f"{left} must be empty"
    elif op == "not_null":
        text = f"{left} must not be empty"
    elif op == "matches":
        text = f"{left} must match pattern {right}"
    elif op == "contains":
        text = f"{left} must contain {right}"
    elif op == "starts_with":
        text = f"{left} must start with {right}"
    elif op == "ends_with":
        text = f"{left} must end with {right}"
    else:
        text = f"{render_expr(n)} must be true"
    return text + _case_suffix(n)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _table_label(table_id: str) -> str:
    for prefix in ("sheet:", "table:"):
        if table_id.startswith(prefix):
            return table_id[len(prefix):]
    return table_id


def explain_body(body: Any) -> str:
    if isinstance(body, RowRule):
        must = _must(body.condition)
        if body.when is not None:
            return f"For rows where {render_expr(body.when)}: {must}."
        return f"{must}."
    if isinstance(body, AggregateRule):
        if body.column is None:
            subject = "number of rows"
        else:
            subject = _AGG_PHRASE[body.aggregate].format(c=body.column)
        must = f"{subject} {_MUST_ORDER[body.op]} {format_number(body.value)}"
        prefix = ""
        if body.when is not None:
            prefix = f"For rows where {render_expr(body.when)}, "
        if body.group_by:
            group = "per " + ", ".join(body.group_by) + ": "
            return (prefix + group if prefix else _cap(group)) + must + "."
        return (prefix + must if prefix else _cap(must)) + "."
    if isinstance(body, UniqueRule):
        subject = body.columns[0] if len(body.columns) == 1 else \
            "The combination of " + ", ".join(body.columns)
        nulls = "nulls ignored" if body.ignore_nulls else "nulls count as equal values"
        return f"{subject} must be unique ({nulls})."
    if isinstance(body, ReferenceRule):
        table = _table_label(body.reference.table_id)
        if len(body.columns) == 1 and len(body.reference_columns) == 1:
            return f"Every non-null {body.columns[0]} must exist in {table}.{body.reference_columns[0]}."
        mine = ", ".join(body.columns)
        theirs = ", ".join(body.reference_columns)
        return f"Every non-null combination of ({mine}) must exist in {table}.({theirs})."
    return "Unsupported rule."


def explain_rule(rule: Any) -> str:
    """Plain-language explanation of a ``RuleCreate``/``Rule`` (or a bare body)."""
    body = getattr(rule, "body", rule)
    return explain_body(body)
