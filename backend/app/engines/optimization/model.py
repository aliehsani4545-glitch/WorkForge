"""Compiled, index-based view of an :class:`OptimizationModel`.

Variable families are expanded to flat variables (``x[i,j]``); every term refers to a variable by
position. Bounds are normalised: binaries live in [0, 1]; integer bounds are rounded inwards.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, replace

from app.models.optimization import OptimizationModel


@dataclass
class Row:
    name: str
    label: str | None
    group: str | None
    kind: str  # hard | soft
    sense: str  # le | ge | eq
    rhs: float
    idx: list[int]
    coef: list[float]
    weight: float = 1.0
    penalty: str = "per_unit"


@dataclass
class Obj:
    name: str
    label: str | None
    sense: str  # minimize | maximize
    idx: list[int]
    coef: list[float]
    constant: float
    weight: float
    priority: int


@dataclass
class Compiled:
    model: OptimizationModel
    names: list[str]
    labels: list[str | None]
    kinds: list[str]  # continuous | integer | binary
    lb: list[float | None]
    ub: list[float | None]
    index: dict[str, int]
    rows: list[Row]
    alldiff: list[tuple[str, list[int]]]
    objectives: list[Obj]
    row_index: dict[str, int] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.names)

    def is_integral_var(self, i: int) -> bool:
        return self.kinds[i] != "continuous"

    def problem_class(self) -> str:
        has_int = any(k != "continuous" for k in self.kinds)
        has_cont = any(k == "continuous" for k in self.kinds)
        has_soft = any(r.kind == "soft" for r in self.rows)
        if not self.objectives and not has_soft:
            return "CSP"
        if has_int and has_cont:
            return "MIP"
        if has_int:
            return "IP"
        if any(r.kind == "soft" and r.penalty == "per_violation" for r in self.rows):
            return "MIP"
        return "LP"

    def copy_with(self, **changes: object) -> Compiled:
        return replace(self, **changes)  # type: ignore[arg-type]


def _int_bound(value: float | None, up: bool) -> float | None:
    if value is None:
        return None
    return float(math.floor(value + 1e-9)) if up else float(math.ceil(value - 1e-9))


def compile_model(model: OptimizationModel) -> Compiled:
    sets = {s.name: s for s in model.sets}
    names: list[str] = []
    labels: list[str | None] = []
    kinds: list[str] = []
    lb: list[float | None] = []
    ub: list[float | None] = []
    for v in model.variables:
        base = v.label or v.name
        if v.kind == "binary":
            lo = max(0.0, v.lower if v.lower is not None else 0.0)
            hi = min(1.0, v.upper if v.upper is not None else 1.0)
            lo, hi = float(math.ceil(lo - 1e-9)), float(math.floor(hi + 1e-9))
        elif v.kind == "integer":
            lo, hi = _int_bound(v.lower, False), _int_bound(v.upper, True)  # type: ignore[assignment]
        else:
            lo, hi = v.lower, v.upper  # type: ignore[assignment]
        if not v.index_sets:
            entries = [(v.name, v.label)]
        elif len(v.index_sets) == 1:
            s = sets[v.index_sets[0]]
            entries = [(f"{v.name}[{m.id}]", f"{base} {m.label or m.id}") for m in s.members]
        else:
            s1, s2 = sets[v.index_sets[0]], sets[v.index_sets[1]]
            entries = [(f"{v.name}[{a.id},{b.id}]", f"{base} {a.label or a.id} / {b.label or b.id}")
                       for a in s1.members for b in s2.members]
        for nm, lab in entries:
            names.append(nm)
            labels.append(lab)
            kinds.append(v.kind)
            lb.append(lo)
            ub.append(hi)
    index = {nm: i for i, nm in enumerate(names)}
    rows = [Row(name=c.name, label=c.label, group=c.group, kind=c.kind, sense=c.sense, rhs=float(c.rhs),
                idx=[index[t.var] for t in c.terms], coef=[float(t.coef) for t in c.terms],
                weight=float(c.weight), penalty=c.penalty) for c in model.constraints]
    alldiff = [(a.name, [index[r] for r in a.vars]) for a in model.all_different]
    objectives = [Obj(name=o.name, label=o.label, sense=o.sense, idx=[index[t.var] for t in o.terms],
                      coef=[float(t.coef) for t in o.terms], constant=float(o.constant), weight=float(o.weight),
                      priority=o.priority) for o in model.objectives]
    return Compiled(model=model, names=names, labels=labels, kinds=kinds, lb=lb, ub=ub, index=index, rows=rows,
                    alldiff=alldiff, objectives=objectives, row_index={r.name: i for i, r in enumerate(rows)})


def fingerprint_model(model: OptimizationModel) -> str:
    text = json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def activity_bounds(c: Compiled, idx: list[int], coef: list[float]) -> tuple[float | None, float | None]:
    lo: float | None = 0.0
    hi: float | None = 0.0
    for i, a in zip(idx, coef, strict=True):
        vlo, vhi = c.lb[i], c.ub[i]
        if a > 0:
            lo = None if lo is None or vlo is None else lo + a * vlo
            hi = None if hi is None or vhi is None else hi + a * vhi
        elif a < 0:
            lo = None if lo is None or vhi is None else lo + a * vhi
            hi = None if hi is None or vlo is None else hi + a * vlo
    return lo, hi


def combined_sense(objs: list[Obj], include_penalty: bool) -> str | None:
    """Sense of a combination of objectives: their common sense, or minimize for mixed senses."""
    if not objs:
        return "minimize" if include_penalty else None
    senses = {o.sense for o in objs}
    return senses.pop() if len(senses) == 1 else "minimize"


def combine(objs: list[Obj], values: list[float | None], penalty: float | None,
            include_penalty: bool) -> tuple[str | None, float | None]:
    """Combined objective in its own sense: sum(weight x value), minus (maximize) or plus (minimize) the
    soft penalty. Mixed senses are combined as minimize sum(weight x sign x value) + penalty."""
    sense = combined_sense(objs, include_penalty)
    if sense is None:
        return None, None
    if any(v is None for v in values) or (include_penalty and penalty is None):
        return sense, None
    pen = penalty if include_penalty and penalty is not None else 0.0
    same = len({o.sense for o in objs}) <= 1
    total = 0.0
    for o, v in zip(objs, values, strict=True):
        assert v is not None
        sign = 1.0 if same or o.sense == "minimize" else -1.0
        total += o.weight * sign * v
    total += -pen if sense == "maximize" else pen
    return sense, total
