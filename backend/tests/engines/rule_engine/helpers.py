"""Builders for rule-engine tests."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import polars as pl

from app.engines.rule_engine import evaluate_rule
from app.models.rules import Rule, RuleResult

BINDING = {"file_id": "fil_a", "table_id": "data"}


def col(name: str) -> dict[str, Any]:
    return {"type": "column", "name": name}


def lit(value: Any, value_type: str = "auto") -> dict[str, Any]:
    return {"type": "literal", "value": value, "value_type": value_type}


def fn(name: str, *args: Any) -> dict[str, Any]:
    return {"type": "function", "name": name, "args": list(args)}


def arith(op: str, left: Any, right: Any) -> dict[str, Any]:
    return {"type": "arithmetic", "op": op, "left": left, "right": right}


def cmp(op: str, left: Any, right: Any = None, upper: Any = None, case_sensitive: bool = True) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "compare", "op": op, "left": left, "case_sensitive": case_sensitive}
    if right is not None:
        node["right"] = right
    if upper is not None:
        node["upper"] = upper
    return node


def logic(op: str, *args: Any) -> dict[str, Any]:
    return {"type": "logical", "op": op, "args": list(args)}


def row(condition: Any, when: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"kind": "row", "condition": condition}
    if when is not None:
        body["when"] = when
    return body


_counter = iter(range(10**6))


def make_rule(body: dict[str, Any], **overrides: Any) -> Rule:
    n = next(_counter)
    data: dict[str, Any] = {
        "id": f"rul_{n:016x}", "project_id": "prj_1", "version": 1,
        "created_at": datetime(2026, 1, 1), "updated_at": datetime(2026, 1, 1),
        "explanation": "", "name": f"rule {n}", "binding": BINDING, "body": body,
    }
    data.update(overrides)
    return Rule.model_validate(data)


def run(body: dict[str, Any], df: pl.DataFrame, **kw: Any) -> RuleResult:
    return evaluate_rule(make_rule(body), df, **kw)


def bad_rows(body: dict[str, Any], df: pl.DataFrame, **kw: Any) -> list[int]:
    """Row indices of the violations (asserts the rule evaluated without error)."""
    res = run(body, df, **kw)
    assert res.status in ("passed", "violated"), res.error
    return [v.row_index for v in res.violations]
