"""Staffing simulation on a solved schedule: random absences, demand increases and unavailable people.

For every run and every scheduled person-day, an unplanned absence is drawn. With a mean spell length
of 1 day, days are independent (absent with probability ``absence_rate``). With a longer mean spell
``L``, absence follows a two-state Markov chain per person (continue with ``1 - 1/L``, start with
``rate / (L (1 - rate))``) whose long-run absent share equals ``absence_rate``; day 0 starts in that
long-run state. People listed as unavailable lose every assignment in their window. Demand changes are
applied to every operated cell of the chosen shifts: ``ceil(required x (1 + percent/100)) + staff``,
floored at 0.

Replacement ``reassign_idle`` greedily calls in people who are not working that day, not absent or
unavailable, qualified and available in the scheduling model, when the minimum-rest, consecutive-day,
shift-limit and lock rules allow it (fewest shifts first, then model order). It never re-solves the
schedule. A bounded sample of repaired schedules is re-checked by the scheduling engine's independent
validator, and rule violations not already present in the source schedule are reported.

Every run draws from one seeded stream per run index, shared by all scenarios (common random numbers).
"""

from __future__ import annotations

import math

import numpy as np

from app.core.errors import ValidationFailed
from app.engines.scheduling.index import build_index
from app.engines.scheduling.metrics import validate
from app.engines.simulation import distributions as D
from app.engines.simulation.common import CancelCheck, Progress, histogram, noop_progress, short_stats
from app.models.scheduling import Assignment, SchedulingProblem
from app.models.simulation import (StaffingCell, StaffingDay, StaffingModel, StaffingOutcome, StaffingResult,
                                   StaffingScenario)

MAX_WORK = 60_000_000  # runs x employees x days
MAX_RUN_DAYS = 4_000_000  # runs x days (per-day distributions are kept)
VALIDATION_SAMPLES = 20
REPAIR_CODES = {"multiple_shifts_same_day", "unqualified", "shift_not_operated", "insufficient_rest",
                "max_consecutive_days", "max_shifts", "absent"}


def chain_parameters(sc: StaffingScenario) -> tuple[float, float]:
    """(start probability, continue probability)."""
    r, length = sc.absence_rate, sc.mean_absence_days
    if length <= 1.0:
        return r, r
    p_cont = 1.0 - 1.0 / length
    p_start = r / (length * (1.0 - r)) if r < 1 else 1.0
    if p_start > 1.0:
        raise ValidationFailed(f"Scenario '{sc.name}': an absence rate of {r:g} cannot be reached with spells of "
                               f"{length:g} days on average; lower one of them", code="invalid_absence_model")
    return p_start, p_cont


def validate_staffing(model: StaffingModel, problem: SchedulingProblem) -> None:
    emp_ids = {e.id for e in problem.employees}
    shift_ids = {s.id for s in problem.shifts}
    for sc in model.scenarios:
        chain_parameters(sc)
        for u in sc.unavailable:
            if u.employee_id not in emp_ids:
                raise ValidationFailed(f"Scenario '{sc.name}': unknown employee '{u.employee_id}'",
                                       code="unknown_reference")
            if u.to_day < u.from_day:
                raise ValidationFailed(f"Scenario '{sc.name}': unavailability ends before it starts",
                                       code="invalid_scenario")
        for s in sc.demand_shift_ids:
            if s not in shift_ids:
                raise ValidationFailed(f"Scenario '{sc.name}': unknown shift '{s}'", code="unknown_reference")
    if model.runs * len(problem.employees) * problem.days > MAX_WORK:
        raise ValidationFailed(f"runs x employees x days must not exceed {MAX_WORK}", code="simulation_too_large")
    if model.runs * problem.days * len(model.scenarios) > MAX_RUN_DAYS:
        raise ValidationFailed(f"runs x days x scenarios must not exceed {MAX_RUN_DAYS}", code="simulation_too_large")


def _required(idx, sc: StaffingScenario) -> np.ndarray:
    req = np.zeros((idx.days, len(idx.shifts)), dtype=np.int64)
    chosen = set(sc.demand_shift_ids) or {s.id for s in idx.shifts}
    for (d, s), cell in idx.cells.items():
        r = cell.required
        if idx.shifts[s].id in chosen:
            r = max(0, math.ceil(r * (1 + sc.demand_change_percent / 100.0) - 1e-9) + sc.demand_change_staff)
        req[d, s] = r
    return req


