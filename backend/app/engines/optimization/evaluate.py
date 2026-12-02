"""Independent evaluator: pure Python, no solver.

Given values for the model's variables it computes every constraint's activity, slack and violation,
bound and integrality checks, objective values and soft-constraint penalties. It checks every solver
solution and evaluates a user's baseline solution under exactly the same model.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Compiled, Row, combine

ABS_TOL = 1e-6
REL_TOL = 1e-6
INT_TOL = 1e-6


def row_tolerance(row: Row, x: list[float | None]) -> float:
    scale = abs(row.rhs)
    for i, a in zip(row.idx, row.coef, strict=True):
        v = x[i]
        if v is not None:
            scale = max(scale, abs(a * v))
    return ABS_TOL + REL_TOL * scale


def violation(sense: str, activity: float, rhs: float) -> float:
    if sense == "le":
        return max(0.0, activity - rhs)
    if sense == "ge":
        return max(0.0, rhs - activity)
    return abs(activity - rhs)


def slack(sense: str, activity: float, rhs: float) -> float:
    if sense == "le":
        return rhs - activity
    if sense == "ge":
        return activity - rhs
    return -abs(activity - rhs)


@dataclass
class RowEval:
    activity: float | None
    slack: float | None
    violation: float | None
    violated: bool | None
    binding: bool
    penalty: float | None


@dataclass
class Evaluation:
    rows: list[RowEval]
    missing: list[int]
    bound_violations: list[int]
    integrality_violations: list[int]
    alldiff_violations: list[str]
    objective_values: list[float | None]
    penalty: float | None
    hard_violations: list[int] = field(default_factory=list)
    max_hard_violation: float = 0.0

    @property
    def hard_feasible(self) -> bool | None:
        if self.missing:
            return None
        return not (self.hard_violations or self.bound_violations or self.integrality_violations
                    or self.alldiff_violations)


def evaluate(c: Compiled, x: list[float | None]) -> Evaluation:
    missing = [i for i, v in enumerate(x) if v is None]
    bounds: list[int] = []
    integ: list[int] = []
    for i, v in enumerate(x):
        if v is None:
            continue
        tol = ABS_TOL + REL_TOL * abs(v)
        lo, hi = c.lb[i], c.ub[i]
        if (lo is not None and v < lo - tol) or (hi is not None and v > hi + tol):
            bounds.append(i)
        if c.kinds[i] != "continuous" and abs(v - round(v)) > INT_TOL:
            integ.append(i)
    rows: list[RowEval] = []
    hard: list[int] = []
    max_hard = 0.0
    pen_total: float | None = 0.0
    for ri, r in enumerate(c.rows):
        if any(x[i] is None for i in r.idx):
            rows.append(RowEval(None, None, None, None, False, None))
            if r.kind == "soft":
                pen_total = None
            continue
        act = sum(a * x[i] for i, a in zip(r.idx, r.coef, strict=True))  # type: ignore[operator]
        tol = row_tolerance(r, x)
        viol = violation(r.sense, act, r.rhs)
        violated = viol > tol
        sl = slack(r.sense, act, r.rhs)
        binding = abs(act - r.rhs) <= tol
        if r.kind == "soft":
            pen = (r.weight * viol if r.penalty == "per_unit" else (r.weight if violated else 0.0)) if violated else 0.0
            if pen_total is not None:
                pen_total += pen
        else:
            pen = 0.0
            if violated:
                hard.append(ri)
                max_hard = max(max_hard, viol)
        rows.append(RowEval(act, sl, viol if violated else 0.0, violated, binding, pen))
    alld: list[str] = []
    for name, idx in c.alldiff:
        vals = [x[i] for i in idx]
        if any(v is None for v in vals):
            continue
        rounded = [round(v) for v in vals]  # type: ignore[arg-type]
        if len(set(rounded)) != len(rounded):
            alld.append(name)
    objs: list[float | None] = []
    for o in c.objectives:
        if any(x[i] is None for i in o.idx):
            objs.append(None)
        else:
            objs.append(o.constant + sum(a * x[i] for i, a in zip(o.idx, o.coef, strict=True)))  # type: ignore[operator]
    return Evaluation(rows=rows, missing=missing, bound_violations=bounds, integrality_violations=integ,
                      alldiff_violations=alld, objective_values=objs, penalty=pen_total, hard_violations=hard,
                      max_hard_violation=max_hard)


def combined_value(c: Compiled, ev: Evaluation, priority: int | None = None,
                   include_penalty: bool = True) -> tuple[str | None, float | None]:
    """Combined objective of all objectives (or of one lexicographic level) plus the soft penalty."""
    has_soft = any(r.kind == "soft" for r in c.rows)
    pairs = [(o, v) for o, v in zip(c.objectives, ev.objective_values, strict=True)
             if priority is None or o.priority == priority]
    return combine([p[0] for p in pairs], [p[1] for p in pairs], ev.penalty, include_penalty and has_soft)
