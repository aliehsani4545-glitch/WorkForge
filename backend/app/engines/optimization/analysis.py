"""Analyses around the main solve: infeasibility diagnosis, parametric re-solves, alternative solutions
and the evaluation of a user's baseline solution."""

from __future__ import annotations

import time
from dataclasses import replace

from app.core.errors import ValidationFailed
from app.models.optimization import (AlternativeSolution, AnalysisOptions, BaselineConstraint, BaselineEvaluation,
                                     ChangedValue, ConflictReport, ElasticEntry, ObjectiveValue, ParametricPoint,
                                     ParametricResult, ParametricStudy, SolverSettings)

from .backends import ShouldStop
from .evaluate import combined_value, evaluate
from .forms import build_form
from .model import Compiled, Obj
from .solve import (OPT_TOL, MainOutcome, Route, choose_backend, limits_from, phase1, round_integers, run_main,
                    solve_form)

ELASTIC_TOL = 1e-7


# ---------------------------------------------------------------- infeasibility
def _candidate_name(c: Compiled, cand: int) -> str:
    if cand < len(c.rows):
        return c.rows[cand].name
    return c.alldiff[cand - len(c.rows)][0]


def _feasible(c: Compiled, route: Route, settings: SolverSettings, cands: set[int], time_limit: float,
              should_stop: ShouldStop | None) -> bool | None:
    rows = {x for x in cands if x < len(c.rows)}
    alld = {x - len(c.rows) for x in cands if x >= len(c.rows)}
    form = build_form(c, [], False, hard_subset=rows, alldiff_subset=alld)
    backend = route.backend
    if backend in ("glop", "pdlp") and any(k == "I" for k in form.kinds):
        backend = "scip"
    raw = solve_form(form, backend, limits_from(settings, time_limit, first_feasible=True), should_stop)
    if raw.status == "cancelled":
        raise _Cancelled()
    if raw.status in ("optimal", "feasible"):
        return True
    if raw.status == "infeasible":
        return False
    return None


class _Cancelled(Exception):
    pass


def diagnose(c: Compiled, route: Route, settings: SolverSettings, options: AnalysisOptions, main: MainOutcome,
             should_stop: ShouldStop | None) -> ConflictReport | None:
    try:
        return _diagnose(c, route, settings, options, main, should_stop)
    except _Cancelled:
        return None


