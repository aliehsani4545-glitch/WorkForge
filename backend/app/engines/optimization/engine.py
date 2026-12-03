"""Optimization Lab engine: model in, honest result out.

``optimize`` validates and compiles the model, routes it to a backend, runs the main solve (weighted sum
or lexicographic levels), re-checks the solution with the independent evaluator, and runs the requested
analyses (infeasibility diagnosis, sensitivity, parametric re-solves, alternatives, baseline comparison).
Pure function of its inputs: no storage, no HTTP. Cancellation through ``should_stop``.
"""

from __future__ import annotations

from collections.abc import Callable

from app.core.errors import ValidationFailed

from app.models.optimization import (AnalysisOptions, ConstraintReport, Explanation, ModelSummary, ObjectiveValue,
                                     OptimizationModel, OptimizationResultPayload, Quality, SensitivityReport,
                                     SolverSettings, StageReport, VariableValue, Verification)

from .analysis import _Cancelled, alternatives, diagnose, evaluate_baseline, parametric, validate_study
from .backends import ShouldStop
from .evaluate import Evaluation, combined_value, evaluate
from .model import Compiled, compile_model, fingerprint_model
from .solve import MainOutcome, Route, choose_backend, rel_gap, run_main
from .tradeoff import tradeoff

ENGINE_VERSION = "1.0"
Progress = Callable[[float, str], None]

BACKEND_NAMES = {"cp_sat": "CP-SAT", "glop": "GLOP (simplex LP)", "pdlp": "PDLP (first-order LP)",
                 "scip": "SCIP (branch and bound MIP)", "cbc": "CBC (branch and bound MIP)",
                 "highs": "HiGHS from SciPy (LP and MIP)"}


class OptimizationCancelled(Exception):
    """The caller asked to stop; nothing should be stored."""


def label_of(out: MainOutcome, c: Compiled) -> str:
    if out.status == "optimal":
        return "feasible" if c.problem_class() == "CSP" else "optimal"
    if out.status == "feasible":
        if out.approximate:
            return "approximate"
        if out.heuristic:
            return "heuristic"
        return "feasible"
    if out.status in ("infeasible", "unbounded"):
        return out.status
    return "no_solution"


def _fmt(v: float | None) -> str:
    if v is None:
        return "unknown"
    if abs(v - round(v)) < 1e-9 and abs(v) < 1e15:
        return f"{int(round(v)):,}"
    return f"{v:,.6g}"


def _summary(c: Compiled) -> ModelSummary:
    return ModelSummary(
        variables=c.n, continuous=sum(k == "continuous" for k in c.kinds),
        integer=sum(k == "integer" for k in c.kinds), binary=sum(k == "binary" for k in c.kinds),
        hard_constraints=sum(r.kind == "hard" for r in c.rows), soft_constraints=sum(r.kind == "soft" for r in c.rows),
        all_different=len(c.alldiff), objectives=len(c.objectives), multi_objective=c.model.multi_objective,
        problem_class=c.problem_class())  # type: ignore[arg-type]


def _describe_objective(c: Compiled) -> str:
    has_soft = any(r.kind == "soft" for r in c.rows)
    pen = f", plus the penalties of {sum(r.kind == 'soft' for r in c.rows)} soft constraint(s)" if has_soft else ""
    if not c.objectives:
        if has_soft:
            return "Minimise the total penalty of the violated soft constraints (no other objective)."
        return "Find any assignment that satisfies every constraint (constraint satisfaction; no objective)."

    def one(o) -> str:  # noqa: ANN001
        return f"{o.sense} '{o.label or o.name}'"

    if len(c.objectives) == 1:
        return f"{one(c.objectives[0]).capitalize()}{pen}."
    if c.model.multi_objective == "weighted_sum":
        parts = ", ".join(f"{o.weight:g} x {one(o)}" for o in c.objectives)
        senses = {o.sense for o in c.objectives}
        how = senses.pop() + " the weighted sum" if len(senses) == 1 else \
            "minimise the weighted sum (maximised objectives enter with a negative sign)"
        return f"Weighted sum: {how} of {parts}{pen}. Objectives are not normalised; the weights set the trade-off."
    levels = sorted({o.priority for o in c.objectives})
    parts = "; then ".join(", ".join(one(o) for o in c.objectives if o.priority == p) for p in levels)
    return (f"Lexicographic: first {parts}. Each level is optimised, then fixed (tolerance "
            f"{c.model.lexicographic_tolerance:g}) before the next{pen}.")


