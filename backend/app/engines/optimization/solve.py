"""Backend routing and the main solve (weighted sum or lexicographic levels)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.errors import ValidationFailed
from app.models.optimization import SolverSettings

from app.engines import ortools_loader

from .backends import (HIGHS_ERROR, RawResult, ShouldStop, SolveLimits, available_linear_backends, highs_alldiff_plan,
                       highs_available, solve_cp_sat, solve_highs, solve_linear)
from .forms import CpSatPlan, Form, build_form, cp_sat_plan, internal_objective_coefs
from .model import Compiled, Obj

OPT_TOL = 1e-6
LARGE_INTEGER_MODEL = 2000  # variables; above this, all-binary models route to SCIP (see choose_backend)


@dataclass
class Stage:
    priority: int
    objs: list[Obj]
    include_penalty: bool


@dataclass
class Route:
    backend: str
    reason: str


def plan_stages(c: Compiled) -> list[Stage]:
    has_soft = any(r.kind == "soft" for r in c.rows)
    if c.model.multi_objective != "lexicographic" or len({o.priority for o in c.objectives}) <= 1 and \
            c.model.penalty_priority is None:
        prio = c.objectives[0].priority if c.objectives else 0
        return [Stage(prio, list(c.objectives), has_soft)]
    levels = sorted({o.priority for o in c.objectives})
    pen_level = c.model.penalty_priority if c.model.penalty_priority is not None else (levels[0] if levels else 0)
    if has_soft and pen_level not in levels:
        levels = sorted([*levels, pen_level])
    return [Stage(p, [o for o in c.objectives if o.priority == p], has_soft and p == pen_level) for p in levels]


def _probe_form(c: Compiled) -> Form:
    return build_form(c, list(c.objectives), True)


def mip_backends() -> list[str]:
    """MIP-capable linear backends in order of preference: OR-Tools' SCIP and CBC, then HiGHS (SciPy)."""
    return [b for b in ("scip", "cbc") if b in available_linear_backends()] + (["highs"] if highs_available() else [])


def lp_backend() -> str:
    if "glop" in available_linear_backends():
        return "glop"
    if highs_available():
        return "highs"
    raise ValidationFailed("No LP solver is available on this machine", code="backend_unavailable")


def integer_backend() -> str:
    """The backend for an integer form that was routed to an LP-only backend."""
    b = mip_backends()
    if not b:
        raise ValidationFailed("No MIP solver is available on this machine", code="backend_unavailable")
    return b[0]


def choose_backend(c: Compiled, settings: SolverSettings) -> Route:
    """Deterministic routing; a forced backend is checked against the model."""
    pclass = c.problem_class()
    has_int = any(k != "continuous" for k in c.kinds)
    form = _probe_form(c)
    plan = cp_sat_plan(form)
    linear = available_linear_backends()
    want = settings.backend
    ortools_ok = ortools_loader.ORTOOLS_ERROR is None
    fallback = "" if ortools_ok else " (OR-Tools is unavailable on this machine, so HiGHS from SciPy is used)"
    if c.alldiff and (want == "highs" or not ortools_ok):
        hplan = highs_alldiff_plan(form)
        if not highs_available() or not hplan[0]:
            why = HIGHS_ERROR if not highs_available() else hplan[1]
            prefix = "" if ortools_ok else f"OR-Tools is unavailable on this machine ({ortools_loader.ORTOOLS_ERROR}), and "
            raise ValidationFailed(f"All-different constraints cannot be solved here: {prefix}HiGHS cannot solve them "
                                   f"exactly: {why}", code="backend_unavailable" if not ortools_ok else "backend_incompatible")
        return Route("highs", "all-different constraints solved by HiGHS through an exact binary linearization"
                     + ("" if want == "highs" else fallback))
    if c.alldiff:
        if not plan.ok:
            raise ValidationFailed(f"All-different constraints need CP-SAT, but CP-SAT cannot solve this model exactly: "
                                   f"{plan.reason}", code="backend_incompatible")
        if want not in ("auto", "cp_sat"):
            raise ValidationFailed("All-different constraints are supported only by CP-SAT", code="backend_incompatible")
        return Route("cp_sat", "the model has all-different constraints (constraint programming)")
    form_has_int = any(k == "I" for k in form.kinds)
    if want != "auto":
        if want in ("glop", "pdlp") and form_has_int:
            raise ValidationFailed(f"{want.upper()} solves linear programs only; this model has integer variables",
                                   code="backend_incompatible")
        if want == "cp_sat" and not plan.ok:
            raise ValidationFailed(f"CP-SAT cannot solve this model exactly: {plan.reason}", code="backend_incompatible")
        if want in ("glop", "pdlp", "scip", "cbc") and want not in linear:
            why = "in this OR-Tools build" if ortools_ok else f"because OR-Tools is unavailable: {ortools_loader.ORTOOLS_ERROR}"
            raise ValidationFailed(f"{want.upper()} is not available {why}", code="backend_unavailable")
        if want == "highs" and not highs_available():
            raise ValidationFailed("HiGHS (SciPy) is not available on this machine", code="backend_unavailable")
        return Route(want, "chosen by the user")
    if not form_has_int:
        if pclass == "CSP" and plan.ok and ortools_ok:
            return Route("cp_sat", "constraint satisfaction without an objective")
        lp = lp_backend()
        if lp == "highs":
            return Route("highs", "all variables are continuous (linear program); HiGHS gives duals and reduced costs"
                         + fallback)
        return Route("glop", "all variables are continuous (linear program); GLOP gives duals and reduced costs")
    # Measured (docs/OPTIMIZATION_LAB.md): with one deterministic worker CP-SAT is far slower than SCIP's LP-based
    # branch and bound on large pure-binary models (60x60 assignment: 69 s vs 0.4 s), so large ones go to SCIP.
    # Only all-binary models: SCIP's no-good cuts for alternatives are complete there (general integers keep CP-SAT).
    all_binary = all(k == "binary" for k in c.kinds)
    if plan.ok and all_binary and len(form.kinds) >= LARGE_INTEGER_MODEL and "scip" in linear:
        return Route("scip", f"large binary program ({len(form.kinds)} variables): SCIP's LP-based search is faster "
                             "than single-worker CP-SAT at this size")
    if plan.ok and has_int and ortools_ok:
        return Route("cp_sat", "all variables are integer with finite bounds and decimal coefficients (exact CP-SAT)")
    for b in mip_backends():
        if b == "highs":
            return Route(b, "integer program solved by HiGHS branch and bound" + fallback)
        return Route(b, f"mixed-integer program ({plan.reason}, so CP-SAT is not used)")
    raise ValidationFailed("No MIP solver is available for this model", code="backend_unavailable")


