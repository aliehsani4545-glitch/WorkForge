"""Scenario application: a scenario is a list of changes applied to a copy of the
baseline problem. The original problem is never modified. Changes that refer to
unknown employees or shifts are skipped with a warning instead of failing the
whole comparison, so the user sees exactly what was and was not applied."""

from __future__ import annotations

from app.models.scheduling import (AbsenceChange, AddEmployeeChange, DayRange, DemandDeltaChange,
                                   RemoveEmployeeChange, Scenario, SchedulingProblem, SetFteChange)


def apply_scenario(problem: SchedulingProblem, scenario: Scenario) -> tuple[SchedulingProblem, list[str]]:
    data = problem.model_copy(deep=True)
    employees = list(data.employees)
    demand = list(data.demand)
    locks = list(data.locks)
    baseline = list(data.baseline) if data.baseline is not None else None
    warnings: list[str] = []
    shift_ids = {s.id for s in data.shifts}

    def find(emp_id: str) -> int | None:
        return next((i for i, e in enumerate(employees) if e.id == emp_id), None)

    for n, ch in enumerate(scenario.changes):
        if isinstance(ch, AbsenceChange):
            i = find(ch.employee_id)
            if i is None:
                warnings.append(f"change {n}: unknown employee '{ch.employee_id}', skipped")
                continue
            lo, hi = sorted((ch.from_day, ch.to_day))
            hi = min(hi, data.days - 1)
            if lo > hi:
                warnings.append(f"change {n}: absence outside the horizon, skipped")
                continue
            emp = employees[i]
            employees[i] = emp.model_copy(update={"absences": [*emp.absences, DayRange(from_day=lo, to_day=hi)]})
            dropped = [lk for lk in locks if lk.employee_id == emp.id and lo <= lk.day <= hi and lk.shift_id]
            if dropped:
                warnings.append(f"change {n}: {len(dropped)} protected assignment(s) of {emp.name} fall inside the "
                                "absence and were released")
                locks = [lk for lk in locks if lk not in dropped]
        elif isinstance(ch, RemoveEmployeeChange):
            i = find(ch.employee_id)
            if i is None:
                warnings.append(f"change {n}: unknown employee '{ch.employee_id}', skipped")
                continue
            employees.pop(i)
            locks = [lk for lk in locks if lk.employee_id != ch.employee_id]
            if baseline is not None:
                baseline = [b for b in baseline if b.employee_id != ch.employee_id]
            if not employees:
                warnings.append(f"change {n}: removing the last employee is not possible, skipped")
                employees = list(data.employees)
        elif isinstance(ch, AddEmployeeChange):
            if find(ch.employee.id) is not None:
                warnings.append(f"change {n}: employee id '{ch.employee.id}' already exists, skipped")
                continue
            bad = [s for s in ch.employee.avoid_shift_ids if s not in shift_ids]
            if bad:
                warnings.append(f"change {n}: unknown avoided shift(s) {bad}, skipped")
                continue
            employees.append(ch.employee)
        elif isinstance(ch, DemandDeltaChange):
            if ch.shift_id is not None and ch.shift_id not in shift_ids:
                warnings.append(f"change {n}: unknown shift '{ch.shift_id}', skipped")
                continue
            new = []
            for row in demand:
                if ch.shift_id is None or row.shift_id == ch.shift_id:
                    mn = max(0, row.min_staff + ch.delta)
                    mx = row.max_staff if row.max_staff is None else max(row.max_staff, mn)
                    row = row.model_copy(update={"min_staff": mn, "max_staff": mx})
                new.append(row)
            demand = new
        elif isinstance(ch, SetFteChange):
            i = find(ch.employee_id)
            if i is None:
                warnings.append(f"change {n}: unknown employee '{ch.employee_id}', skipped")
                continue
            employees[i] = employees[i].model_copy(update={"fte": ch.fte})

    out = SchedulingProblem.model_validate({**data.model_dump(), "employees": [e.model_dump() for e in employees],
                                            "demand": [d.model_dump() for d in demand],
                                            "locks": [lk.model_dump() for lk in locks],
                                            "baseline": None if baseline is None else [b.model_dump() for b in baseline],
                                            "name": f"{problem.name} / {scenario.name}"})
    return out, warnings