def _constraints_text(c: Compiled) -> str:
    s = _summary(c)
    soft_w = sorted({r.weight for r in c.rows if r.kind == "soft"})
    soft = f"{s.soft_constraints} soft constraint(s) with penalty weight(s) {', '.join(f'{w:g}' for w in soft_w[:6])}" \
        if s.soft_constraints else "no soft constraints"
    alld = f", {s.all_different} all-different group(s)" if s.all_different else ""
    return (f"{s.hard_constraints} hard linear constraint(s), {soft}{alld}, over {s.variables} variable(s) "
            f"({s.continuous} continuous, {s.integer} integer, {s.binary} binary) within their bounds.")


def optimize(model: OptimizationModel, settings: SolverSettings | None = None, analysis: AnalysisOptions | None = None,
             *, should_stop: ShouldStop | None = None, progress: Progress | None = None) -> OptimizationResultPayload:
    settings = settings or SolverSettings()
    analysis = analysis or AnalysisOptions()
    report = progress or (lambda _p, _m: None)
    c = compile_model(model)
    for study in analysis.parametric:
        validate_study(c, study)
    if analysis.tradeoff is not None:
        names = {o.name for o in model.objectives}
        missing = [n for n in (analysis.tradeoff.primary, analysis.tradeoff.secondary) if n not in names]
        if missing or analysis.tradeoff.primary == analysis.tradeoff.secondary:
            raise ValidationFailed("The trade-off needs two different objectives of the model"
                                   + (f"; not found: {', '.join(missing)}" if missing else ""), code="tradeoff_invalid")
    route = choose_backend(c, settings)
    pclass = c.problem_class()
    report(0.05, f"Solving with {BACKEND_NAMES.get(route.backend, route.backend)}")
    want_duals = analysis.sensitivity and route.backend in ("glop", "pdlp", "highs")
    main = run_main(c, settings, route, settings.time_limit_seconds, should_stop, want_duals=want_duals)
    if main.status == "cancelled":
        raise OptimizationCancelled()
    notes = list(main.notes)
    status = main.status if main.status != "invalid" else "unknown"
    if status == "optimal" and pclass == "CSP":
        status = "feasible"
    # Independent verification of the returned solution.
    ev: Evaluation | None = None
    verification: Verification | None = None
    if main.x_user is not None:
        ev = evaluate(c, list(main.x_user))
        verified = bool(ev.hard_feasible)
        verification = Verification(
            feasible=verified, tolerance=1e-6, max_hard_violation=ev.max_hard_violation,
            bound_violations=[c.names[i] for i in ev.bound_violations][:200],
            integrality_violations=[c.names[i] for i in ev.integrality_violations][:200],
            hard_violations=[c.rows[i].name for i in ev.hard_violations][:200] + ev.alldiff_violations[:50],
            objective_recomputed=None, notes=[])
        if not verified:
            notes.append("The independent evaluator found hard-constraint violations beyond tolerance in the solver's "
                         "solution, so it is not reported as feasible.")
            status = "unknown"
    label = "no_solution" if status == "unknown" else label_of(main, c)
    proven = status == "optimal"
    # Objective, bound, gap (first level for lexicographic models).
    s0 = main.stages[0] if main.stages else None
    objective = best_bound = gap = None
    sense = s0.sense if s0 else None
    if ev is not None and status in ("optimal", "feasible") and s0 is not None and sense is not None:
        multi_level = len(main.stages) > 1
        _sn, objective = combined_value(c, ev, priority=s0.stage.priority if multi_level else None,
                                        include_penalty=s0.stage.include_penalty)
        best_bound = s0.bound
        if s0.raw.status == "optimal" and best_bound is None:
            best_bound = objective
        gap = rel_gap(objective, best_bound)
        if verification is not None:
            verification.objective_recomputed = objective
            if s0.objective is not None and objective is not None and \
                    abs(s0.objective - objective) > 1e-6 * max(1.0, abs(objective)):
                verification.notes.append(f"Solver objective {s0.objective:.9g} differs from the recomputed "
                                          f"{objective:.9g}; the recomputed value is reported.")
    elif s0 is not None and s0.bound is not None and status == "unknown":
        best_bound = s0.bound
    quality = Quality(label=label, proven_optimal=proven, optimality_proven=proven,  # type: ignore[arg-type]
                      approximate=main.approximate and status == "feasible",
                      heuristic=main.heuristic and status == "feasible", time_limited=main.time_limited,
                      feasibility_verified=bool(verification and verification.feasible))
    # Sensitivity.
    duals: dict[int, float] = {}
    rcs: list[float] | None = None
    last = main.stages[-1] if main.stages else None
    if want_duals and status == "optimal" and len(main.stages) == 1 and last and last.raw.duals is not None \
            and main.last_form is not None:
        sign = main.last_form.sign
        for fr, d in zip(main.last_form.rows, last.raw.duals, strict=True):
            kind, _, ri = fr.tag.partition(":")
            if kind in ("hard", "soft"):
                duals[int(ri)] = sign * d + 0.0
        rcs = [sign * r + 0.0 for r in (last.raw.reduced_costs or [])[:c.n]]
        sensitivity = SensitivityReport(
            available=True, reason="LP optimum: duals and reduced costs from the GLOP simplex basis.",
            convention=("dual (shadow price) = change of the combined objective per unit increase of the constraint's "
                        "right-hand side; reduced cost = change of the objective per unit increase of a variable "
                        "away from its bound. Both are local: valid while the optimal basis does not change. Use "
                        "parametric re-solves for larger changes."))
    else:
        if pclass in ("MIP", "IP"):
            why = "Duals are not defined for integer programs; use parametric re-solves."
        elif pclass == "CSP":
            why = "There is no objective, so there are no shadow prices."
        elif not analysis.sensitivity:
            why = "Not requested."
        elif len(main.stages) > 1:
            why = "Duals of a lexicographic solve would refer to the last level only; use parametric re-solves."
        elif status != "optimal":
            why = "Duals are reported only at a proven LP optimum."
        elif route.backend not in ("glop", "highs"):
            why = f"{route.backend.upper()} does not provide duals here."
        else:
            why = "Not available."
        sensitivity = SensitivityReport(available=False, reason=why)
    # Variables and constraints.
    variables: list[VariableValue] = []
    for i in range(c.n):
        val = main.x_user[i] if main.x_user is not None and status in ("optimal", "feasible") else None
        at = None
        if val is not None:
            if c.lb[i] is not None and abs(val - c.lb[i]) <= 1e-9:  # type: ignore[operator]
                at = "lower"
            elif c.ub[i] is not None and abs(val - c.ub[i]) <= 1e-9:  # type: ignore[operator]
                at = "upper"
        variables.append(VariableValue(name=c.names[i], label=c.labels[i], kind=c.kinds[i], value=val, lower=c.lb[i],
                                       upper=c.ub[i], reduced_cost=rcs[i] if rcs else None, at_bound=at))  # type: ignore[arg-type]
    constraints: list[ConstraintReport] = []
    for ri, r in enumerate(c.rows):
        e = ev.rows[ri] if ev is not None and status in ("optimal", "feasible") else None
        constraints.append(ConstraintReport(
            name=r.name, label=r.label, group=r.group, kind=r.kind, sense=r.sense, rhs=r.rhs,  # type: ignore[arg-type]
            activity=e.activity if e else None, slack=e.slack if e else None, binding=bool(e and e.binding),
            violation=(e.violation or 0.0) if e else 0.0, penalty=(e.penalty or 0.0) if e else 0.0,
            dual=duals.get(ri)))
    objectives = [ObjectiveValue(name=o.name, label=o.label, sense=o.sense, weight=o.weight, priority=o.priority,  # type: ignore[arg-type]
                                 value=(ev.objective_values[k] if ev is not None and status in ("optimal", "feasible")
                                        else None)) for k, o in enumerate(c.objectives)]
    stages = [StageReport(priority=so.stage.priority, objectives=[o.name for o in so.stage.objs],
                          includes_penalty=so.stage.include_penalty, status=so.raw.status, objective=so.objective,
                          best_bound=so.bound, gap=so.gap, seconds=round(so.raw.seconds, 4),
                          time_limited=so.raw.time_limited, backend=so.raw.backend) for so in main.stages]
    # Analyses.
    conflict = None
    parametric_results = []
    alts = []
    alt_note = None
    baseline = None
    try:
        if status == "infeasible" and analysis.diagnose_infeasibility:
            report(0.5, "Explaining the infeasibility")
            conflict = diagnose(c, route, settings, analysis, main, should_stop)
            if conflict is None:
                raise OptimizationCancelled()
        if analysis.parametric:
            for k, study in enumerate(analysis.parametric):
                report(0.55 + 0.2 * k / len(analysis.parametric), f"Parametric study {k + 1}")
                parametric_results.append(parametric(c, settings, study, settings.time_limit_seconds, should_stop,
                                                     label_of))
        if analysis.alternatives > 0:
            if status in ("optimal", "feasible"):
                report(0.8, "Looking for alternative solutions")
                alts, alt_note = alternatives(c, settings, route, main, analysis.alternatives,
                                              analysis.alternative_tolerance, settings.time_limit_seconds, should_stop)
            else:
                alt_note = "No alternatives: the main solve found no solution."
    except _Cancelled as exc:
        raise OptimizationCancelled() from exc
    tradeoff_result = None
    if analysis.tradeoff is not None:
        report(0.85, "Computing the trade-off curve")
        tradeoff_result = tradeoff(model, settings, analysis.tradeoff, should_stop)
    if analysis.baseline is not None:
        report(0.95, "Evaluating the baseline")
        baseline = evaluate_baseline(c, analysis.baseline, (sense, objective),
                                     main.x_user if status in ("optimal", "feasible") else None)
    soft_penalty = ev.penalty if ev is not None and status in ("optimal", "feasible") else None
    # Explanation.
    proof = _proof_text(status, label, quality, objective, best_bound, gap, main, pclass)
    limitations = _limitations(c, status, main, route, settings, pclass, objective, best_bound)
    reproducible = main.deterministic
    if not reproducible:
        notes.append("Not reproducible bit-for-bit: a wall-clock limit or several workers ended or shaped the search.")
    explanation = Explanation(
        optimized=_describe_objective(c), constraints=_constraints_text(c),
        solver=(f"{BACKEND_NAMES.get(route.backend, route.backend)}: {route.reason}. Time limit "
                f"{settings.time_limit_seconds:g} s, seed {settings.random_seed}, {settings.workers} worker(s), "
                f"relative gap target {settings.relative_gap:g}, mode {settings.mode}; "
                f"{'deterministic' if reproducible else 'not deterministic'}."),
        proof=proof, limitations=limitations)
    report(1.0, "Done")
    return OptimizationResultPayload(
        model_name=model.name, model_fingerprint=fingerprint_model(model), status=status, status_explanation=proof,  # type: ignore[arg-type]
        quality=quality, objective_sense=sense, objective=objective, best_bound=best_bound, gap=gap,  # type: ignore[arg-type]
        soft_penalty=soft_penalty, objectives=objectives, stages=stages, backend=route.backend,
        backend_reason=route.reason, deterministic=reproducible, solve_seconds=round(main.seconds, 4),
        summary=_summary(c), variables=variables, constraints=constraints, verification=verification,
        conflict=conflict, sensitivity=sensitivity, parametric=parametric_results, alternatives=alts,
        alternatives_note=alt_note, tradeoff=tradeoff_result, baseline=baseline, explanation=explanation, notes=notes,
        engine_version=ENGINE_VERSION)


