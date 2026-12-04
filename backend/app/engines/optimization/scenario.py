"""Apply reviewer-proposed edits (``OptimizationChange``) to a saved optimization model. Pure functions.

Every change must name something that exists in the model; nothing is guessed or created except an objective
coefficient for a variable that the objective did not use yet. The edited model is validated again, so a bound
change that leaves a variable without a feasible value is refused with the model's own message.
"""

from __future__ import annotations

from pydantic import ValidationError

from app.core.errors import ValidationFailed
from app.models.optimization import OptimizationChange, OptimizationModel, Term

CHANGE_KINDS: list[dict[str, object]] = [
    {"kind": "set_rhs", "fields": ["constraint", "value"],
     "description": "Set the right-hand side of a constraint (by its name in the model)."},
    {"kind": "remove_constraint", "fields": ["constraint"],
     "description": "Drop a constraint (by its name in the model)."},
    {"kind": "set_lower_bound", "fields": ["variable", "value"],
     "description": "Set the lower bound of a variable definition, for all its members; null = unbounded."},
    {"kind": "set_upper_bound", "fields": ["variable", "value"],
     "description": "Set the upper bound of a variable definition, for all its members; null = unbounded."},
    {"kind": "set_objective_coef", "fields": ["objective", "var", "value"],
     "description": "Set the coefficient of one variable (e.g. x[A]) in one objective; added if the objective did "
                    "not use it."},
]


def fit_problems(model: OptimizationModel, changes: list[OptimizationChange]) -> list[str]:
    """Changes that name something the model does not have."""
    cons = {c.name for c in model.constraints}
    vars_ = {v.name for v in model.variables}
    expanded = set(model.expanded_variable_names())
    objs = {o.name for o in model.objectives}
    out: list[str] = []
    for n, ch in enumerate(changes):
        if ch.kind in ("set_rhs", "remove_constraint") and ch.constraint not in cons:
            out.append(f"change {n}: constraint {ch.constraint!r} is not in the model")
        if ch.kind in ("set_lower_bound", "set_upper_bound") and ch.variable not in vars_:
            out.append(f"change {n}: variable definition {ch.variable!r} is not in the model")
        if ch.kind == "set_objective_coef":
            if ch.objective not in objs:
                out.append(f"change {n}: objective {ch.objective!r} is not in the model")
            if ch.var not in expanded:
                out.append(f"change {n}: variable {ch.var!r} is not in the model")
    return out


def apply_changes(model: OptimizationModel, changes: list[OptimizationChange]) -> tuple[OptimizationModel, list[str]]:
    """(edited copy, one plain description per change). Raises ValidationFailed when a change does not fit."""
    problems = fit_problems(model, changes)
    if not changes or problems:
        raise ValidationFailed("The proposed changes do not fit the model", code="invalid_proposal",
                               details={"problems": problems[:20] or ["no changes"]})
    data = model.model_copy(deep=True)
    notes: list[str] = []
    for ch in changes:
        if ch.kind == "set_rhs":
            c = next(c for c in data.constraints if c.name == ch.constraint)
            notes.append(f"constraint {c.name}: right-hand side {c.rhs:g} -> {ch.value:g}")
            c.rhs = float(ch.value)  # type: ignore[arg-type]
        elif ch.kind == "remove_constraint":
            data.constraints = [c for c in data.constraints if c.name != ch.constraint]
            notes.append(f"constraint {ch.constraint}: removed")
        elif ch.kind in ("set_lower_bound", "set_upper_bound"):
            v = next(v for v in data.variables if v.name == ch.variable)
            attr = "lower" if ch.kind == "set_lower_bound" else "upper"
            notes.append(f"variable {v.name}: {attr} bound {getattr(v, attr)} -> {ch.value}")
            setattr(v, attr, ch.value)
        else:
            o = next(o for o in data.objectives if o.name == ch.objective)
            t = next((t for t in o.terms if t.var == ch.var), None)
            if t is None:
                o.terms.append(Term(var=ch.var, coef=float(ch.value)))  # type: ignore[arg-type]
                notes.append(f"objective {o.name}: coefficient of {ch.var} 0 (absent) -> {ch.value:g}")
            else:
                notes.append(f"objective {o.name}: coefficient of {ch.var} {t.coef:g} -> {ch.value:g}")
                t.coef = float(ch.value)  # type: ignore[arg-type]
    try:
        edited = OptimizationModel.model_validate(data.model_dump(mode="json"))
    except ValidationError as exc:
        raise ValidationFailed("The edited model is not valid", code="invalid_proposal",
                               details={"problems": [e["msg"] for e in exc.errors()[:20]]}) from None
    return edited, notes
