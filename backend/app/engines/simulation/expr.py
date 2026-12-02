"""Typed expression trees for output variables: validation, vectorised evaluation and rendering.

The tree is structured data (``app.models.simulation.Expr``). It is interpreted node by node over numpy
arrays; nothing is ever passed to ``eval``/``exec`` or compiled from text. Comparisons and logic yield
1.0 / 0.0. A non-finite intermediate (division by zero, overflow, sqrt of a negative) makes the value of
that run undefined (NaN); summaries count such runs separately instead of treating them as numbers.
"""

from __future__ import annotations

import numpy as np

from app.core.errors import ValidationFailed
from app.models.simulation import (MAX_EXPR_DEPTH, MAX_EXPR_NODES, BinaryExpr, CompareExpr, ConstExpr, FuncExpr,
                                   IfExpr, LogicExpr, NegExpr, VarExpr)

_ARITY_ONE = {"abs", "round", "floor", "ceil", "sqrt"}
_CMP_TEXT = {"lt": "<", "le": "<=", "gt": ">", "ge": ">=", "eq": "==", "ne": "!="}


def _children(node) -> list:
    if isinstance(node, BinaryExpr | CompareExpr):
        return [node.left, node.right]
    if isinstance(node, NegExpr):
        return [node.arg]
    if isinstance(node, FuncExpr | LogicExpr):
        return list(node.args)
    if isinstance(node, IfExpr):
        return [node.condition, node.then, node.otherwise]
    return []


def references(node) -> set[str]:
    out: set[str] = set()
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, VarExpr):
            out.add(n.name)
        stack.extend(_children(n))
    return out


def check_expression(node, known: set[str], where: str) -> None:
    """Depth, size, arity and reference checks. ``known`` = names defined before this expression."""
    count = 0
    stack = [(node, 1)]
    while stack:
        n, depth = stack.pop()
        count += 1
        if depth > MAX_EXPR_DEPTH:
            raise ValidationFailed(f"{where}: the expression is nested deeper than {MAX_EXPR_DEPTH} levels",
                                   code="expression_too_deep")
        if count > MAX_EXPR_NODES:
            raise ValidationFailed(f"{where}: the expression has more than {MAX_EXPR_NODES} nodes",
                                   code="expression_too_large")
        if isinstance(n, VarExpr) and n.name not in known:
            raise ValidationFailed(f"{where}: '{n.name}' is not an input or an earlier output",
                                   code="unknown_reference", details={"name": n.name, "where": where})
        if isinstance(n, FuncExpr) and n.name in _ARITY_ONE and len(n.args) != 1:
            raise ValidationFailed(f"{where}: {n.name}() takes exactly one argument", code="invalid_expression")
        if isinstance(n, LogicExpr) and n.op == "not" and len(n.args) != 1:
            raise ValidationFailed(f"{where}: not() takes exactly one argument", code="invalid_expression")
        if isinstance(n, ConstExpr) and not np.isfinite(n.value):
            raise ValidationFailed(f"{where}: constants must be finite", code="invalid_expression")
        stack.extend((c, depth + 1) for c in _children(n))


def evaluate(node, env: dict[str, np.ndarray], size: int) -> np.ndarray:
    """Evaluate over arrays of length ``size``. Callers wrap this in ``np.errstate(all='ignore')``."""
    if isinstance(node, ConstExpr):
        return np.full(size, float(node.value))
    if isinstance(node, VarExpr):
        return env[node.name]
    if isinstance(node, NegExpr):
        return -evaluate(node.arg, env, size)
    if isinstance(node, BinaryExpr):
        a = evaluate(node.left, env, size)
        b = evaluate(node.right, env, size)
        if node.op == "+":
            return a + b
        if node.op == "-":
            return a - b
        if node.op == "*":
            return a * b
        if node.op == "/":
            return np.where(b == 0, np.nan, a / np.where(b == 0, 1.0, b))
        return np.power(a, b)
    if isinstance(node, FuncExpr):
        args = [evaluate(a, env, size) for a in node.args]
        if node.name == "min":
            return np.minimum.reduce(args) if len(args) > 1 else args[0]
        if node.name == "max":
            return np.maximum.reduce(args) if len(args) > 1 else args[0]
        if node.name == "sum":
            return np.add.reduce(args) if len(args) > 1 else args[0]
        x = args[0]
        if node.name == "abs":
            return np.abs(x)
        if node.name == "round":
            return np.round(x)
        if node.name == "floor":
            return np.floor(x)
        if node.name == "ceil":
            return np.ceil(x)
        return np.where(x < 0, np.nan, np.sqrt(np.abs(x)))
    if isinstance(node, CompareExpr):
        a = evaluate(node.left, env, size)
        b = evaluate(node.right, env, size)
        res = {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b, "eq": a == b, "ne": a != b}[node.op]
        return np.where(np.isnan(a) | np.isnan(b), np.nan, res.astype(float))
    if isinstance(node, LogicExpr):
        args = [evaluate(a, env, size) for a in node.args]
        undefined = np.logical_or.reduce([np.isnan(a) for a in args])
        truth = [a != 0 for a in args]
        if node.op == "not":
            res = ~truth[0]
        elif node.op == "and":
            res = np.logical_and.reduce(truth)
        else:
            res = np.logical_or.reduce(truth)
        return np.where(undefined, np.nan, res.astype(float))
    if isinstance(node, IfExpr):
        c = evaluate(node.condition, env, size)
        t = evaluate(node.then, env, size)
        o = evaluate(node.otherwise, env, size)
        return np.where(np.isnan(c), np.nan, np.where(c != 0, t, o))
    raise ValidationFailed("Unknown expression node", code="invalid_expression")


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() and abs(v) < 1e15 else repr(float(v))


_PREC = {"+": 1, "-": 1, "*": 2, "/": 2, "^": 4}


def render(node, parent: int = 0) -> str:
    """Plain formula text (the same syntax the Simulation Lab editor parses)."""
    if isinstance(node, ConstExpr):
        return _num(node.value)
    if isinstance(node, VarExpr):
        return node.name
    if isinstance(node, NegExpr):
        text = "-" + render(node.arg, 3)
        return f"({text})" if parent > 3 else text
    if isinstance(node, BinaryExpr):
        p = _PREC[node.op]
        right_p = p + 1 if node.op in "-/" else p
        if node.op == "^":
            text = f"{render(node.left, p + 1)} ^ {render(node.right, p)}"
        else:
            text = f"{render(node.left, p)} {node.op} {render(node.right, right_p)}"
        return f"({text})" if p < parent else text
    if isinstance(node, FuncExpr):
        return f"{node.name}({', '.join(render(a) for a in node.args)})"
    if isinstance(node, CompareExpr):
        text = f"{render(node.left, 1)} {_CMP_TEXT[node.op]} {render(node.right, 1)}"
        return f"({text})" if parent > 0 else text
    if isinstance(node, LogicExpr):
        return f"{node.op}({', '.join(render(a) for a in node.args)})"
    if isinstance(node, IfExpr):
        return f"if({render(node.condition)}, {render(node.then)}, {render(node.otherwise)})"
    return "?"
