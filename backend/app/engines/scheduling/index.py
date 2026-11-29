"""Derived, read-only view of a :class:`SchedulingProblem` shared by the pre-checks,
the CP-SAT model, the independent validator and the metrics.

Demand resolution: a cell (day, shift) is *operated* when at least one demand row
applies to it. With several applicable rows, the required minimum is the largest
``min_staff`` and the maximum the smallest given ``max_staff``. A cell no row
applies to is not operated (maximum 0): nobody can be assigned to it.

Load unit: one assignment of shift ``s`` contributes ``hours(s) x weight(s)``
weighted hours. The solver works in integer tenths of a weighted hour.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from app.models.scheduling import Employee, SchedulingProblem, ShiftType

LOAD_SCALE = 10


@dataclass(frozen=True)
class Cell:
    required: int
    maximum: int  # already capped at the number of employees


@dataclass
class ProblemIndex:
    problem: SchedulingProblem
    days: int
    shifts: list[ShiftType]
    employees: list[Employee]
    shift_pos: dict[str, int]
    emp_pos: dict[str, int]
    weekday: list[int]
    weekend: list[bool]
    cells: dict[tuple[int, int], Cell]
    absent: list[set[int]]
    eligible: dict[tuple[int, int, int], bool]  # (e, d, s) -> available and qualified (locks ignored)
    rest_conflicts: set[tuple[int, int]]  # (s on day d, s2 on day d+1) closer than the minimum rest
    load_units: list[int]
    hours: list[float]
    capacity_share: list[float] = field(default_factory=list)

    def weighted_load(self, s: int) -> float:
        return self.hours[s] * self.shifts[s].workload_weight

    def max_consecutive(self, e: int) -> int:
        own = self.employees[e].max_consecutive_days
        return own if own is not None else self.problem.rules.max_consecutive_days


def _rest_conflicts(shifts: list[ShiftType], min_rest_minutes: float) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for i, a in enumerate(shifts):
        end_abs = a.start_minute + a.duration_minutes  # minutes from the start of day d
        for j, b in enumerate(shifts):
            start_next = 1440 + b.start_minute
            if start_next - end_abs < min_rest_minutes:
                out.add((i, j))
    return out


def build_index(problem: SchedulingProblem) -> ProblemIndex:
    days = problem.days
    shifts = list(problem.shifts)
    employees = list(problem.employees)
    shift_pos = {s.id: i for i, s in enumerate(shifts)}
    emp_pos = {e.id: i for i, e in enumerate(employees)}
    weekday = [(problem.start_date + timedelta(days=d)).weekday() for d in range(days)]
    weekend_set = set(problem.rules.weekend_days)
    weekend = [wd in weekend_set for wd in weekday]
    n_emp = len(employees)

    mins: dict[tuple[int, int], int] = {}
    maxs: dict[tuple[int, int], int] = {}
    for row in problem.demand:
        s = shift_pos[row.shift_id]
        if row.days is not None:
            applies = [d for d in row.days if d < days]
        elif row.weekdays is not None:
            wds = set(row.weekdays)
            applies = [d for d in range(days) if weekday[d] in wds]
        else:
            applies = list(range(days))
        for d in applies:
            key = (d, s)
            mins[key] = max(mins.get(key, 0), row.min_staff)
            if row.max_staff is not None:
                maxs[key] = min(maxs.get(key, n_emp), row.max_staff)
            else:
                maxs.setdefault(key, n_emp)
    cells = {k: Cell(required=mins[k], maximum=min(maxs[k], n_emp)) for k in mins}

    absent = [e.absent_days(days) for e in employees]
    eligible: dict[tuple[int, int, int], bool] = {}
    for ei, emp in enumerate(employees):
        quals = set(emp.qualifications)
        for si, sh in enumerate(shifts):
            qualified = set(sh.required_qualifications) <= quals
            for d in range(days):
                eligible[(ei, d, si)] = qualified and d not in absent[ei] and (d, si) in cells

    hours = [s.duration_minutes / 60 for s in shifts]
    load_units = [round(h * s.workload_weight * LOAD_SCALE) for h, s in zip(hours, shifts, strict=True)]
    idx = ProblemIndex(problem=problem, days=days, shifts=shifts, employees=employees, shift_pos=shift_pos,
                       emp_pos=emp_pos, weekday=weekday, weekend=weekend, cells=cells, absent=absent,
                       eligible=eligible, rest_conflicts=_rest_conflicts(shifts, problem.rules.min_rest_hours * 60),
                       load_units=load_units, hours=hours)
    caps = [emp.fte * (days - len(absent[ei])) for ei, emp in enumerate(employees)]
    total = sum(caps)
    idx.capacity_share = [c / total if total > 0 else 0.0 for c in caps]
    return idx


def cell_eligible_count(idx: ProblemIndex, d: int, s: int) -> int:
    return sum(1 for e in range(len(idx.employees)) if idx.eligible[(e, d, s)])