def solve_form(form: Form, backend: str, limits: SolveLimits, should_stop: ShouldStop | None, *,
               want_duals: bool = False, assumptions: bool = False) -> RawResult:
    if backend == "cp_sat":
        plan: CpSatPlan = cp_sat_plan(form)
        if not plan.ok:
            return RawResult(backend="cp_sat", status="invalid", message=f"CP-SAT cannot solve this formulation: {plan.reason}")
        return solve_cp_sat(form, plan, limits, should_stop, assumptions=assumptions)
    if any(k == "I" for k in form.kinds) and backend in ("glop", "pdlp"):
        backend = integer_backend()
    if backend == "highs":
        return solve_highs(form, limits, should_stop, want_duals=want_duals)
    return solve_linear(form, backend, limits, should_stop, want_duals=want_duals)


def limits_from(settings: SolverSettings, time_limit: float, first_feasible: bool | None = None) -> SolveLimits:
    return SolveLimits(time_limit=max(0.05, time_limit), deterministic=settings.deterministic,
                       seed=settings.random_seed, workers=settings.workers, relative_gap=settings.relative_gap,
                       first_feasible=settings.mode == "first_feasible" if first_feasible is None else first_feasible)


def rel_gap(objective: float | None, bound: float | None) -> float | None:
    if objective is None or bound is None:
        return None
    diff = abs(objective - bound)
    if abs(objective) < 1e-12:
        return 0.0 if diff <= 1e-9 else None
    return diff / abs(objective)


def bound_matches(objective: float | None, bound: float | None) -> bool:
    if objective is None or bound is None:
        return False
    return abs(objective - bound) <= OPT_TOL * max(1.0, abs(objective))


def round_integers(form_kinds: list[str], x: list[float]) -> list[float]:
    out = []
    for k, v in zip(form_kinds, x, strict=True):
        if k == "I" and abs(v - round(v)) <= 1e-6:
            out.append(float(round(v)))
        else:
            out.append(0.0 if v == 0 else v)
    return out


@dataclass
class StageOutcome:
    stage: Stage
    raw: RawResult
    objective: float | None  # in the stage's own sense
    bound: float | None
    gap: float | None
    sense: str | None


