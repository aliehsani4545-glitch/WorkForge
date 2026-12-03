"""Schedule optimisation: construction + local search, with CP-SAT for proofs.

Pipeline of :func:`solve` (every phase works on the same soft objective, in the
same units, see :func:`heuristic.objective_value`):

1. **Construction** (:mod:`.heuristic`): a fairness-aware greedy schedule that
   respects every hard rule while it is built. Checked by the independent
   validator; if it is not valid (a slot could not be filled, a minimum shift
   count is not met), CP-SAT searches for a valid schedule instead, or proves
   that none exists.
2. **Local search**: simulated annealing with moves that keep every hard rule.
3. **CP-SAT polish**: CP-SAT starts from the local-search schedule. It may find
   a better one or prove it optimal, and it reports a lower bound, so the
   remaining gap to the optimum is measured instead of guessed.

Why this order (measured, docs/SCHEDULING_BENCHMARKS.md): CP-SAT alone found no
schedule for 60+ employees within practical limits and, when it did, schedules
far less balanced than the construction; the local search then reduces the
objective by a further 75-95 %.

Variables of the CP-SAT model: ``x[e, d, s]`` = employee ``e`` works shift ``s``
on day ``d``; created only for eligible cells (available, qualified, operated),
so absences and qualifications are facts, never relaxed. Hard-rule groups carry
an enforcement literal each. When the model is infeasible, it is re-solved with
those literals as assumptions and ``SufficientAssumptionsForInfeasibility`` names
a set of groups that cannot hold together (sufficient, not necessarily minimal).

Determinism: the construction is deterministic, the local search uses a seeded
RNG and an iteration budget derived from the time limit, and CP-SAT runs with
deterministic time. A wall-clock guard can still cut a phase short on a very
slow machine; the report then says the result may not be reproducible.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.engines.ortools_loader import cp_model, require_ortools
from app.engines.scheduling.heuristic import UNIT, construct, fixed_targets, improve, objective_value
from app.engines.scheduling.index import ProblemIndex, build_index
from app.engines.scheduling.metrics import compute_metrics, validate
from app.engines.scheduling.precheck import build_risks, precheck
from app.models.scheduling import (Assignment, Conflict, OptimisationPhase, OptimisationQuality,
                                   OptimisationReport, ResilienceEntry, ScheduleResult, SchedulingProblem,
                                   SolverOptions, SolveStatus)

StopCheck = Callable[[], bool]
Grid = list[list[int | None]]
# Local-search iterations per second of time limit (about half the limit on the reference machine),
# capped where the search had converged in every benchmark (400 x employees x weeks).
ITERATIONS_PER_SECOND = 15_000
ITERATIONS_PER_EMPLOYEE_WEEK = 400
MIN_POLISH_SECONDS = 1.0
BUILD_SECONDS_PER_EMPLOYEE_DAY = 0.0005   # measured: 7.5 s for 200 x 84 on a 2024 laptop CPU

_STATUS_TEXT = {
    SolveStatus.optimal: "Optimal: the solver proved that no schedule scores better under this fairness policy.",
    SolveStatus.feasible: "Feasible: all hard rules hold, but optimality was not proven within the time limit. "
                          "A better-balanced schedule may exist.",
    SolveStatus.infeasible: "Infeasible: the solver proved that no schedule satisfies every hard rule.",
    SolveStatus.unknown: "Unknown: the time limit ended before a schedule or a proof of infeasibility was found.",
    SolveStatus.cancelled: "Cancelled by the user before a schedule was found.",
}


@dataclass
class _Group:
    literal: cp_model.IntVar
    conflict: Conflict


class _Model:
    def __init__(self, idx: ProblemIndex, *, feasibility_only: bool = False, relaxable: bool = False) -> None:
        self.idx = idx
        self.m = cp_model.CpModel()
        self.x: dict[tuple[int, int, int], cp_model.IntVar] = {}
        self.by_emp: list[list[tuple[int, int, cp_model.IntVar]]] = [[] for _ in idx.employees]
        self.groups: list[_Group] = []
        self._relaxable = relaxable
        self._build(feasibility_only)

    def _group(self, conflict: Conflict) -> cp_model.IntVar:
        """Enforcement literal of a hard-rule group: fixed true unless the model is built for
        infeasibility explanation, where the literals become assumptions."""
        lit = self.m.new_bool_var(f"g{len(self.groups)}")
        self.groups.append(_Group(lit, conflict))
        if not self._relaxable:
            self.m.add(lit == 1)
        return lit

    def _build(self, feasibility_only: bool) -> None:
        idx, m, x = self.idx, self.m, self.x
        n_e, n_s = len(idx.employees), len(idx.shifts)
        for (e, d, s), ok in idx.eligible.items():
            if ok:
                x[(e, d, s)] = m.new_bool_var(f"x{e}_{d}_{s}")
                self.by_emp[e].append((d, s, x[(e, d, s)]))

        def day_vars(e: int, d: int) -> list[cp_model.IntVar]:
            return [x[(e, d, s)] for s in range(n_s) if (e, d, s) in x]

        # One shift per person per day (fact of the model).
        for e in range(n_e):
            for d in range(idx.days):
                vs = day_vars(e, d)
                if len(vs) > 1:
                    m.add_at_most_one(vs)

        # Coverage.
        for (d, s), cell in sorted(idx.cells.items()):
            vs = [x[(e, d, s)] for e in range(n_e) if (e, d, s) in x]
            sh = idx.shifts[s]
            if cell.required > 0:
                lit = self._group(Conflict(code="coverage", source="solver_core", day=d, shift_id=sh.id,
                                           message=f"Day {d} {sh.name} needs at least {cell.required}"))
                if vs:
                    m.add(sum(vs) >= cell.required).only_enforce_if(lit)
                else:
                    m.add_bool_or([lit.Not()])
            if vs and cell.maximum < len(vs):
                m.add(sum(vs) <= cell.maximum)

        # Locks (protected assignments).
        for lk in idx.problem.locks:
            e = idx.emp_pos[lk.employee_id]
            emp = idx.employees[e]
            lit = self._group(Conflict(code="lock", source="solver_core", day=lk.day, shift_id=lk.shift_id,
                                       employee_id=emp.id,
                                       message=f"Protected: {emp.name} on day {lk.day} "
                                               f"{'off' if lk.shift_id is None else lk.shift_id}"))
            if lk.shift_id is None:
                for v in day_vars(e, lk.day):
                    m.add(v == 0).only_enforce_if(lit)
            else:
                key = (e, lk.day, idx.shift_pos[lk.shift_id])
                if key in x:
                    m.add(x[key] == 1).only_enforce_if(lit)
                else:
                    m.add_bool_or([lit.Not()])

        # Per-employee rules.
        work: list[list[cp_model.LinearExprT]] = []
        for e, emp in enumerate(idx.employees):
            row = [sum(day_vars(e, d)) for d in range(idx.days)]
            work.append(row)
            if idx.rest_conflicts:
                lit = self._group(Conflict(code="min_rest", source="solver_core", employee_id=emp.id,
                                           message=f"{emp.name}: minimum rest of "
                                                   f"{idx.problem.rules.min_rest_hours:g} h"))
                for d in range(idx.days - 1):
                    for s1, s2 in idx.rest_conflicts:
                        a, b = x.get((e, d, s1)), x.get((e, d + 1, s2))
                        if a is not None and b is not None:
                            m.add_bool_or([a.Not(), b.Not()]).only_enforce_if(lit)
            k = idx.max_consecutive(e)
            if k < idx.days:
                lit = self._group(Conflict(code="max_consecutive", source="solver_core", employee_id=emp.id,
                                           message=f"{emp.name}: at most {k} consecutive working days"))
                for d in range(idx.days - k):
                    m.add(sum(row[d:d + k + 1]) <= k).only_enforce_if(lit)
            total = sum(row)
            if emp.max_shifts is not None:
                lit = self._group(Conflict(code="max_shifts", source="solver_core", employee_id=emp.id,
                                           message=f"{emp.name}: at most {emp.max_shifts} shifts"))
                m.add(total <= emp.max_shifts).only_enforce_if(lit)
            if emp.min_shifts is not None:
                lit = self._group(Conflict(code="min_shifts", source="solver_core", employee_id=emp.id,
                                           message=f"{emp.name}: at least {emp.min_shifts} shifts"))
                m.add(total >= emp.min_shifts).only_enforce_if(lit)

        if not feasibility_only:
            self._objective()

    def _objective(self) -> None:
        """Linear soft objective in the units of :mod:`.heuristic` (shared fixed targets), so CP-SAT,
        the local search and :func:`heuristic.objective_value` score a schedule identically.

        Deviations use ``dv >= value - target`` and ``dv >= target - value`` (and ``mx >= dv`` for the
        worst-off term). That is exact at the optimum but leaves slack in intermediate solutions, so the
        reported objective is always recomputed from the schedule. (This also avoids add_abs_equality,
        which mis-negated constant offsets in OR-Tools 9.12.)"""
        idx, m, x = self.idx, self.m, self.x
        pol = idx.problem.fairness
        tg = fixed_targets(idx)
        n_e, n_s = len(idx.employees), len(idx.shifts)
        terms: list[cp_model.LinearExprT] = []

        def balanced(values: list[cp_model.LinearExprT], targets: list[int], active: list[bool], scale: int,
                     bound: int, name: str, weight: int, with_max: int = 0) -> None:
            devs = []
            for e in range(n_e):
                if not active[e]:
                    continue
                dv = m.new_int_var(0, bound, f"{name}{e}")
                m.add(dv >= values[e] * scale - targets[e])
                m.add(dv >= targets[e] - values[e] * scale)
                devs.append(dv)
            if not devs:
                return
            if weight:
                terms.append(weight * sum(devs))
            if with_max:
                mx = m.new_int_var(0, bound, f"{name}max")
                for dv in devs:
                    m.add(mx >= dv)
                terms.append(with_max * len(devs) * mx)

        if pol.load_balance or pol.max_deviation:
            loads = [sum(idx.load_units[s] * v for _d, s, v in self.by_emp[e]) + tg.history[e] for e in range(n_e)]
            bound = max(idx.load_units, default=0) * idx.days + sum(tg.load) + sum(map(abs, tg.history)) + 1
            balanced(loads, tg.load, tg.has_load_target, 1, bound, "ld", pol.load_balance, pol.max_deviation)
        if pol.weekend_balance:
            wk = [sum(v for d, _s, v in self.by_emp[e] if idx.weekend[d]) for e in range(n_e)]
            balanced(wk, tg.weekend, tg.has_weekend_target, UNIT, UNIT * (idx.days + 1) + max(tg.weekend, default=0),
                     "wk", pol.weekend_balance)
        for tag, (tagged, targets) in tg.tags.items():
            vals = [sum(v for _d, s, v in self.by_emp[e] if s in tagged) for e in range(n_e)]
            balanced(vals, targets, [t > 0 for t in targets], UNIT, UNIT * (idx.days + 1) + max(targets, default=0),
                     f"t_{tag}_", pol.tag_balance[tag])
        if pol.preferences:
            avoid = [{idx.shift_pos[s] for s in emp.avoid_shift_ids} for emp in idx.employees]
            pref = [v for (e, _d, s), v in x.items() if s in avoid[e]]
            if pref:
                terms.append(pol.preferences * UNIT * sum(pref))
        if pol.stability and idx.problem.baseline:
            for b in idx.problem.baseline:
                key = (idx.emp_pos[b.employee_id], b.day, idx.shift_pos[b.shift_id])
                if key in x:
                    terms.append(pol.stability * UNIT * (1 - x[key]))
                else:
                    terms.append(pol.stability * UNIT)  # cannot be kept: constant penalty
        if pol.overstaffing:
            for (d, s), cell in idx.cells.items():
                vs = [x[(e, d, s)] for e in range(n_e) if (e, d, s) in x]
                if len(vs) > cell.required:
                    terms.append(pol.overstaffing * UNIT * (sum(vs) - cell.required))
        if terms:
            m.minimize(sum(terms))


class _Stopper:
    """Stops the search when ``should_stop`` turns true (polled; CP-SAT has no async cancel)."""

    def __init__(self, solver: cp_model.CpSolver, should_stop: StopCheck | None) -> None:
        self._solver = solver
        self._should_stop = should_stop
        self._done = threading.Event()
        self.stopped = False
        self.deadline_hit = False
        self._thread: threading.Thread | None = None
        # Hard wall-clock deadline enforced from outside the solver (its own limits are not always
        # honoured promptly on large models).
        self._deadline = time.monotonic() + float(solver.parameters.max_time_in_seconds)

    def __enter__(self) -> _Stopper:
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()
        return self

    def _watch(self) -> None:
        while not self._done.wait(0.1):
            if self._should_stop is not None and self._should_stop():
                self.stopped = True
                self._solver.stop_search()
                return
            if time.monotonic() > self._deadline:
                self.deadline_hit = True
                self._solver.stop_search()
                return

    def __exit__(self, *_: object) -> None:
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


def _solver(opts: SolverOptions, time_limit: float | None = None, *, portfolio: bool = False) -> cp_model.CpSolver:
    """``portfolio``: in deterministic mode, use CP-SAT's interleaved subsolver portfolio, which is
    reproducible and includes the local-search feasibility finders that large rosters need (plain
    single-worker search found no schedule at all for 60+ employees over 8+ weeks)."""
    solver = cp_model.CpSolver()
    limit = time_limit if time_limit is not None else opts.time_limit_seconds
    if opts.workers == 1 and portfolio:
        solver.parameters.max_deterministic_time = limit
        solver.parameters.max_time_in_seconds = limit * 3
        solver.parameters.random_seed = opts.random_seed
        solver.parameters.num_workers = 8
        solver.parameters.interleave_search = True
        return solver
    if opts.workers == 1:
        # Deterministic time makes a time-limited run reproducible on the same build; the wall-clock
        # limit is only a safety net for slow machines.
        solver.parameters.max_deterministic_time = limit
        solver.parameters.max_time_in_seconds = limit * 3
    else:
        solver.parameters.max_time_in_seconds = limit
    solver.parameters.num_workers = opts.workers
    solver.parameters.random_seed = opts.random_seed
    return solver


def _map_status(code: int, stopped: bool) -> SolveStatus:
    if code == cp_model.OPTIMAL:
        return SolveStatus.optimal
    if code == cp_model.FEASIBLE:
        return SolveStatus.feasible
    if code == cp_model.INFEASIBLE:
        return SolveStatus.infeasible
    return SolveStatus.cancelled if stopped else SolveStatus.unknown


def _core(idx: ProblemIndex, opts: SolverOptions) -> list[Conflict]:
    """Re-solve with group literals as assumptions; return a sufficient conflicting set."""
    model = _Model(idx, feasibility_only=True, relaxable=True)
    if not model.groups:
        return []
    model.m.add_assumptions([g.literal for g in model.groups])
    solver = _solver(SolverOptions(time_limit_seconds=opts.time_limit_seconds, random_seed=opts.random_seed,
                                   workers=1))
    if solver.solve(model.m) != cp_model.INFEASIBLE:
        return []
    by_index = {g.literal.Index(): g.conflict for g in model.groups}
    return [by_index[i] for i in solver.sufficient_assumptions_for_infeasibility() if i in by_index]


def _grid_from(model: _Model, solver: cp_model.CpSolver, idx: ProblemIndex) -> Grid:
    grid: Grid = [[None] * idx.days for _ in idx.employees]
    for (e, d, s), v in model.x.items():
        if solver.value(v):
            grid[e][d] = s
    return grid


def _assignments(idx: ProblemIndex, grid: Grid) -> list[Assignment]:
    return [Assignment(employee_id=idx.employees[e].id, day=d, shift_id=idx.shifts[s].id)
            for d in range(idx.days) for s in range(len(idx.shifts)) for e in range(len(idx.employees))
            if grid[e][d] == s]


def _is_valid(idx: ProblemIndex, grid: Grid) -> bool:
    violations, _ = validate(idx, _assignments(idx, grid))
    return not violations


def _hint(model: _Model, grid: Grid) -> None:
    for (e, d, s), v in model.x.items():
        model.m.add_hint(v, 1 if grid[e][d] == s else 0)


def _quality_text(quality: OptimisationQuality, gap: float | None) -> str:
    gap_text = (f" The proven lower bound leaves a gap of {gap:.1f} %: the best possible schedule scores "
                "somewhere between the bound and this schedule (bounds from the solver's relaxation are often "
                "weak, so the true gap is usually smaller)." if gap is not None else
                " No lower bound was proven, so the distance to the best possible schedule is not measured.")
    return {
        OptimisationQuality.proven_optimal: "Proven optimal: CP-SAT proved that no schedule scores better "
                                            "under this fairness policy.",
        OptimisationQuality.optimised: "Optimised, not proven optimal: the local search ran its full "
                                       "budget and CP-SAT did not find a better schedule." + gap_text,
        OptimisationQuality.partially_optimised: "Partially optimised: the improvement phase was stopped "
                                                 "early (time limit or cancellation)." + gap_text,
        OptimisationQuality.not_optimised: "Not optimised: the schedule satisfies every hard rule, but its "
                                           "fairness was not optimised.",
    }[quality]


def _feasibility_search(idx: ProblemIndex, partial: Grid, opts: SolverOptions, budget: float,
                        should_stop: StopCheck | None) -> tuple[SolveStatus, Grid | None, bool]:
    """CP-SAT search for any valid schedule (hinted with the partial construction).
    Returns status, grid and whether the wall-clock guard fired."""
    feas = _Model(idx, feasibility_only=True)
    if opts.workers > 1:
        # Only the parallel (non-interleaved) search gets the construction as a hint. The construction broke a
        # hard rule, so the hint is infeasible, and CP-SAT 9.12's interleaved portfolio aborts the whole process
        # ("Check failed: heuristics.fixed_search != nullptr") when it tries to repair an infeasible hint on an
        # infeasible model. Regression test: test_infeasible_scenario_with_failed_construction_does_not_abort.
        _hint(feas, partial)
    solver = _solver(opts, max(budget, 0.1), portfolio=True)
    with _Stopper(solver, should_stop) as stopper:
        code = solver.solve(feas.m)
    status = _map_status(code, stopper.stopped)
    grid = _grid_from(feas, solver, idx) if status in (SolveStatus.optimal, SolveStatus.feasible) else None
    return status, grid, stopper.deadline_hit


def solve(problem: SchedulingProblem, opts: SolverOptions | None = None, *,
          should_stop: StopCheck | None = None, explain_infeasibility: bool = True) -> ScheduleResult:
    require_ortools()
    opts = opts or SolverOptions()
    started = time.perf_counter()
    budget = opts.time_limit_seconds
    idx = build_index(problem)
    conflicts, tight = precheck(idx)
    tg = fixed_targets(idx)
    phases: list[OptimisationPhase] = []
    notes: list[str] = [
        "Fairness target: required weighted workload shared in proportion to FTE x available days."]
    reproducible = True
    stopped = False
    status = SolveStatus.unknown

    # 1. Construction (and, if it fails, a CP-SAT feasibility search).
    t = time.perf_counter()
    built = construct(idx, tg)
    grid: Grid | None = None
    construction_objective: float | None = None
    if _is_valid(idx, built):
        grid = built
        construction_objective = float(objective_value(idx, grid, tg))
        phases.append(OptimisationPhase(name="construction", seconds=round(time.perf_counter() - t, 3),
                                        objective=construction_objective,
                                        outcome="Valid schedule built by the fairness-aware construction."))
    else:
        phases.append(OptimisationPhase(name="construction", seconds=round(time.perf_counter() - t, 3),
                                        outcome="The construction could not satisfy every hard rule; CP-SAT "
                                                "searches for a valid schedule instead."))
        t = time.perf_counter()
        status, grid, guard = _feasibility_search(idx, built, opts, budget * 0.5, should_stop)
        reproducible = reproducible and not guard
        outcome = {SolveStatus.infeasible: "CP-SAT proved that no schedule satisfies every hard rule.",
                   SolveStatus.cancelled: "Cancelled before a valid schedule was found."}.get(
            status, "CP-SAT found a schedule that satisfies every hard rule." if grid is not None else
            "No schedule and no proof of infeasibility within the time limit.")
        phases.append(OptimisationPhase(
            name="feasibility_search", seconds=round(time.perf_counter() - t, 3),
            objective=float(objective_value(idx, grid, tg)) if grid is not None else None, outcome=outcome))

    best_bound: float | None = None
    quality = OptimisationQuality.not_optimised
    proven = False
    if grid is not None:
        # 2. Local search.
        t = time.perf_counter()
        cap = ITERATIONS_PER_EMPLOYEE_WEEK * len(idx.employees) * max(1, idx.days // 7)
        iterations = max(1000, min(cap, int(ITERATIONS_PER_SECOND * budget)))
        grid, stats = improve(idx, grid, seed=opts.random_seed, iterations=iterations,
                              time_limit=max(2 * budget, 1.0), should_stop=should_stop, tg=tg)
        stopped = stats.stopped_by_user
        if stats.stopped_by_time:
            reproducible = False
            notes.append("The local search was stopped by its wall-clock guard on this machine; "
                         "the result may differ on a faster machine.")
        phases.append(OptimisationPhase(
            name="local_search", seconds=round(time.perf_counter() - t, 3), objective=float(stats.final_objective),
            outcome=f"{stats.iterations} of {iterations} iterations, {stats.accepted} accepted moves; objective "
                    f"{stats.initial_objective} -> {stats.final_objective}."))
        complete = not (stats.stopped_by_time or stats.stopped_by_user)
        quality = OptimisationQuality.optimised if complete else OptimisationQuality.partially_optimised

        # 3. CP-SAT polish + lower bound, starting from the local-search schedule.
        if not stopped:
            t = time.perf_counter()
            # Polish gets half the limit minus the estimated model build, in CP-SAT deterministic time. Whether it runs at all is decided from
            # the problem size and the limit only (never from elapsed wall time), so the same input gives the
            # same phases, bound and schedule on any machine. Building the model takes about 7 s for
            # 200 employees x 84 days, so polish is skipped when the estimated build would not fit.
            build_estimate = BUILD_SECONDS_PER_EMPLOYEE_DAY * len(idx.employees) * idx.days
            polish_budget = budget * 0.5 - build_estimate
            run_polish = polish_budget >= MIN_POLISH_SECONDS
        if not stopped and not run_polish:
            notes.append(f"CP-SAT polish skipped: building the model for {len(idx.employees)} employees x {idx.days} "
                         f"days needs about {build_estimate:.0f} s, more than half of the {budget:.0f} s limit allows. "
                         "There is therefore no lower bound and no optimality gap; a longer time limit gives one.")
            phases.append(OptimisationPhase(name="cp_sat_polish", seconds=0.0,
                                            objective=float(objective_value(idx, grid, tg)),
                                            outcome="Skipped: the model would not fit in the time limit."))
        elif not stopped:
            model = _Model(idx)
            _hint(model, grid)
            polish = _solver(opts, polish_budget, portfolio=True)
            # CP-SAT's deterministic time does not track wall time at a fixed rate on these models (measured
            # 3-6 s per unit depending on size), so the polish is bounded by the remaining wall-clock limit.
            # Consequence, reported below: the lower bound may vary between runs, and if CP-SAT improves the
            # schedule within that limit the result is flagged as not reproducible.
            polish_wall = max(budget - (time.perf_counter() - started), MIN_POLISH_SECONDS)
            polish.parameters.max_time_in_seconds = polish_wall
            with _Stopper(polish, should_stop) as stp:
                code = polish.solve(model.m)
            stopped = stp.stopped
            current = objective_value(idx, grid, tg)
            outcome = "CP-SAT did not find a better schedule."
            if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                best_bound = float(polish.best_objective_bound)
                cand = _grid_from(model, polish, idx)
                cand_obj = objective_value(idx, cand, tg)
                if cand_obj < current and _is_valid(idx, cand):
                    grid, current = cand, cand_obj
                    outcome = f"CP-SAT improved the objective to {cand_obj}."
                if code == cp_model.OPTIMAL and current <= best_bound + 1e-6:
                    proven = True
                    outcome = "CP-SAT proved the schedule optimal."
            elif code == cp_model.INFEASIBLE:
                notes.append("Internal check: CP-SAT reported a valid schedule as infeasible. Please report this.")
            wall_limited = stp.deadline_hit or polish.wall_time >= 0.95 * polish_wall
            if wall_limited and not proven:
                if best_bound is not None:
                    notes.append("The CP-SAT lower bound was computed within the wall-clock time limit, so it may "
                                 "differ slightly between runs or machines; the schedule itself does not depend on it.")
                if outcome.startswith("CP-SAT improved"):
                    reproducible = False
                    notes.append("CP-SAT improved the schedule within a wall-clock limit: the same input may give "
                                 "a different schedule on another run or machine.")
            phases.append(OptimisationPhase(name="cp_sat_polish", seconds=round(time.perf_counter() - t, 3),
                                            objective=float(current), outcome=outcome))
        if proven:
            quality = OptimisationQuality.proven_optimal
        elif stopped:
            quality = OptimisationQuality.partially_optimised
        status = SolveStatus.optimal if proven else (SolveStatus.cancelled if stopped else SolveStatus.feasible)

    if opts.workers > 1:
        reproducible = False
        notes.insert(0, f"CP-SAT used {opts.workers} parallel workers: results may differ between runs.")
    else:
        notes.insert(0, f"Deterministic solve (seed {opts.random_seed}).")

    if status == SolveStatus.infeasible and explain_infeasibility:
        core = _core(idx, opts)
        conflicts = conflicts + core
        if not core and not [c for c in conflicts if c.source == "precheck"]:
            notes.append("The solver proved infeasibility but could not isolate the conflicting rules within "
                         "the time limit.")

    assignments = _assignments(idx, grid) if grid is not None else []
    optimisation = None
    objective = None
    if grid is not None:
        violations, shortfalls = validate(idx, assignments)
        employees, fairness = compute_metrics(idx, assignments)
        objective = float(objective_value(idx, grid, tg))
        gap = None
        if best_bound is not None:
            gap = round(max(0.0, (objective - best_bound) / objective * 100), 2) if objective > 0 else 0.0
        optimisation = OptimisationReport(
            quality=quality, objective=objective, lower_bound=best_bound, gap_percent=gap,
            construction_objective=construction_objective, phases=phases, deterministic=reproducible,
            explanation=_quality_text(quality, gap))
    else:
        violations, shortfalls, employees, fairness = [], [], [], None
    if violations:
        notes.append("Internal check failed: the output violates hard rules. Do not use this schedule.")
    risk_conflicts = conflicts if status == SolveStatus.infeasible else []
    risks = build_risks(idx, risk_conflicts, tight, fairness, shortfalls)
    return ScheduleResult(
        status=status, status_explanation=_STATUS_TEXT[status], objective=objective, best_bound=best_bound,
        wall_time_seconds=round(time.perf_counter() - started, 3), assignments=assignments, employees=employees,
        fairness=fairness, coverage_shortfalls=shortfalls, tight_cells=tight,
        conflicts=conflicts if status == SolveStatus.infeasible else [c for c in conflicts if c.source == "precheck"],
        hard_violations=violations, risks=risks, notes=notes, optimisation=optimisation)


def feasible_without(problem: SchedulingProblem, employee_id: str, opts: SolverOptions,
                     should_stop: StopCheck | None = None) -> ResilienceEntry:
    """Feasibility of the horizon with one employee absent throughout (no objective). A valid
    construction proves feasibility; otherwise CP-SAT decides."""
    require_ortools()
    emp = next(e for e in problem.employees if e.id == employee_id)
    reduced = problem.model_copy(update={
        "employees": [e for e in problem.employees if e.id != employee_id],
        "locks": [lk for lk in problem.locks if lk.employee_id != employee_id],
        "baseline": None,
    })
    if not reduced.employees:
        return ResilienceEntry(employee_id=emp.id, name=emp.name, feasible_without=False,
                               status=SolveStatus.infeasible)
    idx = build_index(reduced)
    built = construct(idx)
    if _is_valid(idx, built):
        return ResilienceEntry(employee_id=emp.id, name=emp.name, feasible_without=True,
                               status=SolveStatus.feasible)
    status, grid, _guard = _feasibility_search(idx, built, opts, opts.time_limit_seconds, should_stop)
    verdict = True if grid is not None else (False if status == SolveStatus.infeasible else None)
    return ResilienceEntry(employee_id=emp.id, name=emp.name, feasible_without=verdict, status=status)