class _Simulator:
    def __init__(self, idx, base: np.ndarray) -> None:
        self.idx = idx
        self.base = base  # (E, D) shift index or -1
        self.E, self.D = base.shape
        self.S = len(idx.shifts)
        self.elig = np.zeros((self.E, self.D, self.S), dtype=bool)
        for (e, d, s), ok in idx.eligible.items():
            self.elig[e, d, s] = ok
        self.locked: dict[tuple[int, int], int | None] = {}
        for lk in idx.problem.locks:
            self.locked[(idx.emp_pos[lk.employee_id], lk.day)] = (None if lk.shift_id is None
                                                                  else idx.shift_pos[lk.shift_id])
        self.limits = [idx.max_consecutive(e) for e in range(self.E)]
        self.max_shifts = [emp.max_shifts for emp in idx.employees]

    def counts(self, cur: np.ndarray) -> np.ndarray:
        c = np.zeros((self.D, self.S), dtype=np.int64)
        e_i, d_i = np.nonzero(cur >= 0)
        np.add.at(c, (d_i, cur[e_i, d_i]), 1)
        return c

    def _can(self, cur: np.ndarray, e: int, d: int, s: int, worked: np.ndarray) -> bool:
        if not self.elig[e, d, s]:
            return False
        lk = self.locked.get((e, d), -2)
        if lk != -2 and lk != s:
            return False
        rest = self.idx.rest_conflicts
        if d > 0 and cur[e, d - 1] >= 0 and (int(cur[e, d - 1]), s) in rest:
            return False
        if d + 1 < self.D and cur[e, d + 1] >= 0 and (s, int(cur[e, d + 1])) in rest:
            return False
        left = 0
        while d - left - 1 >= 0 and cur[e, d - left - 1] >= 0:
            left += 1
        right = 0
        while d + right + 1 < self.D and cur[e, d + right + 1] >= 0:
            right += 1
        if left + 1 + right > self.limits[e]:
            return False
        ms = self.max_shifts[e]
        return ms is None or worked[e] + 1 <= ms

    def run(self, blocked: np.ndarray, req: np.ndarray, replace: bool) -> tuple[np.ndarray, np.ndarray, int]:
        """Returns (shortfall per (day, shift), final schedule, replacements)."""
        cur = np.where(blocked, -1, self.base)
        counts = self.counts(cur)
        short = np.maximum(req - counts, 0)
        replacements = 0
        if replace and short.any():
            worked = (cur >= 0).sum(axis=1)
            for d, s in zip(*np.nonzero(short), strict=True):
                d, s = int(d), int(s)
                need = int(short[d, s])
                while need > 0:
                    cands = [e for e in np.nonzero((cur[:, d] < 0) & ~blocked[:, d])[0]
                             if self._can(cur, int(e), d, s, worked)]
                    if not cands:
                        break
                    e = min(cands, key=lambda x: (worked[x], x))
                    cur[e, d] = s
                    worked[e] += 1
                    need -= 1
                    replacements += 1
                short[d, s] = need
        return short, cur, replacements


def _assignments(idx, cur: np.ndarray) -> list[Assignment]:
    e_i, d_i = np.nonzero(cur >= 0)
    return [Assignment(employee_id=idx.employees[e].id, day=int(d), shift_id=idx.shifts[int(cur[e, d])].id)
            for e, d in zip(e_i, d_i, strict=True)]


def _violation_keys(idx, assignments: list[Assignment]) -> set[tuple]:
    violations, _ = validate(idx, assignments)
    return {(v.code, v.employee_id, v.day, v.shift_id) for v in violations if v.code in REPAIR_CODES}