def _diagnose(c: Compiled, route: Route, settings: SolverSettings, options: AnalysisOptions, main: MainOutcome,
              should_stop: ShouldStop | None) -> ConflictReport:
    budget = options.conflict_time_limit_seconds
    deadline = time.monotonic() + budget
    notes = ["Variable bounds are always enforced; they are not listed in the conflict set but may take part in it."]
    hard = [i for i, r in enumerate(c.rows) if r.kind == "hard"]
    all_cands = hard + [len(c.rows) + k for k in range(len(c.alldiff))]
    # 1. Elastic relaxation (phase 1): the smallest total violation of the hard constraints.
    if main.elastic is not None and main.elastic_form is not None:
        eform, eraw = main.elastic_form, main.elastic
    else:
        eform, eraw = phase1(c, route, settings, max(0.5, budget / 3), should_stop)
    if eraw.status == "cancelled":
        raise _Cancelled()
    elastic: list[ElasticEntry] = []
    elastic_total = None
    if eraw.status in ("optimal", "feasible") and eraw.x is not None:
        for ri, slacks in eform.elastic_slacks.items():
            rel = sum(eraw.x[s] for s in slacks)
            if rel > ELASTIC_TOL:
                elastic.append(ElasticEntry(name=c.rows[ri].name, relaxation=round(rel, 9)))
        elastic_total = eraw.objective
        if eraw.status == "feasible":
            notes.append("The elastic relaxation was stopped by its time limit, so the total relaxation shown is not "
                         "proven to be the smallest.")
    if c.alldiff:
        notes.append("All-different constraints cannot be relaxed elastically; they stay hard in the relaxation.")
    # 2. Conflict set: CP-SAT assumptions, then a deletion filter.
    method_parts = ["elastic relaxation (minimum total violation)"]
    start: list[int] | None = None
    if route.backend == "cp_sat":
        gform = build_form(c, [], False, guards=True)
        raw = solve_form(gform, "cp_sat", limits_from(settings, max(0.5, budget / 3), first_feasible=True),
                         should_stop, assumptions=True)
        if raw.status == "cancelled":
            raise _Cancelled()
        if raw.status == "infeasible" and raw.core is not None:
            start = sorted(raw.core)
            method_parts.append("CP-SAT sufficient assumptions for infeasibility")
        else:
            notes.append(f"CP-SAT could not produce an assumption core ({raw.status}).")
    if start is None:
        start = all_cands
    complete = False
    if len(start) <= options.max_conflict_constraints:
        method_parts.append("deletion filter")
        current = list(start)
        complete = True
        for cand in list(start):
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                complete = False
                notes.append("The deletion filter ran out of time; the set may not be minimal.")
                break
            trial = [x for x in current if x != cand]
            per_test = max(0.05, min(remaining, budget / max(1, len(start))))
            feas = _feasible(c, route, settings, set(trial), per_test, should_stop)
            if feas is False:
                current = trial
            elif feas is None:
                complete = False
        conflict = current
    elif route.backend == "cp_sat" and start is not all_cands:
        conflict = start
        notes.append(f"The assumption core has {len(start)} constraints, more than the deletion-filter limit "
                     f"({options.max_conflict_constraints}); it is a conflicting subset, not necessarily minimal.")
    else:
        conflict = []
        notes.append(f"The model has {len(start)} hard constraints, more than the deletion-filter limit "
                     f"({options.max_conflict_constraints}); only the elastic relaxation is reported.")
    if complete:
        notes.append("Irreducible: removing any one listed constraint makes the rest feasible (given the bounds).")
    elif conflict:
        notes.append("A conflicting subset, not proven minimal.")
    return ConflictReport(method=" + ".join(method_parts), constraints=[_candidate_name(c, x) for x in conflict],
                          minimal=complete and bool(conflict), elastic=elastic, elastic_total=elastic_total,
                          elastic_status=eraw.status, notes=notes)


# ---------------------------------------------------------------- parametric
def validate_study(c: Compiled, study: ParametricStudy) -> None:
    if study.target == "rhs" and study.constraint not in c.row_index:
        raise ValidationFailed(f"Parametric study: unknown constraint '{study.constraint}'", code="invalid_study")
    if study.target == "objective_coef" and study.objective not in {o.name for o in c.objectives}:
        raise ValidationFailed(f"Parametric study: unknown objective '{study.objective}'", code="invalid_study")
    if study.target != "rhs" and study.var not in c.index:
        raise ValidationFailed(f"Parametric study: unknown variable '{study.var}'", code="invalid_study")


def _with_value(c: Compiled, study: ParametricStudy, value: float) -> tuple[Compiled, float | None]:
    if study.target == "rhs":
        ri = c.row_index[study.constraint]  # type: ignore[index]
        rows = list(c.rows)
        base = rows[ri].rhs
        rows[ri] = replace(rows[ri], rhs=value)
        return c.copy_with(rows=rows), base
    vi = c.index[study.var]  # type: ignore[index]
    if study.target in ("lower_bound", "upper_bound"):
        lb, ub = list(c.lb), list(c.ub)
        if study.target == "lower_bound":
            base, lb[vi] = lb[vi], value
        else:
            base, ub[vi] = ub[vi], value
        return c.copy_with(lb=lb, ub=ub), base
    objs: list[Obj] = []
    base = None
    for o in c.objectives:
        if o.name == study.objective:
            idx, coef = list(o.idx), list(o.coef)
            if vi in idx:
                base = coef[idx.index(vi)]
                coef[idx.index(vi)] = value
            else:
                base = 0.0
                idx.append(vi)
                coef.append(value)
            o = replace(o, idx=idx, coef=coef)
        objs.append(o)
    return c.copy_with(objectives=objs), base


