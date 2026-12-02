"""Solver-neutral formulation: the compiled model plus auxiliary variables, in minimisation form.

Soft constraints become elastic rows: ``per_unit`` adds slack >= 0 costing ``weight`` per unit,
``per_violation`` adds a 0/1 indicator with a big-M derived from the variable bounds. Lexicographic
fixes, no-good cuts and the elastic (phase-1) relaxation used for infeasibility diagnosis are added here
too, so every backend solves exactly the same formulation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.core.errors import ValidationFailed

from .model import Compiled, Obj, activity_bounds, combined_sense

CP_SAT_MAX_SCALE = 10 ** 6
CP_SAT_MAX_MAGNITUDE = 2 ** 53


@dataclass
class FRow:
    idx: list[int]
    coef: list[float]
    lo: float | None
    hi: float | None
    tag: str
    guard: int | None = None  # candidate number for assumption-based diagnosis


@dataclass
class Form:
    kinds: list[str]  # "C" | "I"
    lb: list[float | None]
    ub: list[float | None]
    rows: list[FRow]
    obj_idx: list[int]
    obj_coef: list[float]
    obj_const: float
    n_user: int
    alldiff: list[tuple[str, list[int], int | None]] = field(default_factory=list)
    nogoods: list[list[tuple[int, float]]] = field(default_factory=list)
    sign: float = 1.0  # internal (minimised) = sign x combined objective
    sense: str | None = None
    elastic_slacks: dict[int, list[int]] = field(default_factory=dict)  # row index -> slack variable indices

    def add_var(self, kind: str, lo: float | None, hi: float | None) -> int:
        self.kinds.append(kind)
        self.lb.append(lo)
        self.ub.append(hi)
        return len(self.kinds) - 1

    @property
    def has_objective(self) -> bool:
        return bool(self.obj_idx)

    def is_integer_program(self) -> bool:
        return all(k == "I" for k in self.kinds)


def _integral(values: list[float]) -> bool:
    return all(abs(v - round(v)) <= 1e-9 for v in values)


def objective_terms(objs: list[Obj], include_penalty: bool) -> tuple[str | None, float, dict[int, float], float]:
    """(sense, sign, coefficients over user variables, constant) of the internal minimised objective."""
    sense = combined_sense(objs, include_penalty)
    if sense is None:
        return None, 1.0, {}, 0.0
    sign = -1.0 if sense == "maximize" else 1.0
    same = len({o.sense for o in objs}) <= 1
    coefs: dict[int, float] = {}
    const = 0.0
    for o in objs:
        s = 1.0 if same or o.sense == "minimize" else -1.0
        f = sign * s * o.weight
        for i, a in zip(o.idx, o.coef, strict=True):
            coefs[i] = coefs.get(i, 0.0) + f * a
        const += f * o.constant
    return sense, sign, coefs, const


def build_form(c: Compiled, objs: list[Obj], include_penalty: bool, *,
               fixes: list[tuple[dict[int, float], float]] | None = None,
               hard_subset: set[int] | None = None, alldiff_subset: set[int] | None = None,
               elastic: bool = False, guards: bool = False) -> Form:
    """Build the formulation.

    ``fixes``: rows ``sum(coef x var) <= hi`` over form variables (lexicographic levels, alternatives).
    ``hard_subset`` / ``alldiff_subset``: keep only these hard rows / all-different groups (diagnosis).
    ``elastic``: phase-1 relaxation: every kept hard row gets slack, the objective is total slack and
    soft constraints are dropped. ``guards``: tag each hard row and all-different with a candidate number.
    """
    has_soft = any(r.kind == "soft" for r in c.rows)
    form = Form(kinds=["I" if k != "continuous" else "C" for k in c.kinds], lb=list(c.lb), ub=list(c.ub), rows=[],
                obj_idx=[], obj_coef=[], obj_const=0.0, n_user=c.n)
    obj: dict[int, float] = {}
    if not elastic:
        sense, sign, coefs, const = objective_terms(objs, include_penalty and has_soft)
        form.sense, form.sign = sense, sign
        obj.update(coefs)
        form.obj_const = const
    for ri, r in enumerate(c.rows):
        if r.kind == "hard":
            if hard_subset is not None and ri not in hard_subset:
                continue
            lo = r.rhs if r.sense in ("ge", "eq") else None
            hi = r.rhs if r.sense in ("le", "eq") else None
            idx, coef = list(r.idx), list(r.coef)
            if elastic:
                integral = _integral(r.coef) and _integral([r.rhs]) and all(k != "continuous" for k in
                                                                         (c.kinds[i] for i in r.idx))
                kind = "I" if integral else "C"
                amin, amax = activity_bounds(c, r.idx, r.coef)
                slacks: list[int] = []
                if r.sense in ("le", "eq"):
                    s = form.add_var(kind, 0.0, None if amax is None else max(0.0, amax - r.rhs))
                    idx.append(s)
                    coef.append(-1.0)
                    slacks.append(s)
                if r.sense in ("ge", "eq"):
                    s = form.add_var(kind, 0.0, None if amin is None else max(0.0, r.rhs - amin))
                    idx.append(s)
                    coef.append(1.0)
                    slacks.append(s)
                for s in slacks:
                    obj[s] = 1.0
                form.elastic_slacks[ri] = slacks
            form.rows.append(FRow(idx, coef, lo, hi, f"hard:{ri}", guard=ri if guards else None))
            continue
        if elastic:
            continue
        weight = r.weight if include_penalty else 0.0
        amin, amax = activity_bounds(c, r.idx, r.coef)
        if r.penalty == "per_unit":
            integral = _integral(r.coef) and _integral([r.rhs]) and all(c.kinds[i] != "continuous" for i in r.idx)
            kind = "I" if integral else "C"
            idx, coef = list(r.idx), list(r.coef)
            if r.sense in ("le", "eq"):
                s = form.add_var(kind, 0.0, None if amax is None else max(0.0, amax - r.rhs))
                idx.append(s)
                coef.append(-1.0)
                if weight:
                    obj[s] = obj.get(s, 0.0) + weight
            if r.sense in ("ge", "eq"):
                s = form.add_var(kind, 0.0, None if amin is None else max(0.0, r.rhs - amin))
                idx.append(s)
                coef.append(1.0)
                if weight:
                    obj[s] = obj.get(s, 0.0) + weight
            lo = r.rhs if r.sense in ("ge", "eq") else None
            hi = r.rhs if r.sense in ("le", "eq") else None
            form.rows.append(FRow(idx, coef, lo, hi, f"soft:{ri}"))
        else:
            need_up = r.sense in ("le", "eq") and (amax is None or amax > r.rhs)
            need_down = r.sense in ("ge", "eq") and (amin is None or amin < r.rhs)
            if not (need_up or need_down):
                continue  # the bounds already guarantee the constraint
            if (need_up and amax is None) or (need_down and amin is None):
                raise ValidationFailed(
                    f"Soft constraint '{r.name}' uses a per-violation penalty, which needs finite bounds on all of "
                    "its variables", code="unbounded_soft_constraint", details={"constraint": r.name})
            v = form.add_var("I", 0.0, 1.0)
            if weight:
                obj[v] = obj.get(v, 0.0) + weight
            if need_up:
                assert amax is not None
                form.rows.append(FRow([*r.idx, v], [*r.coef, -(amax - r.rhs)], None, r.rhs, f"soft:{ri}"))
            if need_down:
                assert amin is not None
                form.rows.append(FRow([*r.idx, v], [*r.coef, r.rhs - amin], r.rhs, None, f"soft:{ri}"))
    for k, (name, idx) in enumerate(c.alldiff):
        if alldiff_subset is not None and k not in alldiff_subset:
            continue
        form.alldiff.append((name, idx, len(c.rows) + k if guards else None))
    for j, (coefs, hi) in enumerate(fixes or []):
        form.rows.append(FRow(list(coefs.keys()), list(coefs.values()), None, hi, f"fix:{j}"))
    items = [(i, a) for i, a in obj.items() if a != 0.0]
    form.obj_idx = [i for i, _ in items]
    form.obj_coef = [a for _, a in items]
    return form


def internal_objective_coefs(form: Form) -> dict[int, float]:
    return dict(zip(form.obj_idx, form.obj_coef, strict=True))


# ---------------------------------------------------------------- CP-SAT compatibility
def decimal_scale(values: list[float]) -> int | None:
    """Smallest power of ten (<= 10^6) that makes every value integral, or None."""
    scale = 1
    while scale <= CP_SAT_MAX_SCALE:
        if all(abs(v * scale - round(v * scale)) <= 1e-9 * max(1.0, abs(v * scale)) for v in values):
            return scale
        scale *= 10
    return None


@dataclass
class CpSatPlan:
    ok: bool
    reason: str
    row_scales: list[int] = field(default_factory=list)
    obj_scale: int = 1


def cp_sat_plan(form: Form) -> CpSatPlan:
    """Whether CP-SAT can solve the formulation exactly, and the integer scaling it needs."""
    for i, k in enumerate(form.kinds):
        if k != "I":
            return CpSatPlan(False, "it has continuous variables (or continuous slack on fractional soft constraints)")
        if form.lb[i] is None or form.ub[i] is None:
            return CpSatPlan(False, "an integer variable has an infinite bound (CP-SAT needs finite domains)")
    max_abs = max([max(abs(form.lb[i]), abs(form.ub[i])) for i in range(len(form.kinds))] or [0.0])  # type: ignore[arg-type]
    scales: list[int] = []
    for r in form.rows:
        s = decimal_scale(r.coef)
        if s is None:
            return CpSatPlan(False, "a constraint coefficient is not a decimal with at most 6 digits after the point")
        if sum(abs(a) * s for a in r.coef) * max(1.0, max_abs) > CP_SAT_MAX_MAGNITUDE:
            return CpSatPlan(False, "constraint coefficients times variable bounds exceed CP-SAT's exact integer range")
        scales.append(s)
    so = decimal_scale(form.obj_coef + [form.obj_const]) if form.obj_idx else 1
    if so is None:
        return CpSatPlan(False, "an objective coefficient (weight x coefficient) is not a decimal with at most 6 digits")
    if form.obj_idx and sum(abs(a) * so for a in form.obj_coef) * max(1.0, max_abs) > CP_SAT_MAX_MAGNITUDE:
        return CpSatPlan(False, "objective coefficients times variable bounds exceed CP-SAT's exact integer range")
    return CpSatPlan(True, "", scales, so)


def floor_eps(v: float) -> int:
    return math.floor(v + 1e-9)


def ceil_eps(v: float) -> int:
    return math.ceil(v - 1e-9)