def _proof_text(status: str, label: str, q: Quality, objective: float | None, bound: float | None,
                gap: float | None, main: MainOutcome, pclass: str) -> str:
    g = "unknown" if gap is None else f"{gap:.4%}"
    if status == "optimal":
        lvl = " for every lexicographic level" if len(main.stages) > 1 else ""
        return (f"Proven optimal{lvl}: the solver proved that no better solution exists. Objective {_fmt(objective)}, "
                f"best bound {_fmt(bound)}, gap {g}. The solution was re-checked independently against every hard "
                "constraint.")
    if status == "feasible":
        if pclass == "CSP":
            return ("Feasible: an assignment satisfying every constraint was found (this proves the constraints are "
                    "satisfiable). There is no objective, so optimality does not apply.")
        why = []
        if q.time_limited:
            why.append("the time limit ended the search")
        if q.heuristic:
            why.append("the solution comes from a heuristic path (first-solution mode or an unproven lexicographic "
                       "level)")
        if q.approximate:
            why.append("the solver stopped within an allowed gap or used an approximate method")
        reason = "; ".join(why) or "the solver did not prove optimality"
        return (f"Feasible, optimality not proven ({reason}). Objective {_fmt(objective)}, best bound {_fmt(bound)}, "
                f"gap {g}. The true optimum lies between the bound and the objective.")
    if status == "infeasible":
        return "Infeasible: the solver proved that no assignment satisfies all hard constraints within the bounds."
    if status == "unbounded":
        return "Unbounded: the objective can be improved without limit; a constraint or bound is probably missing."
    tl = " The time limit ended the search before a solution or a proof was found." if main.time_limited else ""
    return f"No solution: neither a feasible solution nor a proof of infeasibility was found.{tl}"