def parametric(c: Compiled, settings: SolverSettings, study: ParametricStudy, time_limit: float,
               should_stop: ShouldStop | None, label_of) -> ParametricResult:  # noqa: ANN001
    points: list[ParametricPoint] = []
    base_value = None
    per_point = max(0.2, time_limit / len(study.values))
    for value in study.values:
        c2, base_value = _with_value(c, study, value)
        lb, ub = c2.lb, c2.ub
        if any(lo is not None and hi is not None and lo > hi for lo, hi in zip(lb, ub, strict=True)):
            points.append(ParametricPoint(value=value, status="invalid", label="invalid bounds", objective=None,
                                          best_bound=None))
            continue
        try:
            route = choose_backend(c2, settings)
        except ValidationFailed as exc:
            points.append(ParametricPoint(value=value, status="invalid", label=exc.message[:200], objective=None,
                                          best_bound=None))
            continue
        out = run_main(c2, settings, route, per_point, should_stop)
        if out.status == "cancelled":
            raise _Cancelled()
        s0 = out.stages[0] if out.stages else None
        points.append(ParametricPoint(value=value, status=out.status, label=label_of(out, c2),
                                      objective=s0.objective if s0 and out.x_user is not None else None,
                                      best_bound=s0.bound if s0 else None))
    return ParametricResult(study=study, base_value=base_value, points=points)


