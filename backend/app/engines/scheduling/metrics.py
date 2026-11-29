"""Fairness targets and metrics, and an independent hard-rule validator.

Everything here works on a plain list of assignments, so the same code checks
solver output, a manually edited schedule, a baseline from a spreadsheet or a
schedule proposed by an external reviewer. It never trusts the solver: solver
results are re-validated here and any violation is reported.

Fairness definition (configurable through the policy, documented in the UI):
each employee's *capacity* is ``FTE x available days``. The weighted workload
actually assigned in the horizon (hours x intensity), plus counted history, is
shared in proportion to capacity; tag counts (e.g. nights) are shared only among
the employees qualified for a shift carrying the tag. An
employee's *deviation* is their actual load (plus counted history) minus that
share. Equal counts of shifts are therefore not treated as fair when hours,
intensity, part-time or absences differ.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from app.engines.scheduling.index import ProblemIndex
from app.models.scheduling import (Assignment, CoverageCell, EmployeeMetrics, FairnessSummary,
                                   HardViolation)


@dataclass
class Targets:
    load_total: list[float]  # target of load incl. counted history
    history: list[float]  # counted history per employee
    weekend: list[float]
    tags: dict[str, list[float]]


def tags_in_use(idx: ProblemIndex) -> list[str]:
    tags = set(idx.problem.fairness.tag_balance)
    for s in idx.shifts:
        tags.update(s.tags)
    return sorted(tags)


def tag_shares(idx: ProblemIndex, tag: str) -> list[float]:
    """Capacity shares among the employees qualified for at least one shift carrying ``tag``
    (people who can never work a night shift get no night target)."""
    tagged = [s for s in idx.shifts if tag in s.tags]
    caps = []
    for e, emp in enumerate(idx.employees):
        quals = set(emp.qualifications)
        ok = any(set(s.required_qualifications) <= quals for s in tagged)
        caps.append(idx.capacity_share[e] if ok else 0.0)
    total = sum(caps)
    return [c / total if total > 0 else 0.0 for c in caps]


def history(idx: ProblemIndex) -> list[float]:
    pol = idx.problem.fairness
    return [e.historical_load if pol.include_history else 0.0 for e in idx.employees]


def compute_targets(idx: ProblemIndex, assignments: list[Assignment]) -> Targets:
    """Targets share the workload actually assigned (plus counted history) in proportion to capacity."""
    hist = history(idx)
    load = 0.0
    weekend = 0
    tag_count: Counter[str] = Counter()
    for a in assignments:
        s = idx.shift_pos.get(a.shift_id)
        if s is None or a.employee_id not in idx.emp_pos or a.day >= idx.days:
            continue
        load += idx.weighted_load(s)
        weekend += int(idx.weekend[a.day])
        tag_count.update(idx.shifts[s].tags)
    total = load + sum(hist)
    share = idx.capacity_share
    n = len(idx.employees)
    return Targets(
        load_total=[total * share[e] for e in range(n)],
        history=hist,
        weekend=[weekend * share[e] for e in range(n)],
        tags={t: [tag_count[t] * sh for sh in tag_shares(idx, t)] for t in tags_in_use(idx)},
    )


def _gini(values: list[float]) -> float:
    vals = sorted(v for v in values if v >= 0)
    n = len(vals)
    total = sum(vals)
    if n == 0 or total == 0:
        return 0.0
    cum = sum((i + 1) * v for i, v in enumerate(vals))
    return round((2 * cum) / (n * total) - (n + 1) / n, 4)


def _runs(worked: list[bool]) -> int:
    best = cur = 0
    for w in worked:
        cur = cur + 1 if w else 0
        best = max(best, cur)
    return best


def validate(idx: ProblemIndex, assignments: list[Assignment]) -> tuple[list[HardViolation], list[CoverageCell]]:
    """Check every hard rule; return violations and coverage shortfalls (also violations)."""
    v: list[HardViolation] = []
    by_emp_day: dict[tuple[int, int], list[int]] = defaultdict(list)
    for a in assignments:
        e = idx.emp_pos.get(a.employee_id)
        s = idx.shift_pos.get(a.shift_id)
        if e is None or s is None or a.day >= idx.days:
            v.append(HardViolation(code="unknown_reference", message="Assignment refers to an unknown employee, "
                                   "shift or day", employee_id=a.employee_id, day=a.day, shift_id=a.shift_id))
            continue
        by_emp_day[(e, a.day)].append(s)

    for (e, d), shifts in sorted(by_emp_day.items()):
        emp = idx.employees[e]
        if len(shifts) > 1:
            v.append(HardViolation(code="multiple_shifts_same_day", employee_id=emp.id, day=d,
                                   message=f"{emp.name} has {len(shifts)} shifts on day {d}"))
        for s in shifts:
            sh = idx.shifts[s]
            if d in idx.absent[e]:
                v.append(HardViolation(code="absent", employee_id=emp.id, day=d, shift_id=sh.id,
                                       message=f"{emp.name} is absent on day {d} but assigned {sh.name}"))
            missing = set(sh.required_qualifications) - set(emp.qualifications)
            if missing:
                v.append(HardViolation(code="unqualified", employee_id=emp.id, day=d, shift_id=sh.id,
                                       message=f"{emp.name} lacks {', '.join(sorted(missing))} for {sh.name}"))
            if (d, s) not in idx.cells:
                v.append(HardViolation(code="shift_not_operated", employee_id=emp.id, day=d, shift_id=sh.id,
                                       message=f"{sh.name} is not operated on day {d}"))
            for s2 in by_emp_day.get((e, d + 1), []):
                if (s, s2) in idx.rest_conflicts:
                    v.append(HardViolation(code="insufficient_rest", employee_id=emp.id, day=d, shift_id=sh.id,
                                           message=f"{emp.name}: {sh.name} on day {d} then {idx.shifts[s2].name} "
                                                   f"on day {d + 1} leaves under "
                                                   f"{idx.problem.rules.min_rest_hours:g} h rest"))

    for e, emp in enumerate(idx.employees):
        worked = [bool(by_emp_day.get((e, d))) for d in range(idx.days)]
        limit = idx.max_consecutive(e)
        if _runs(worked) > limit:
            v.append(HardViolation(code="max_consecutive_days", employee_id=emp.id,
                                   message=f"{emp.name} works {_runs(worked)} days in a row (limit {limit})"))
        n = sum(worked)
        if emp.max_shifts is not None and n > emp.max_shifts:
            v.append(HardViolation(code="max_shifts", employee_id=emp.id,
                                   message=f"{emp.name} has {n} shifts (maximum {emp.max_shifts})"))
        if emp.min_shifts is not None and n < emp.min_shifts:
            v.append(HardViolation(code="min_shifts", employee_id=emp.id,
                                   message=f"{emp.name} has {n} shifts (minimum {emp.min_shifts})"))

    for lk in idx.problem.locks:
        e = idx.emp_pos[lk.employee_id]
        actual = by_emp_day.get((e, lk.day), [])
        expected = [] if lk.shift_id is None else [idx.shift_pos[lk.shift_id]]
        if sorted(actual) != expected:
            v.append(HardViolation(code="lock_broken", employee_id=lk.employee_id, day=lk.day, shift_id=lk.shift_id,
                                   message=f"Protected assignment for {idx.employees[e].name} on day {lk.day} "
                                           "was changed"))

    count: Counter[tuple[int, int]] = Counter()
    for (e, d), shifts in by_emp_day.items():
        for s in shifts:
            count[(d, s)] += 1
    shortfalls: list[CoverageCell] = []
    for (d, s), cell in sorted(idx.cells.items()):
        got = count[(d, s)]
        if got < cell.required or got > cell.maximum:
            elig = sum(1 for e in range(len(idx.employees)) if idx.eligible[(e, d, s)])
            shortfalls.append(CoverageCell(day=d, shift_id=idx.shifts[s].id, required=cell.required,
                                           maximum=cell.maximum, assigned=got, eligible=elig))
            code = "understaffed" if got < cell.required else "overstaffed"
            v.append(HardViolation(code=code, day=d, shift_id=idx.shifts[s].id,
                                   message=f"Day {d} {idx.shifts[s].name}: {got} assigned, "
                                           f"required {cell.required}-{cell.maximum}"))
    return v, shortfalls


def compute_metrics(idx: ProblemIndex, assignments: list[Assignment]
                    ) -> tuple[list[EmployeeMetrics], FairnessSummary]:
    tg = compute_targets(idx, assignments)
    n = len(idx.employees)
    load = [0.0] * n
    hours = [0.0] * n
    shifts_n = [0] * n
    weekend = [0] * n
    tags: list[Counter[str]] = [Counter() for _ in range(n)]
    avoided = [0] * n
    worked = [[False] * idx.days for _ in range(n)]
    avoid_sets = [{idx.shift_pos[s] for s in emp.avoid_shift_ids} for emp in idx.employees]
    for a in assignments:
        e = idx.emp_pos.get(a.employee_id)
        s = idx.shift_pos.get(a.shift_id)
        if e is None or s is None or a.day >= idx.days:
            continue
        load[e] += idx.weighted_load(s)
        hours[e] += idx.hours[s]
        shifts_n[e] += 1
        weekend[e] += int(idx.weekend[a.day])
        tags[e].update(idx.shifts[s].tags)
        avoided[e] += int(s in avoid_sets[e])
        worked[e][a.day] = True

    baseline = idx.problem.baseline
    changed: list[int | None] = [None] * n
    total_changes: int | None = None
    if baseline is not None:
        current = {(a.employee_id, a.day, a.shift_id) for a in assignments}
        changed = [0] * n
        for b in baseline:
            if (b.employee_id, b.day, b.shift_id) not in current and b.employee_id in idx.emp_pos:
                changed[idx.emp_pos[b.employee_id]] += 1  # type: ignore[operator]
        total_changes = sum(c or 0 for c in changed)

    metrics: list[EmployeeMetrics] = []
    devs: list[float] = []
    per_cap: list[float] = []
    wk_dev: list[float] = []
    for e, emp in enumerate(idx.employees):
        dev = load[e] + tg.history[e] - tg.load_total[e]
        devs.append(dev)
        share = idx.capacity_share[e]
        if share > 0:
            per_cap.append((load[e] + tg.history[e]) / share)
            wk_dev.append(weekend[e] - tg.weekend[e])
        metrics.append(EmployeeMetrics(
            employee_id=emp.id, name=emp.name, team=emp.team, fte=emp.fte,
            available_days=idx.days - len(idx.absent[e]), shifts=shifts_n[e], hours=round(hours[e], 2),
            weighted_load=round(load[e], 2), historical_load=round(tg.history[e], 2),
            target_load=round(tg.load_total[e] - tg.history[e], 2), deviation=round(dev, 2),
            weekend_shifts=weekend[e], weekend_target=round(tg.weekend[e], 2),
            tag_counts={t: tags[e][t] for t in tg.tags}, avoided_assignments=avoided[e],
            longest_run=_runs(worked[e]), changed_from_baseline=changed[e]))

    tag_gaps: dict[str, float] = {}
    for t, targets in tg.tags.items():
        shares = tag_shares(idx, t)
        rel = [tags[e][t] - targets[e] for e in range(n) if shares[e] > 0]
        tag_gaps[t] = round(max(rel) - min(rel), 2) if rel else 0.0
    summary = FairnessSummary(
        total_weighted_load=round(sum(load), 2),
        mean_abs_deviation=round(sum(abs(d) for d in devs) / n, 2),
        max_abs_deviation=round(max(abs(d) for d in devs), 2),
        load_per_fte_gap=round((max(per_cap) - min(per_cap)) / max(n, 1), 2) if per_cap else 0.0,
        gini=_gini(per_cap),
        weekend_gap=round(max(wk_dev) - min(wk_dev), 2) if wk_dev else 0.0,
        tag_gaps=tag_gaps,
        preference_violations=sum(avoided),
        changes_from_baseline=total_changes,
    )
    return metrics, summary
