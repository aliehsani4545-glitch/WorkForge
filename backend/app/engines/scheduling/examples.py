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
