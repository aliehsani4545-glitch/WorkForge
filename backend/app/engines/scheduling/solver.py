"""CP-SAT scheduling model.

Variables: ``x[e, d, s]`` = employee ``e`` works shift ``s`` on day ``d``; created
only for eligible cells (available, qualified, operated), so absences and
qualifications are facts, never relaxed.

Hard-rule groups carry an enforcement literal each (coverage per cell, every
lock, rest / consecutive-day / shift-count limits per employee). When the
model is infeasible, it is re-solved with those literals as assumptions and
``SufficientAssumptionsForInfeasibility`` names a set of groups that cannot
hold together. That set is sufficient, not necessarily minimal.

Determinism: one worker plus a fixed seed gives reproducible results; more
workers are faster but not reproducible (reported in ``notes``). A result
stopped by the time limit is ``feasible``, never ``optimal``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from ortools.sat.python import cp_model

from app.engines.scheduling.index import LOAD_SCALE, ProblemIndex, build_index
from app.engines.scheduling.metrics import compute_metrics, history, tag_shares, validate
from app.engines.scheduling.precheck import build_risks, precheck
from app.models.scheduling import (Assignment, Conflict, ResilienceEntry, ScheduleResult, SchedulingProblem,
                                   SolverOptions, SolveStatus)

StopCheck = Callable[[], bool]
FALLBACK_NOTE = ("The fairness optimisation found no schedule within the time limit, so a schedule that "
                 "satisfies every hard rule was found without optimising fairness. Allow more time for a "
                 "balanced schedule.")
SHARE_SCALE = 1000
# One penalty unit = one weighted hour of deviation (or one shift of count imbalance) at weight 1.
PENALTY_UNIT = LOAD_SCALE * SHARE_SCALE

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
        idx, m, x = self.idx, self.m, self.x
        pol = idx.problem.fairness
        hist = history(idx)
        n_e, n_s = len(idx.employees), len(idx.shifts)
        terms: list[cp_model.LinearExprT] = []

        # Fixed targets: the *required* workload (minimum staffing) plus counted history, shared by
        # capacity. With the overstaffing penalty the solver assigns close to the minimum, so these
        # match the reported targets (which share the load actually assigned). A target tied to the
        # variable total would be exact but makes the model far harder to solve.
        req_load = 0
        req_weekend = 0
        req_tag: dict[str, int] = {}
        for (d, s), cell in idx.cells.items():
            req_load += cell.required * idx.load_units[s]
            req_weekend += cell.required * int(idx.weekend[d])
            for t in idx.shifts[s].tags:
                req_tag[t] = req_tag.get(t, 0) + cell.required

        def balanced(values: list[cp_model.LinearExprT], targets: list[float], unit: int, bound: int,
                     name: str, weight: int, with_max: int = 0) -> None:
            """Penalise |value_e - target_e| (in ``unit`` steps) per employee with a positive target share."""
            devs = []
            for e in range(n_e):
                if targets[e] <= 0:
                    continue
                dv = m.new_int_var(0, bound * unit, f"{name}{e}")
                # Explicit difference variable: OR-Tools 9.12 add_abs_equality mis-negates the constant
                # offset of a compound expression (see test_abs_equality_offset_workaround).
                diff = m.new_int_var(-bound * unit, bound * unit, f"{name}d{e}")
                m.add(diff == values[e] * unit - round(targets[e] * unit))
                m.add_abs_equality(dv, diff)
                devs.append(dv)
            if not devs:
                return
            if weight:
                terms.append(weight * sum(devs))
            if with_max:
                mx = m.new_int_var(0, bound * unit, f"{name}max")
                m.add_max_equality(mx, devs)
                terms.append(with_max * len(devs) * mx)

        if pol.load_balance or pol.max_deviation:
            hist_units = [round(h * LOAD_SCALE) for h in hist]
            total = req_load + sum(hist_units)
            loads = [sum(idx.load_units[s] * v for _d, s, v in self.by_emp[e]) + hist_units[e] for e in range(n_e)]
            bound = max(idx.load_units, default=0) * idx.days + total + 1
            balanced(loads, [total * sh for sh in idx.capacity_share], SHARE_SCALE, bound, "ld",
                     pol.load_balance, pol.max_deviation)
        if pol.weekend_balance:
            wk = [sum(v for d, _s, v in self.by_emp[e] if idx.weekend[d]) for e in range(n_e)]
            balanced(wk, [req_weekend * sh for sh in idx.capacity_share], PENALTY_UNIT, idx.days + 1, "wk",
                     pol.weekend_balance)
        for tag, w in sorted(pol.tag_balance.items()):
            if not w:
                continue
            tagged = {s for s in range(n_s) if tag in idx.shifts[s].tags}
            if not tagged:
                continue
            shares = tag_shares(idx, tag)
            vals = [sum(v for _d, s, v in self.by_emp[e] if s in tagged) for e in range(n_e)]
            balanced(vals, [req_tag.get(tag, 0) * sh for sh in shares], PENALTY_UNIT, idx.days + 1,
                     f"t_{tag}_", w)

        if pol.preferences:
            avoid = [{idx.shift_pos[s] for s in emp.avoid_shift_ids} for emp in idx.employees]
            pref = [v for (e, _d, s), v in x.items() if s in avoid[e]]
            if pref:
                terms.append(pol.preferences * PENALTY_UNIT * sum(pref))
        if pol.stability and idx.problem.baseline:
            kept = []
            for b in idx.problem.baseline:
                key = (idx.emp_pos[b.employee_id], b.day, idx.shift_pos[b.shift_id])
                if key in x:
                    kept.append(1 - x[key])
                else:
                    terms.append(pol.stability * PENALTY_UNIT)  # cannot be kept: constant penalty
            if kept:
                terms.append(pol.stability * PENALTY_UNIT * sum(kept))
        if pol.overstaffing:
            for (d, s), cell in idx.cells.items():
                vs = [x[(e, d, s)] for e in range(n_e) if (e, d, s) in x]
                if len(vs) > cell.required:
                    terms.append(pol.overstaffing * PENALTY_UNIT * (sum(vs) - cell.required))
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


def solve(problem: SchedulingProblem, opts: SolverOptions | None = None, *,
          should_stop: StopCheck | None = None, explain_infeasibility: bool = True) -> ScheduleResult:
    opts = opts or SolverOptions()
    started = time.perf_counter()
    idx = build_index(problem)
    conflicts, tight = precheck(idx)
    model = _Model(idx)
    solver = _solver(opts)
    with _Stopper(solver, should_stop) as stopper:
        code = solver.solve(model.m)
    status = _map_status(code, stopper.stopped)
    notes: list[str] = []
    if opts.workers > 1:
        notes.append(f"Solved with {opts.workers} parallel workers: results may differ between runs.")
    else:
        notes.append(f"Deterministic solve (1 worker, seed {opts.random_seed}).")
    notes.append("Fairness target: required weighted workload shared in proportion to FTE x available days.")

    assignments: list[Assignment] = []
    objective = best_bound = None
    if status in (SolveStatus.optimal, SolveStatus.feasible) or (
            status == SolveStatus.cancelled and code == cp_model.FEASIBLE):
        for (e, d, s), v in sorted(model.x.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0])):
            if solver.value(v):
                assignments.append(Assignment(employee_id=idx.employees[e].id, day=d, shift_id=idx.shifts[s].id))
        if model.m.has_objective():
            objective = float(solver.objective_value)
            best_bound = float(solver.best_objective_bound)
    if status == SolveStatus.unknown:
        # Fallback: find any schedule that satisfies every hard rule (or prove there is none).
        feas = _Model(idx, feasibility_only=True)
        s2 = _solver(opts, portfolio=True)
        with _Stopper(s2, should_stop) as st2:
            code2 = s2.solve(feas.m)
        status2 = _map_status(code2, st2.stopped)
        if status2 in (SolveStatus.optimal, SolveStatus.feasible):
            status = SolveStatus.feasible
            for (e, d, s), v in sorted(feas.x.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0])):
                if s2.value(v):
                    assignments.append(Assignment(employee_id=idx.employees[e].id, day=d, shift_id=idx.shifts[s].id))
            notes.append(FALLBACK_NOTE)
        elif status2 in (SolveStatus.infeasible, SolveStatus.cancelled):
            status = status2

    if status == SolveStatus.infeasible and explain_infeasibility:
        core = _core(idx, opts)
        conflicts = conflicts + core
        if not core and not [c for c in conflicts if c.source == "precheck"]:
            notes.append("The solver proved infeasibility but could not isolate the conflicting rules within "
                         "the time limit.")

    if assignments:
        violations, shortfalls = validate(idx, assignments)
        employees, fairness = compute_metrics(idx, assignments)
    else:
        violations, shortfalls, employees, fairness = [], [], [], None
    if violations:
        notes.append("Internal check failed: the solver output violates hard rules. Do not use this schedule.")
    risk_conflicts = conflicts if status == SolveStatus.infeasible else []
    risks = build_risks(idx, risk_conflicts, tight, fairness, shortfalls)
    return ScheduleResult(
        status=status, status_explanation=_STATUS_TEXT[status], objective=objective, best_bound=best_bound,
        wall_time_seconds=round(time.perf_counter() - started, 3), assignments=assignments, employees=employees,
        fairness=fairness, coverage_shortfalls=shortfalls, tight_cells=tight,
        conflicts=conflicts if status == SolveStatus.infeasible else [c for c in conflicts if c.source == "precheck"],
        hard_violations=violations, risks=risks, notes=notes)


def feasible_without(problem: SchedulingProblem, employee_id: str, opts: SolverOptions,
                     should_stop: StopCheck | None = None) -> ResilienceEntry:
    """Feasibility of the horizon with one employee absent throughout (no objective)."""
    emp = next(e for e in problem.employees if e.id == employee_id)
    reduced = problem.model_copy(update={
        "employees": [e for e in problem.employees if e.id != employee_id],
        "locks": [lk for lk in problem.locks if lk.employee_id != employee_id],
        "baseline": None,
    })
    if not reduced.employees:
        return ResilienceEntry(employee_id=emp.id, name=emp.name, feasible_without=False,
                               status=SolveStatus.infeasible)
    model = _Model(build_index(reduced), feasibility_only=True)
    solver = _solver(opts, portfolio=True)
    with _Stopper(solver, should_stop) as stopper:
        code = solver.solve(model.m)
    status = _map_status(code, stopper.stopped)
    verdict = True if status in (SolveStatus.optimal, SolveStatus.feasible) else (
        False if status == SolveStatus.infeasible else None)
    return ResilienceEntry(employee_id=emp.id, name=emp.name, feasible_without=verdict, status=status)