# ---------------------------------------------------------------- alternatives
def alternatives(c: Compiled, settings: SolverSettings, route: Route, main: MainOutcome, count: int, tol: float,
                 time_limit: float, should_stop: ShouldStop | None) -> tuple[list[AlternativeSolution], str]:
    if main.x_user is None or main.x_form is None or not main.stages:
        return [], "No alternatives: the main solve found no solution."
    user_int = [i for i in range(c.n) if c.kinds[i] != "continuous"]
    if not user_int:
        return [], ("Alternatives are enumerated over integer and binary variables only; this model is continuous "
                    "(a linear program can have infinitely many optimal points).")
    if route.backend == "cp_sat":
        ng_vars = user_int
        method = "CP-SAT no-good constraints over all integer variables"
    else:
        ng_vars = [i for i in user_int if c.lb[i] is not None and c.ub[i] is not None and c.lb[i] >= 0
                   and c.ub[i] <= 1]
        method = f"{route.backend.upper()} no-good cuts over the binary variables"
        if not ng_vars:
            return [], "Alternatives with SCIP/CBC use no-good cuts on binary variables; this model has none."
    last = main.stages[-1]
    base_form = build_form(c, last.stage.objs, last.stage.include_penalty, fixes=list(main.fixes))
    z = last.raw.objective
    fixes = list(main.fixes)
    if base_form.has_objective and z is not None:
        slack = tol * abs(z) if route.backend == "cp_sat" else max(OPT_TOL * max(1.0, abs(z)), tol * abs(z))
        coefs = dict(zip(base_form.obj_idx, base_form.obj_coef, strict=True))
        fixes.append((coefs, z - base_form.obj_const + slack))
    form = build_form(c, last.stage.objs, last.stage.include_penalty, fixes=fixes)
    nogoods = [[(i, main.x_form[i]) for i in ng_vars]]
    out: list[AlternativeSolution] = []
    deadline = time.monotonic() + time_limit
    main_ev = evaluate(c, list(main.x_user))
    _s, main_obj = combined_value(c, main_ev, priority=main.stages[0].stage.priority if len(main.stages) > 1 else None,
                                  include_penalty=main.stages[0].stage.include_penalty)
    note = method + "."
    for rank in range(1, count + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            note += f" Stopped after {len(out)} alternative(s): time budget used."
            break
        form.nogoods = list(nogoods)
        raw = solve_form(form, route.backend, limits_from(settings, remaining / (count - rank + 1), first_feasible=False),
                         should_stop)
        if raw.status == "cancelled":
            raise _Cancelled()
        if raw.status == "infeasible":
            note += (f" No further distinct solution exists within the objective window (proven), after {len(out)} "
                     "alternative(s).")
            break
        if raw.status not in ("optimal", "feasible") or raw.x is None:
            note += f" Search stopped ({raw.status}) after {len(out)} alternative(s)."
            break
        x = round_integers(form.kinds, raw.x)
        nogoods.append([(i, x[i]) for i in ng_vars])
        xu = x[:c.n]
        ev = evaluate(c, list(xu))
        _s, obj = combined_value(c, ev, priority=main.stages[0].stage.priority if len(main.stages) > 1 else None,
                                 include_penalty=main.stages[0].stage.include_penalty)
        same = main_obj is not None and obj is not None and abs(obj - main_obj) <= OPT_TOL * max(1.0, abs(main_obj))
        if main.proven_optimal and same:
            label = "alternative optimal (same proven optimal objective)"
        elif main.proven_optimal:
            label = f"near-optimal (within {tol:.2%} of the proven optimum)"
        else:
            label = "within the window of the incumbent (optimality unproven)"
        changed = [ChangedValue(var=c.names[i], main=main.x_user[i], alternative=xu[i])
                   for i in range(c.n) if abs(main.x_user[i] - xu[i]) > 1e-9][:500]
        values = {c.names[i]: xu[i] for i in range(c.n) if xu[i] != 0}
        out.append(AlternativeSolution(rank=rank, objective=obj, label=label, changed=changed, values=values))
    return out, note


# ---------------------------------------------------------------- baseline
def evaluate_baseline(c: Compiled, values: dict[str, float], optimized: tuple[str | None, float | None],
                      x_opt: list[float] | None) -> BaselineEvaluation:
    unknown = sorted(k for k in values if k not in c.index)
    x: list[float | None] = [values.get(n) for n in c.names]
    ev = evaluate(c, x)
    constraints = [BaselineConstraint(name=r.name, kind=r.kind, activity=e.activity, violation=e.violation,
                                      penalty=e.penalty) for r, e in zip(c.rows, ev.rows, strict=True)]
    objectives = [ObjectiveValue(name=o.name, label=o.label, sense=o.sense, weight=o.weight, priority=o.priority,
                                 value=v) for o, v in zip(c.objectives, ev.objective_values, strict=True)]
    multi_level = c.model.multi_objective == "lexicographic" and len({o.priority for o in c.objectives}) > 1
    prio = min((o.priority for o in c.objectives), default=None) if multi_level else None
    sense, comb = combined_value(c, ev, priority=prio)
    opt_sense, opt_val = optimized
    improvement = None
    if comb is not None and opt_val is not None and sense is not None:
        improvement = (comb - opt_val) if sense == "minimize" else (opt_val - comb)
    changed = None
    if x_opt is not None and not ev.missing:
        changed = sum(1 for a, b in zip(x, x_opt, strict=True) if a is not None and abs(a - b) > 1e-9)
    hard_count = None if ev.missing else len(ev.hard_violations) + len(ev.alldiff_violations)
    return BaselineEvaluation(
        feasible=ev.hard_feasible, missing_vars=[c.names[i] for i in ev.missing][:1000], unknown_vars=unknown[:1000],
        bound_violations=[c.names[i] for i in ev.bound_violations][:1000],
        integrality_violations=[c.names[i] for i in ev.integrality_violations][:1000],
        constraints=constraints, hard_violation_count=hard_count, soft_penalty=ev.penalty, objectives=objectives,
        combined_objective=comb, optimized_combined_objective=opt_val, improvement=improvement, changed_vars=changed)
