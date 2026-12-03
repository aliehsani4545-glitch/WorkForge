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

import dataclasses

from .forms import CpSatPlan, Form, FRow, ceil_eps, floor_eps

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


# ---------------------------------------------------------------- HiGHS through SciPy (fallback)
# HiGHS ships inside SciPy, so it is a second, independent native binary: when OR-Tools cannot be loaded (for example
# when Windows application control refuses its DLLs) linear and mixed-integer models can still be solved locally.
# It is not a replacement for CP-SAT: all-different constraints and the Scheduling engine still need OR-Tools.
try:
    import numpy as _np
    from scipy.optimize import Bounds as _Bounds
    from scipy.optimize import LinearConstraint as _LinearConstraint
    from scipy.optimize import linprog as _linprog
    from scipy.optimize import milp as _milp
    from scipy.sparse import csr_matrix as _csr

    import scipy as _scipy

    HIGHS_VERSION: str | None = f"SciPy {_scipy.__version__}"
    HIGHS_ERROR: str | None = None
except (ImportError, OSError) as _exc:  # pragma: no cover - depends on the machine
    HIGHS_VERSION = None
    HIGHS_ERROR = f"SciPy's HiGHS could not be loaded: {type(_exc).__name__}: {_exc}"


def highs_available() -> bool:
    return HIGHS_ERROR is None


def _highs_matrix(form: Form) -> tuple[list[list[tuple[int, float]]], list[float | None], list[float | None]]:
    rows: list[list[tuple[int, float]]] = []
    lo: list[float | None] = []
    hi: list[float | None] = []
    for r in form.rows:
        rows.append(list(zip(r.idx, r.coef, strict=True)))
        lo.append(r.lo)
        hi.append(r.hi)
    for ng in form.nogoods:  # binary no-good: at least one of the listed values must flip (same row as solve_linear)
        ones = [i for i, v in ng if v > 0.5]
        zeros = [i for i, v in ng if v <= 0.5]
        rows.append([(i, -1.0) for i in ones] + [(i, 1.0) for i in zeros])
        lo.append(1.0 - len(ones))
        hi.append(None)
    return rows, lo, hi


def _sparse(rows: list[list[tuple[int, float]]], n: int, scale: list[float] | None = None):
    data, ri, ci = [], [], []
    for k, row in enumerate(rows):
        s = 1.0 if scale is None else scale[k]
        for i, a in row:
            data.append(s * a)
            ri.append(k)
            ci.append(i)
    return _csr((data, (ri, ci)), shape=(len(rows), n))


HIGHS_ALLDIFF_MAX_BINARIES = 20_000
FIRST_FEASIBLE_GAP = 1e9


def highs_alldiff_plan(form: Form) -> tuple[bool, str]:
    """Whether HiGHS can solve the form's all-different groups exactly by a binary linearization."""
    total = 0
    for name, idx, _guard in form.alldiff:
        for i in idx:
            if form.kinds[i] != "I" or form.lb[i] is None or form.ub[i] is None:
                return False, (f"all-different group '{name}' has a variable without finite integer bounds; the exact "
                               "linearization needs finite domains")
            total += int(round(form.ub[i])) - int(round(form.lb[i])) + 1  # type: ignore[arg-type]
    if total > HIGHS_ALLDIFF_MAX_BINARIES:
        return False, (f"the all-different linearization would need {total} binary variables, more than "
                       f"{HIGHS_ALLDIFF_MAX_BINARIES}")
    return True, ""


def _linearize_alldiff(form: Form) -> Form:
    """Exact MIP form of all-different: x_i = sum_v v*z_iv, sum_v z_iv = 1, and per value sum_i z_iv <= 1."""
    out = dataclasses.replace(form, kinds=list(form.kinds), lb=list(form.lb), ub=list(form.ub), rows=list(form.rows),
                              alldiff=[])
    for name, idx, _guard in form.alldiff:
        by_value: dict[int, list[int]] = {}
        for i in idx:
            lo, hi = int(round(form.lb[i])), int(round(form.ub[i]))  # type: ignore[arg-type]
            zs = []
            for v in range(lo, hi + 1):
                z = out.add_var("I", 0.0, 1.0)
                zs.append((z, v))
                by_value.setdefault(v, []).append(z)
            out.rows.append(FRow([z for z, _ in zs], [1.0] * len(zs), 1.0, 1.0, f"alldiff:{name}:one"))
            out.rows.append(FRow([i, *(z for z, _ in zs)], [1.0, *(-float(v) for _, v in zs)], 0.0, 0.0,
                                 f"alldiff:{name}:value"))
        for v, zs in sorted(by_value.items()):
            if len(zs) > 1:
                out.rows.append(FRow(zs, [1.0] * len(zs), None, 1.0, f"alldiff:{name}:{v}"))
    return out


