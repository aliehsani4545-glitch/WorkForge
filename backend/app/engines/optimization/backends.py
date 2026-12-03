"""Solver backends: CP-SAT and the OR-Tools linear solver wrapper (GLOP, PDLP, SCIP, CBC).

Each backend solves one :class:`~.forms.Form` and returns a :class:`RawResult` in the form's internal
minimisation units. Statuses are mapped literally; whether a result counts as *proven optimal* is decided
later from the objective and the proven bound, never from the status alone.

Known OR-Tools 9.12 behaviour handled here (measured, see docs/OPTIMIZATION_LAB.md):

- GLOP reports an unbounded LP as ``INFEASIBLE``; the engine disambiguates with a phase-1 solve.
- ``InterruptSolve`` works for SCIP but not for CBC; GLOP/PDLP/CBC stop at their time limit instead.
- The default MIP relative gap of the wrapper is 1e-4; it is set explicitly (0 unless the user allows a gap).
- CP-SAT runs with one worker, the seed and a deterministic-time budget when determinism is requested; a
  watchdog thread stops it at 3x the limit (wall clock), as in ADR-008. No solution hints are used.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.engines.ortools_loader import ORTOOLS_ERROR, cp_model, pywraplp, require_ortools

from .forms import CpSatPlan, Form, ceil_eps, floor_eps

ShouldStop = Callable[[], bool]

LINEAR_IDS = {"glop": "GLOP", "pdlp": "PDLP", "scip": "SCIP", "cbc": "CBC"}
WATCHDOG_FACTOR = 3.0


@dataclass
class SolveLimits:
    time_limit: float
    deterministic: bool = True
    seed: int = 0
    workers: int = 1
    relative_gap: float = 0.0
    first_feasible: bool = False


@dataclass
class RawResult:
    backend: str
    status: str  # optimal | feasible | infeasible | unbounded | unknown | invalid | cancelled | error
    x: list[float] | None = None
    objective: float | None = None
    bound: float | None = None
    seconds: float = 0.0
    time_limited: bool = False
    watchdog_stopped: bool = False
    deterministic: bool = True
    duals: list[float] | None = None
    reduced_costs: list[float] | None = None
    core: list[int] | None = None
    message: str | None = None
    extra: dict[str, object] = field(default_factory=dict)


def available_linear_backends() -> list[str]:
    if ORTOOLS_ERROR is not None:
        return []
    out = []
    for key, sid in LINEAR_IDS.items():
        try:
            if pywraplp.Solver.CreateSolver(sid) is not None:
                out.append(key)
        except Exception:  # noqa: BLE001 - a missing backend is simply unavailable
            continue
    return out


class _Watchdog:
    """Polls ``should_stop`` and a wall-clock cap from a thread; calls ``stop`` once."""

    def __init__(self, stop: Callable[[], object], should_stop: ShouldStop | None, wall_cap: float | None) -> None:
        self._stop = stop
        self._should_stop = should_stop
        self._wall_cap = wall_cap
        self._done = threading.Event()
        self.cancelled = False
        self.wall_stopped = False
        self._thread = threading.Thread(target=self._run, name="opt-watchdog", daemon=True)

    def _run(self) -> None:
        start = time.monotonic()
        while not self._done.wait(0.05):
            if self._should_stop is not None and self._should_stop():
                self.cancelled = True
                self._stop()
                return
            if self._wall_cap is not None and time.monotonic() - start > self._wall_cap:
                self.wall_stopped = True
                self._stop()
                return

    def __enter__(self) -> _Watchdog:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._done.set()
        self._thread.join(timeout=2.0)


# ---------------------------------------------------------------- CP-SAT
def solve_cp_sat(form: Form, plan: CpSatPlan, limits: SolveLimits, should_stop: ShouldStop | None = None, *,
                 assumptions: bool = False, pairwise_alldiff_limit: int = 200) -> RawResult:
    require_ortools()
    m = cp_model.CpModel()
    xs = [m.new_int_var(ceil_eps(form.lb[i]), floor_eps(form.ub[i]), f"v{i}")  # type: ignore[arg-type]
          for i in range(len(form.kinds))]
    guards: dict[int, cp_model.IntVar] = {}

    def guard(g: int | None) -> cp_model.IntVar | None:
        if g is None or not assumptions:
            return None
        if g not in guards:
            guards[g] = m.new_bool_var(f"g{g}")
        return guards[g]

    for r, s in zip(form.rows, plan.row_scales, strict=True):
        expr = cp_model.LinearExpr.weighted_sum([xs[i] for i in r.idx], [round(a * s) for a in r.coef])
        lit = guard(r.guard)
        cts = []
        if r.lo is not None:
            cts.append(m.add(expr >= ceil_eps(r.lo * s)))
        if r.hi is not None:
            cts.append(m.add(expr <= floor_eps(r.hi * s)))
        if lit is not None:
            for ct in cts:
                ct.only_enforce_if(lit)
    for k, (_name, idx, g) in enumerate(form.alldiff):
        lit = guard(g if g is not None else None)
        if lit is not None and len(idx) <= pairwise_alldiff_limit:
            for a in range(len(idx)):
                for b in range(a + 1, len(idx)):
                    m.add(xs[idx[a]] != xs[idx[b]]).only_enforce_if(lit)
        else:
            m.add_all_different([xs[i] for i in idx])
    for ng in form.nogoods:
        bs = []
        for i, val in ng:
            b = m.new_bool_var("")
            m.add(xs[i] == int(round(val))).only_enforce_if(b)
            m.add(xs[i] != int(round(val))).only_enforce_if(~b)
            bs.append(b)
        m.add(sum(bs) <= len(bs) - 1)
    so = plan.obj_scale
    if form.obj_idx:
        m.minimize(cp_model.LinearExpr.weighted_sum([xs[i] for i in form.obj_idx],
                                                    [round(a * so) for a in form.obj_coef]))
    if assumptions and guards:
        m.add_assumptions(list(guards.values()))
    solver = cp_model.CpSolver()
    p = solver.parameters
    p.num_workers = limits.workers
    p.random_seed = limits.seed
    reproducible = limits.deterministic and limits.workers == 1
    if reproducible:
        p.max_deterministic_time = limits.time_limit
        p.max_time_in_seconds = limits.time_limit * WATCHDOG_FACTOR
    else:
        p.max_time_in_seconds = limits.time_limit
    if limits.relative_gap > 0:
        p.relative_gap_limit = limits.relative_gap
    if limits.first_feasible:
        p.stop_after_first_solution = True
    started = time.perf_counter()
    with _Watchdog(solver.stop_search, should_stop, limits.time_limit * WATCHDOG_FACTOR) as dog:
        st = solver.solve(m)
    seconds = time.perf_counter() - started
    res = RawResult(backend="cp_sat", status="unknown", seconds=seconds)
    res.watchdog_stopped = dog.wall_stopped
    res.deterministic = reproducible and not dog.wall_stopped
    if dog.cancelled:
        res.status = "cancelled"
        return res
    det_time = solver.response_proto.deterministic_time
    res.extra["deterministic_time"] = det_time
    if st == cp_model.OPTIMAL:
        res.status = "optimal"
    elif st == cp_model.FEASIBLE:
        res.status = "feasible"
    elif st == cp_model.INFEASIBLE:
        res.status = "infeasible"
        if assumptions and guards:
            inv = {v.index: g for g, v in guards.items()}
            res.core = sorted(inv[i] for i in solver.sufficient_assumptions_for_infeasibility() if i in inv)
    elif st == cp_model.MODEL_INVALID:
        res.status = "invalid"
        res.message = m.validate() or "CP-SAT rejected the model"
    else:
        res.status = "unknown"
    if res.status in ("feasible", "unknown") and not limits.first_feasible:
        res.time_limited = True
    if res.status in ("optimal", "feasible"):
        res.x = [float(solver.value(v)) for v in xs]
        if form.obj_idx:
            res.objective = solver.objective_value / so + form.obj_const
            res.bound = solver.best_objective_bound / so + form.obj_const
        else:
            res.objective = form.obj_const
            res.bound = form.obj_const
    return res


# ---------------------------------------------------------------- linear wrapper
def solve_linear(form: Form, backend: str, limits: SolveLimits, should_stop: ShouldStop | None = None,
                 *, want_duals: bool = False) -> RawResult:
    require_ortools()
    sid = LINEAR_IDS[backend]
    solver = pywraplp.Solver.CreateSolver(sid)
    if solver is None:
        return RawResult(backend=backend, status="error", message=f"{sid} is not available in this OR-Tools build")
    inf = solver.infinity()
    is_mip = any(k == "I" for k in form.kinds)
    xs = []
    for i, k in enumerate(form.kinds):
        lo = -inf if form.lb[i] is None else form.lb[i]
        hi = inf if form.ub[i] is None else form.ub[i]
        xs.append(solver.IntVar(lo, hi, "") if k == "I" else solver.NumVar(lo, hi, ""))
    cons = []
    for r in form.rows:
        ct = solver.RowConstraint(-inf if r.lo is None else r.lo, inf if r.hi is None else r.hi, "")
        for i, a in zip(r.idx, r.coef, strict=True):
            ct.SetCoefficient(xs[i], a)
        cons.append(ct)
    for ng in form.nogoods:  # binary no-good: at least one of the listed values must flip
        ones = [i for i, v in ng if v > 0.5]
        zeros = [i for i, v in ng if v <= 0.5]
        ct = solver.RowConstraint(1 - len(ones), inf, "")
        for i in ones:
            ct.SetCoefficient(xs[i], -1.0)
        for i in zeros:
            ct.SetCoefficient(xs[i], 1.0)
    objective = solver.Objective()
    for i, a in zip(form.obj_idx, form.obj_coef, strict=True):
        objective.SetCoefficient(xs[i], a)
    objective.SetOffset(form.obj_const)
    objective.SetMinimization()
    solver.SetTimeLimit(max(1, int(limits.time_limit * 1000)))
    if backend == "scip":
        solver.SetNumThreads(1)
        spec = f"randomization/randomseedshift = {limits.seed}\n"
        if limits.first_feasible:
            spec += "limits/solutions = 1\n"
        solver.SetSolverSpecificParametersAsString(spec)
    params = pywraplp.MPSolverParameters()
    if is_mip:
        params.SetDoubleParam(pywraplp.MPSolverParameters.RELATIVE_MIP_GAP, limits.relative_gap)
    started = time.perf_counter()
    stop = solver.InterruptSolve if backend == "scip" else (lambda: None)
    with _Watchdog(stop, should_stop, None) as dog:
        st = solver.Solve(params)
    seconds = time.perf_counter() - started
    res = RawResult(backend=backend, status="unknown", seconds=seconds)
    if dog.cancelled:
        res.status = "cancelled"
        return res
    near_limit = seconds >= 0.97 * limits.time_limit
    mapping = {pywraplp.Solver.OPTIMAL: "optimal", pywraplp.Solver.FEASIBLE: "feasible",
               pywraplp.Solver.INFEASIBLE: "infeasible", pywraplp.Solver.UNBOUNDED: "unbounded",
               pywraplp.Solver.NOT_SOLVED: "unknown", pywraplp.Solver.ABNORMAL: "error",
               pywraplp.Solver.MODEL_INVALID: "invalid"}
    res.status = mapping.get(st, "unknown")
    if res.status == "error" and near_limit:
        res.status = "unknown"
    if res.status in ("feasible", "unknown") and not (limits.first_feasible and backend == "scip"):
        res.time_limited = near_limit or res.status == "unknown"
    res.deterministic = not res.time_limited
    if res.status in ("optimal", "feasible"):
        res.x = [v.solution_value() for v in xs]
        res.objective = objective.Value()
        if not is_mip and res.status == "optimal":
            res.bound = res.objective  # LP optimality: primal and dual objectives agree (strong duality)
        else:
            bb = objective.BestBound()
            res.bound = bb if abs(bb) < 1e300 else None
        if want_duals and not is_mip and res.status == "optimal":
            res.duals = [ct.dual_value() for ct in cons]
            res.reduced_costs = [v.reduced_cost() for v in xs]
    return res
