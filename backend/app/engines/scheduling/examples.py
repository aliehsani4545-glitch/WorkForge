"""A deterministic example problem (20 employees, 4 teams, 4 weeks, 3 shift types).
Used by the UI's "Load example" action and by tests; it contains no real data."""

from __future__ import annotations

from datetime import date

from app.models.scheduling import SchedulingProblem

_TEAMS = ["A", "B", "C", "D"]


def example_problem(start: date | None = None) -> SchedulingProblem:
    employees = []
    for i in range(20):
        quals = ["lead"] if i % 5 == 0 else []
        if i % 2 == 0:
            quals.append("night")
        employees.append({
            "id": f"E{i + 1:02d}", "name": f"Employee {i + 1:02d}", "team": _TEAMS[i % 4],
            "fte": 0.75 if i in (3, 11, 17) else 1.0, "qualifications": quals,
            "absences": [{"from_day": 7, "to_day": 13}] if i == 6 else [],
            "avoid_shift_ids": ["N"] if i in (1, 9) else [],
        })
    return SchedulingProblem.model_validate({
        "name": "Example rotation (4 weeks)",
        "start_date": (start or date(2027, 1, 4)).isoformat(),
        "days": 28,
        "shifts": [
            {"id": "D", "name": "Day", "start": "07:00", "end": "15:30", "workload_weight": 1.0},
            {"id": "E", "name": "Evening", "start": "14:30", "end": "23:00", "workload_weight": 1.1,
             "tags": ["evening"]},
            {"id": "N", "name": "Night", "start": "22:30", "end": "07:30", "workload_weight": 1.4,
             "required_qualifications": ["night"], "tags": ["night", "demanding"]},
        ],
        "employees": employees,
        "demand": [
            {"shift_id": "D", "min_staff": 5, "max_staff": 7, "weekdays": [0, 1, 2, 3, 4]},
            {"shift_id": "D", "min_staff": 3, "max_staff": 4, "weekdays": [5, 6]},
            {"shift_id": "E", "min_staff": 3, "max_staff": 4},
            {"shift_id": "N", "min_staff": 2, "max_staff": 2},
        ],
        "rules": {"min_rest_hours": 11, "max_consecutive_days": 5},
        "fairness": {"tag_balance": {"night": 4, "evening": 2}},
    })


def benchmark_problem(employees: int, days: int) -> SchedulingProblem:
    """Synthetic roster used by the scale benchmarks (docs/SCHEDULING_BENCHMARKS.md).

    8 teams; every 7th person at 75 % FTE; every 2nd night-qualified; every 9th has a 5-day
    absence; demand scales with headcount (weekday days 5/7, weekend days 3/4, evenings 3/4,
    nights 2/2 per 20 people); 11 h rest, at most 5 consecutive days, night balance weight 4.
    Kept unchanged so measurements stay comparable across versions."""
    emps = [{"id": f"E{i}", "name": f"P{i}", "team": "ABCDEFGH"[i % 8], "fte": 0.75 if i % 7 == 0 else 1.0,
             "qualifications": (["night"] if i % 2 == 0 else []) + (["lead"] if i % 10 == 0 else []),
             "absences": [{"from_day": (i * 3) % days, "to_day": min(days - 1, (i * 3) % days + 4)}]
             if i % 9 == 0 else []} for i in range(employees)]
    k = employees / 20
    return SchedulingProblem.model_validate({
        "name": f"Benchmark {employees}x{days}", "start_date": "2027-01-04", "days": days,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:30"},
                   {"id": "E", "name": "Evening", "start": "14:30", "end": "23:00", "workload_weight": 1.1,
                    "tags": ["evening"]},
                   {"id": "N", "name": "Night", "start": "22:30", "end": "07:30", "workload_weight": 1.4,
                    "required_qualifications": ["night"], "tags": ["night"]}],
        "employees": emps,
        "demand": [{"shift_id": "D", "min_staff": round(5 * k), "max_staff": round(7 * k), "weekdays": [0, 1, 2, 3, 4]},
                   {"shift_id": "D", "min_staff": round(3 * k), "max_staff": round(4 * k), "weekdays": [5, 6]},
                   {"shift_id": "E", "min_staff": round(3 * k), "max_staff": round(4 * k)},
                   {"shift_id": "N", "min_staff": round(2 * k), "max_staff": round(2 * k)}],
        "rules": {"min_rest_hours": 11, "max_consecutive_days": 5},
        "fairness": {"tag_balance": {"night": 4}},
    })