@dataclass
class MainOutcome:
    status: str  # optimal | feasible | infeasible | unbounded | unknown | cancelled | invalid
    stages: list[StageOutcome]
    route: Route
    x_form: list[float] | None = None
    x_user: list[float] | None = None
    last_form: Form | None = None
    proven_optimal: bool = False
    approximate: bool = False
    heuristic: bool = False
    time_limited: bool = False
    deterministic: bool = True
    fixes: list[tuple[dict[int, float], float]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    elastic: RawResult | None = None
    elastic_form: Form | None = None
    seconds: float = 0.0


def run_main(c: Compiled, settings: SolverSettings, route: Route, time_limit: float, should_stop: ShouldStop | None,
             *, want_duals: bool = False, check_unbounded: bool = True) -> MainOutcome:
    stages = plan_stages(c)
    out = MainOutcome(status="unknown", stages=[], route=route)
    fixes: list[tuple[dict[int, float], float]] = []
    remaining = time_limit
    lex_tol = c.model.lexicographic_tolerance
    for k, st in enumerate(stages):
        budget = remaining / (len(stages) - k)
        form = build_form(c, st.objs, st.include_penalty, fixes=list(fixes))
        raw = solve_form(form, route.backend, limits_from(settings, budget), should_stop,
                         want_duals=want_duals and len(stages) == 1)
        remaining = max(0.05, remaining - raw.seconds)
        out.seconds += raw.seconds
        out.deterministic = out.deterministic and raw.deterministic
        out.time_limited = out.time_limited or raw.time_limited
        sense = form.sense
        obj_user = None if raw.objective is None else raw.objective * form.sign
        bound_user = None if raw.bound is None else raw.bound * form.sign
        so = StageOutcome(st, raw, obj_user if sense else None, bound_user if sense else None,
                          rel_gap(raw.objective, raw.bound) if sense else None, sense)
        out.stages.append(so)
        if raw.status == "cancelled":
            out.status = "cancelled"
            return out
        if raw.status in ("invalid", "error"):
            out.status = "unknown" if raw.status == "error" else "invalid"
            out.notes.append(raw.message or f"The solver returned {raw.status}.")
            return out
        if raw.status in ("infeasible", "unbounded", "unknown"):
            if k == 0:
                out.status = raw.status
                if raw.status == "infeasible" and route.backend != "cp_sat" and check_unbounded:
                    _disambiguate(c, settings, route, out, should_stop)
            else:
                out.status = "feasible" if out.x_form is not None else "unknown"
                out.heuristic = True
                out.notes.append(f"Lexicographic level {st.priority} returned '{raw.status}' after fixing the earlier "
                                 "levels; the solution of the previous level is reported.")
            return out
        assert raw.x is not None and raw.objective is not None
        out.x_form = round_integers(form.kinds, raw.x)
        out.x_user = out.x_form[:c.n]
        out.last_form = form
        if k < len(stages) - 1:
            z = raw.objective
            coefs = internal_objective_coefs(form)
            if route.backend == "cp_sat":
                tol = lex_tol * abs(z)
            else:
                tol = max(OPT_TOL * max(1.0, abs(z)), lex_tol * abs(z))
            if coefs:
                fixes.append((coefs, z - form.obj_const + tol))
    out.fixes = fixes
    # Quality of the whole solve: the weakest level decides.
    proven = True
    for so in out.stages:
        raw = so.raw
        if raw.status != "optimal" or route.backend == "pdlp":
            proven = False
            if raw.status == "optimal" and route.backend == "pdlp":
                out.approximate = True
            continue
        if so.sense is not None and not bound_matches(raw.objective, raw.bound):
            proven = False
            out.approximate = True  # optimal within the gap the solver was allowed
    if settings.mode == "first_feasible":
        out.heuristic = True
        proven = False
    if any(so.raw.status == "feasible" for so in out.stages[:-1]):
        out.heuristic = True
    if len(out.stages) > 1 and lex_tol > 0 and proven:
        out.approximate = True
        proven = False
        out.notes.append(f"Lexicographic levels were fixed with a relative tolerance of {lex_tol:g}, so a higher "
                         "level may be up to that much worse than its own optimum.")
    out.proven_optimal = proven and not out.approximate
    out.status = "optimal" if out.proven_optimal else "feasible"
    return out


def phase1(c: Compiled, route: Route, settings: SolverSettings, time_limit: float,
           should_stop: ShouldStop | None, hard_subset: set[int] | None = None) -> tuple[Form, RawResult]:
    """Elastic relaxation: minimise the total violation of the hard constraints."""
    form = build_form(c, [], False, elastic=True, hard_subset=hard_subset)
    backend = route.backend
    if backend == "cp_sat" and not cp_sat_plan(form).ok:
        backend = integer_backend() if any(k == "I" for k in form.kinds) else lp_backend()
    elif backend in ("glop", "pdlp") and any(k == "I" for k in form.kinds):
        backend = integer_backend()
    elif backend == "pdlp":
        backend = lp_backend()
    raw = solve_form(form, backend, limits_from(settings, time_limit, first_feasible=False), should_stop)
    return form, raw


def _disambiguate(c: Compiled, settings: SolverSettings, route: Route, out: MainOutcome,
                  should_stop: ShouldStop | None) -> None:
    form, raw = phase1(c, route, settings, max(1.0, settings.time_limit_seconds / 2), should_stop)
    out.elastic, out.elastic_form = raw, form
    if raw.status == "optimal" and raw.objective is not None and raw.objective <= 1e-7:
        out.status = "unbounded"
        out.notes.append(f"{route.backend.upper()} reported 'infeasible', but a phase-1 solve found a point satisfying "
                         "every hard constraint, so the objective is unbounded (OR-Tools 9.12 reports some unbounded "
                         "linear programs as infeasible).")
    elif raw.status not in ("optimal", "feasible", "infeasible"):
        out.notes.append("The phase-1 check could not confirm infeasibility within its limit; GLOP can report an "
                         "unbounded model as infeasible, so 'infeasible' here is the solver's claim.")