def solve_highs(form: Form, limits: SolveLimits, should_stop: ShouldStop | None = None, *,
                want_duals: bool = False) -> RawResult:
    """Solve a linear or mixed-integer form with HiGHS (SciPy). Statuses are mapped literally.

    LPs go through ``linprog`` (it reports duals); MIPs through ``milp``. Neither call can be interrupted, so a
    cancel takes effect before the solve or at its time limit. Repeated solves gave identical solutions
    (measured, ``test_fallback_is_deterministic``) unless the time limit ended the search.
    """
    if HIGHS_ERROR is not None:
        return RawResult(backend="highs", status="error", message=HIGHS_ERROR)
    if should_stop is not None and should_stop():
        return RawResult(backend="highs", status="cancelled")
    if form.alldiff:
        ok, why = highs_alldiff_plan(form)
        if not ok:
            return RawResult(backend="highs", status="invalid", message=f"HiGHS cannot solve this model exactly: {why}")
        n_user = len(form.kinds)
        res = solve_highs(_linearize_alldiff(form), limits, should_stop, want_duals=False)
        if res.x is not None:
            res.x = res.x[:n_user]
        res.extra["alldiff_linearized"] = True
        return res
    n = len(form.kinds)
    c = _np.zeros(n)
    for i, a in zip(form.obj_idx, form.obj_coef, strict=True):
        c[i] += a
    rows, rlo, rhi = _highs_matrix(form)
    inf = _np.inf
    lb = [-inf if v is None else v for v in form.lb]
    ub = [inf if v is None else v for v in form.ub]
    is_mip = any(k == "I" for k in form.kinds)
    tl = max(0.05, limits.time_limit)
    started = time.perf_counter()
    res = RawResult(backend="highs", status="unknown")
    if not is_mip:
        # Rows as A_ub x <= b_ub (a row with a lower bound is negated) and A_eq x = b_eq; the map keeps the sign
        # needed to turn HiGHS marginals (d objective / d right-hand side) back into one dual per original row.
        ub_rows, b_ub, ub_map, eq_rows, b_eq, eq_map = [], [], [], [], [], []
        for k, row in enumerate(rows):
            lo_k, hi_k = rlo[k], rhi[k]
            if lo_k is not None and hi_k is not None and lo_k == hi_k:
                eq_rows.append(row)
                b_eq.append(hi_k)
                eq_map.append(k)
                continue
            if hi_k is not None:
                ub_rows.append(row)
                b_ub.append(hi_k)
                ub_map.append((k, 1.0))
            if lo_k is not None:
                ub_rows.append([(i, -a) for i, a in row])
                b_ub.append(-lo_k)
                ub_map.append((k, -1.0))
        out = _linprog(c, A_ub=_sparse(ub_rows, n) if ub_rows else None, b_ub=b_ub or None,
                       A_eq=_sparse(eq_rows, n) if eq_rows else None, b_eq=b_eq or None,
                       bounds=list(zip(lb, ub, strict=True)), method="highs",
                       options={"time_limit": tl, "presolve": True, "disp": False})
        res.seconds = time.perf_counter() - started
        status = {0: "optimal", 1: "unknown", 2: "infeasible", 3: "unbounded"}.get(out.status, "error")
        res.status = status
        if out.status == 1:
            res.time_limited = True
        if status == "optimal":
            res.x = [float(v) for v in out.x]
            res.objective = float(out.fun) + form.obj_const
            res.bound = res.objective  # LP optimality: primal and dual objectives agree (strong duality)
            if want_duals and form.nogoods == []:
                duals = [0.0] * len(form.rows)
                for (k, s), m in zip(ub_map, out.ineqlin.marginals, strict=True):
                    if k < len(form.rows):
                        duals[k] += s * float(m)
                for k, m in zip(eq_map, out.eqlin.marginals, strict=True):
                    if k < len(form.rows):
                        duals[k] += float(m)
                res.duals = duals
                res.reduced_costs = [float(a) + float(b) for a, b in zip(out.lower.marginals, out.upper.marginals,
                                                                         strict=True)]
    else:
        lo_v = _np.array([-inf if v is None else v for v in rlo]) if rows else None
        hi_v = _np.array([inf if v is None else v for v in rhi]) if rows else None
        cons = [_LinearConstraint(_sparse(rows, n), lo_v, hi_v)] if rows else []
        out = _milp(c, integrality=_np.array([1 if k == "I" else 0 for k in form.kinds]),
                    bounds=_Bounds(_np.array(lb, dtype=float), _np.array(ub, dtype=float)), constraints=cons,
                    options={"time_limit": tl, "presolve": True, "disp": False,
                             # first-feasible: an unreachable gap target ends the search at the first incumbent
                             "mip_rel_gap": FIRST_FEASIBLE_GAP if limits.first_feasible else limits.relative_gap})
        res.seconds = time.perf_counter() - started
        if out.status == 0 and limits.first_feasible:
            res.status = "feasible"  # stopped by the first-feasible gap target: optimality is not claimed
            res.extra["first_feasible"] = True
        elif out.status == 0:
            res.status = "optimal"
        elif out.status == 1:
            res.status = "feasible" if out.x is not None else "unknown"
            res.time_limited = True
        elif out.status == 2:
            res.status = "infeasible"
        elif out.status == 3:
            res.status = "unbounded"
        else:
            res.status = "error"
            res.message = str(out.message)
        if res.status in ("optimal", "feasible") and out.x is not None:
            res.x = [float(round(v)) if k == "I" else float(v) for v, k in zip(out.x, form.kinds, strict=True)]
            res.objective = float(c @ _np.array(res.x)) + form.obj_const
            bb = getattr(out, "mip_dual_bound", None)
            res.bound = float(bb) + form.obj_const if bb is not None and abs(bb) < 1e300 else None
            if res.status == "optimal" and res.bound is None:
                res.bound = res.objective
            tol = 1e-9 * max(1.0, abs(res.objective))
            if res.extra.get("first_feasible") and res.bound is not None and abs(res.bound - res.objective) <= tol:
                res.status = "optimal"  # the first incumbent was proven optimal by its own bound
    res.deterministic = not res.time_limited
    if should_stop is not None and should_stop():
        res.status = "cancelled"
    return res