def _limitations(c: Compiled, status: str, main: MainOutcome, route: Route, settings: SolverSettings, pclass: str,
                 objective: float | None, bound: float | None) -> list[str]:
    out = ["Linear model only: products of variables and other non-linear terms cannot be expressed."]
    if len(c.objectives) > 1 and c.model.multi_objective == "weighted_sum":
        out.append("A weighted-sum optimum is optimal only for these weights; objectives are not normalised, so their "
                   "units and scales matter.")
    if any(r.kind == "soft" for r in c.rows):
        out.append("Soft-constraint penalties are in objective units; the weights decide how much violation is "
                   "accepted.")
    if pclass == "LP":
        out.append("LP optimality holds up to the solver's floating-point tolerances (about 1e-7); the solution was "
                   "re-checked with a relative tolerance of 1e-6.")
    if status == "feasible" and pclass != "CSP":
        out.append(f"Optimality is not proven: the optimum lies between the bound {_fmt(bound)} and the objective "
                   f"{_fmt(objective)}.")
    if route.backend in ("scip", "cbc", "highs") and main.time_limited:
        out.append("A wall-clock time limit ended the MIP search, so a re-run can return a different solution.")
    if route.backend == "highs":
        out.append("HiGHS (SciPy) cannot be interrupted mid-solve; a cancel takes effect at its time limit.")
    if route.backend == "cbc":
        out.append("CBC cannot be interrupted mid-solve; a cancel takes effect at its time limit.")
    if settings.workers > 1:
        out.append("Several CP-SAT workers were used; the result is not reproducible.")
    return out