def run_staffing(model: StaffingModel, problem: SchedulingProblem, assignments: list[Assignment], *,
                 run_id: str, problem_fingerprint: str, cancel_check: CancelCheck = None,
                 progress: Progress = None) -> StaffingResult:
    validate_staffing(model, problem)
    progress = progress or noop_progress
    check = cancel_check or (lambda: None)
    idx = build_index(problem)
    E, Dn = len(idx.employees), idx.days
    base = np.full((E, Dn), -1, dtype=np.int64)
    for a in assignments:
        e, s = idx.emp_pos.get(a.employee_id), idx.shift_pos.get(a.shift_id)
        if e is not None and s is not None and a.day < Dn:
            base[e, a.day] = s
    sim = _Simulator(idx, base)
    _viol, base_short = validate(idx, assignments)
    baseline_shortfall = sum(max(0, c.required - c.assigned) for c in base_short)
    base_keys = _violation_keys(idx, assignments)
    scheduled = base >= 0
    replace = model.replacement == "reassign_idle"

    prepared = []
    for sc in model.scenarios:
        unav = np.zeros((E, Dn), dtype=bool)
        for u in sc.unavailable:
            unav[idx.emp_pos[u.employee_id], u.from_day:min(u.to_day, Dn - 1) + 1] = True
        req = _required(idx, sc)
        det_short, _cur, _r = sim.run(unav, req, replace)
        prepared.append((sc, unav, req, chain_parameters(sc), int(det_short.sum())))

    R = model.runs
    acc = [{"unc": np.zeros(R), "cells": np.zeros(R), "abs": np.zeros(R), "rep": np.zeros(R),
            "by_day": np.zeros((R, Dn), dtype=np.int32), "cell_sum": np.zeros((Dn, sim.S)),
            "cell_short": np.zeros((Dn, sim.S)), "checked": 0, "new_viol": 0} for _ in prepared]
    for r in range(R):
        check()
        U = D.stream(model.seed, f"staffing:{r}").random((Dn, E))
        for k, (sc, unav, req, (p_s, p_c), _det) in enumerate(prepared):
            if p_s == p_c:
                absent = (U < p_s).T
            else:
                absent = np.zeros((E, Dn), dtype=bool)
                prev = U[0] < sc.absence_rate
                absent[:, 0] = prev
                for d in range(1, Dn):
                    prev = U[d] < np.where(prev, p_c, p_s)
                    absent[:, d] = prev
            blocked = absent | unav
            short, cur, reps = sim.run(blocked, req, replace)
            a = acc[k]
            a["unc"][r] = short.sum()
            a["cells"][r] = (short > 0).sum()
            a["abs"][r] = (absent & scheduled & ~unav).sum()
            a["rep"][r] = reps
            a["by_day"][r] = short.sum(axis=1)
            a["cell_sum"] += short
            a["cell_short"] += short > 0
            if replace and a["checked"] < VALIDATION_SAMPLES:
                a["checked"] += 1
                a["new_viol"] += len(_violation_keys(idx, _assignments(idx, cur)) - base_keys)
        if (r + 1) % 10 == 0 or r + 1 == R:
            progress((r + 1) / R, f"Run {r + 1} of {R}")

    outcomes = []
    for (sc, _unav, req, _p, det), a in zip(prepared, acc, strict=True):
        by_day = []
        for d in range(Dn):
            col = a["by_day"][:, d]
            p5, p50, p95 = np.quantile(col, [0.05, 0.5, 0.95])
            by_day.append(StaffingDay(day=d, required=int(req[d].sum()), mean_uncovered=float(col.mean()),
                                      p5=float(p5), p50=float(p50), p95=float(p95)))
        cells = []
        for (d, s) in idx.cells:
            mean = float(a["cell_sum"][d, s] / R)
            if mean > 0:
                cells.append(StaffingCell(day=d, shift_id=idx.shifts[s].id, required=int(req[d, s]),
                                          scheduled=int((base[:, d] == s).sum()), mean_shortfall=mean,
                                          share_runs_short=float(a["cell_short"][d, s] / R)))
        cells.sort(key=lambda c: (-c.mean_shortfall, -c.share_runs_short, c.day, c.shift_id))
        outcomes.append(StaffingOutcome(
            scenario_id=sc.id, name=sc.name, parameters=sc, deterministic_uncovered=det,
            uncovered_slots=short_stats(a["unc"]), short_cells=short_stats(a["cells"]),
            absences=short_stats(a["abs"]), replacements=short_stats(a["rep"]),
            share_runs_with_shortfall=float((a["unc"] > 0).mean()), histogram=histogram(a["unc"], integer=True),
            by_day=by_day, worst_cells=cells[:20], validated_samples=int(a["checked"]),
            validator_rule_violations=int(a["new_viol"])))
    req0 = sum(c.required for c in idx.cells.values())
    return StaffingResult(run_id=run_id, problem_name=problem.name, problem_fingerprint=problem_fingerprint,
                          schedule_scenario_id=model.schedule_scenario_id, days=Dn,
                          start_date=problem.start_date.isoformat(), shifts=[s.id for s in idx.shifts], employees=E,
                          scheduled_assignments=int(scheduled.sum()), required_slots=int(req0),
                          baseline_shortfall_slots=int(baseline_shortfall), runs=R, seed=model.seed,
                          replacement=model.replacement, outcomes=outcomes)
