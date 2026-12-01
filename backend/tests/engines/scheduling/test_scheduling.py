"""Scheduling engine: hard rules, fairness, infeasibility explanation, validation, scenarios."""

from __future__ import annotations

import time
from typing import Any

import pytest
from pydantic import ValidationError

from app.engines.scheduling import apply_scenario, evaluate, example_problem, feasible_without, precheck, solve
from app.models.scheduling import (EvaluateRequest, OptimisationQuality, Scenario, SchedulingProblem, SolverOptions,
                                   SolveStatus)

FAST = SolverOptions(time_limit_seconds=5)


def problem(**over: Any) -> SchedulingProblem:
    base: dict[str, Any] = {
        "name": "t", "start_date": "2027-01-04", "days": 7,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"},
                   {"id": "N", "name": "Night", "start": "23:00", "end": "07:00", "workload_weight": 1.5,
                    "tags": ["night"]}],
        "employees": [{"id": f"E{i}", "name": f"P{i}"} for i in range(4)],
        "demand": [{"shift_id": "D", "min_staff": 1, "max_staff": 1},
                   {"shift_id": "N", "min_staff": 1, "max_staff": 1}],
        "fairness": {"tag_balance": {"night": 3}},
    }
    base.update(over)
    return SchedulingProblem.model_validate(base)


def by_cell(result) -> dict[tuple[int, str], list[str]]:
    out: dict[tuple[int, str], list[str]] = {}
    for a in result.assignments:
        out.setdefault((a.day, a.shift_id), []).append(a.employee_id)
    return out


# ---------------------------------------------------------------- feasible solves
def test_small_problem_is_solved_and_independently_valid():
    r = solve(problem(), FAST)
    assert r.status in (SolveStatus.optimal, SolveStatus.feasible)
    assert r.hard_violations == [] and r.coverage_shortfalls == []
    assert len(r.assignments) == 14
    check = evaluate(EvaluateRequest(problem=problem(), assignments=r.assignments))
    assert check.valid


def test_example_problem_solves_with_balanced_nights():
    r = solve(example_problem(), SolverOptions(time_limit_seconds=8))
    assert r.status in (SolveStatus.optimal, SolveStatus.feasible)
    assert r.hard_violations == []
    assert r.fairness is not None and r.fairness.tag_gaps["night"] <= 2
    # nights only go to night-qualified staff
    quals = {e.id: e.qualifications for e in example_problem().employees}
    assert all("night" in quals[a.employee_id] for a in r.assignments if a.shift_id == "N")


def test_status_is_never_optimal_without_proof():
    r = solve(example_problem(), SolverOptions(time_limit_seconds=0.2))
    if r.status == SolveStatus.optimal:
        assert r.objective == pytest.approx(r.best_bound)
    assert r.status_explanation.startswith("Optimal:") == (r.status == SolveStatus.optimal)


def test_short_time_limit_still_gives_valid_reported_schedule_deterministically():
    """Even a very short limit returns a hard-rule-valid schedule with an honest optimisation report."""
    a = solve(example_problem(), SolverOptions(time_limit_seconds=0.2))
    b = solve(example_problem(), SolverOptions(time_limit_seconds=0.2))
    assert a.status == SolveStatus.feasible and a.hard_violations == [] and a.coverage_shortfalls == []
    assert a.assignments == b.assignments
    rep = a.optimisation
    assert rep is not None and rep.quality != OptimisationQuality.proven_optimal
    assert [p.name for p in rep.phases][:2] == ["construction", "local_search"]
    assert rep.objective is not None and rep.construction_objective is not None
    assert rep.objective <= rep.construction_objective
    if rep.lower_bound is not None:
        assert rep.lower_bound <= rep.objective + 1e-6 and rep.gap_percent is not None


def test_optimisation_report_never_claims_more_than_measured():
    r = solve(problem(), FAST)
    rep = r.optimisation
    assert rep is not None
    if rep.quality == OptimisationQuality.proven_optimal:
        assert r.status == SolveStatus.optimal
        assert rep.lower_bound is not None and rep.objective == pytest.approx(rep.lower_bound)
        assert "Proven optimal" in rep.explanation
    else:
        assert r.status != SolveStatus.optimal
        assert "not proven" in rep.explanation.lower() or "not optimised" in rep.explanation.lower()
    # the reported objective is recomputed from the schedule, not copied from the solver
    from app.engines.scheduling.heuristic import objective_value
    from app.engines.scheduling.index import build_index
    idx = build_index(problem())
    grid = [[None] * idx.days for _ in idx.employees]
    for a in r.assignments:
        grid[idx.emp_pos[a.employee_id]][a.day] = idx.shift_pos[a.shift_id]
    assert rep.objective == objective_value(idx, grid) == r.objective


def test_small_problem_is_proven_optimal_with_matching_objective():
    """CP-SAT, the local search and objective_value score schedules identically: when CP-SAT proves
    optimality, the recomputed objective equals its bound."""
    r = solve(problem(days=3), SolverOptions(time_limit_seconds=10))
    assert r.status == SolveStatus.optimal
    assert r.optimisation.quality == OptimisationQuality.proven_optimal
    assert r.optimisation.objective == pytest.approx(r.optimisation.lower_bound)


def test_heuristic_never_breaks_hard_rules_with_locks_limits_and_absences():
    from app.engines.scheduling.heuristic import construct, improve
    from app.engines.scheduling.index import build_index
    from app.engines.scheduling.metrics import validate
    from app.models.scheduling import Assignment
    p = example_problem()
    emps = [e.model_copy(update={"max_shifts": 18, "max_consecutive_days": 4}) if i % 3 == 0 else e
            for i, e in enumerate(p.employees)]
    locks = [{"employee_id": "E03", "day": 3, "shift_id": "N"}, {"employee_id": "E05", "day": 4},
             {"employee_id": "E08", "day": 10, "shift_id": "D"}]
    p = SchedulingProblem.model_validate({**p.model_dump(), "employees": [e.model_dump() for e in emps],
                                          "locks": locks})
    idx = build_index(p)
    grid = construct(idx)

    def to_assign(g):
        return [Assignment(employee_id=idx.employees[e].id, day=d, shift_id=idx.shifts[s].id)
                for e, row in enumerate(g) for d, s in enumerate(row) if s is not None]

    assert validate(idx, to_assign(grid))[0] == []
    for seed in range(3):
        better, stats = improve(idx, grid, seed=seed, iterations=20_000)
        assert validate(idx, to_assign(better))[0] == []
        assert stats.final_objective <= stats.initial_objective


def test_large_roster_is_balanced_within_limit():
    """Regression for the scale problem: 100 employees over 12 weeks used to come back unbalanced
    (worst deviation 185 weighted hours). Now the worst deviation stays within a few hours."""
    from app.engines.scheduling.examples import benchmark_problem
    r = solve(benchmark_problem(100, 84), SolverOptions(time_limit_seconds=10))
    assert r.status == SolveStatus.feasible and r.hard_violations == []
    assert r.fairness is not None and r.fairness.max_abs_deviation <= 10
    assert r.optimisation.quality in (OptimisationQuality.optimised, OptimisationQuality.partially_optimised)


def test_large_roster_respects_time_limit_and_says_when_bound_is_missing():
    """200 employees x 84 days: building the CP-SAT model alone takes seconds, so with a short limit
    the polish is skipped and the report must say there is no lower bound (no invented gap)."""
    import time
    from app.engines.scheduling.examples import benchmark_problem
    t = time.perf_counter()
    r = solve(benchmark_problem(200, 84), SolverOptions(time_limit_seconds=10))
    assert time.perf_counter() - t < 10 * 1.5
    assert r.status == SolveStatus.feasible and r.hard_violations == []
    if r.optimisation.lower_bound is None:
        assert r.optimisation.gap_percent is None
        assert any("no lower bound" in n for n in r.notes)


def test_large_roster_report_is_reproducible_including_bound():
    """Same input and seed: identical schedule and identical optimisation report (quality, objectives,
    phases run), apart from measured seconds and the wall-clock-limited CP-SAT bound."""
    from app.engines.scheduling.examples import benchmark_problem

    def report(r):
        # the CP-SAT lower bound is wall-clock limited (documented), everything else must match
        d = r.optimisation.model_dump(exclude={"lower_bound", "gap_percent", "explanation"})
        for ph in d["phases"]:
            ph.pop("seconds")
            if ph["name"] == "cp_sat_polish":
                ph.pop("outcome")
        return d
    a = solve(benchmark_problem(60, 56), SolverOptions(time_limit_seconds=10))
    b = solve(benchmark_problem(60, 56), SolverOptions(time_limit_seconds=10))
    assert a.assignments == b.assignments
    if a.optimisation.deterministic and b.optimisation.deterministic:
        assert report(a) == report(b)


def test_single_worker_runs_are_reproducible():
    a = solve(example_problem(), SolverOptions(time_limit_seconds=1, random_seed=7))
    b = solve(example_problem(), SolverOptions(time_limit_seconds=1, random_seed=7))
    assert a.assignments == b.assignments


def test_absences_are_never_scheduled():
    p = problem(employees=[{"id": "E0", "name": "A", "absences": [{"from_day": 0, "to_day": 6}]},
                           {"id": "E1", "name": "B"}, {"id": "E2", "name": "C"}, {"id": "E3", "name": "D"}])
    r = solve(p, FAST)
    assert r.status in (SolveStatus.optimal, SolveStatus.feasible)
    assert not [a for a in r.assignments if a.employee_id == "E0"]


def test_rest_rule_prevents_night_then_day():
    r = solve(problem(), FAST)
    worked = {(a.employee_id, a.day): a.shift_id for a in r.assignments}
    for (emp, day), shift in worked.items():
        if shift == "N":
            assert worked.get((emp, day + 1)) != "D"


def test_locks_are_respected():
    p = problem(locks=[{"employee_id": "E3", "day": 2, "shift_id": "N"}, {"employee_id": "E0", "day": 0}])
    r = solve(p, FAST)
    cells = by_cell(r)
    assert cells[(2, "N")] == ["E3"]
    assert "E0" not in cells[(0, "D")] + cells[(0, "N")]


def test_part_time_gets_proportional_load():
    p = problem(days=14, employees=[{"id": "F", "name": "Full", "fte": 1.0}, {"id": "H", "name": "Half", "fte": 0.5},
                                    {"id": "G", "name": "Full2", "fte": 1.0}, {"id": "K", "name": "Full3"}],
                fairness={"tag_balance": {}})
    r = solve(p, SolverOptions(time_limit_seconds=5))
    m = {e.employee_id: e for e in r.employees}
    assert m["H"].weighted_load < m["F"].weighted_load
    assert abs(m["H"].weighted_load / m["F"].weighted_load - 0.5) < 0.25


def test_history_reduces_future_load():
    p = problem(days=14, employees=[{"id": "A", "name": "A", "historical_load": 60}, {"id": "B", "name": "B"},
                                    {"id": "C", "name": "C"}, {"id": "D", "name": "D"}], fairness={"tag_balance": {}})
    r = solve(p, FAST)
    m = {e.employee_id: e for e in r.employees}
    assert m["A"].weighted_load < min(m[x].weighted_load for x in "BCD")


def test_stability_keeps_a_valid_baseline():
    first = solve(problem(), FAST)
    p = problem(baseline=[a.model_dump() for a in first.assignments],
                fairness={"stability": 100, "tag_balance": {"night": 3}})
    second = solve(p, FAST)
    assert second.fairness is not None and second.fairness.changes_from_baseline == 0


# ---------------------------------------------------------------- infeasibility
def test_precheck_names_impossible_cells():
    p = problem(shifts=[{"id": "D", "name": "Day", "start": "07:00", "end": "15:00",
                         "required_qualifications": ["rn"]}],
                employees=[{"id": "E0", "name": "A", "qualifications": ["rn"]}, {"id": "E1", "name": "B"}],
                demand=[{"shift_id": "D", "min_staff": 2}], fairness={})
    rep = precheck(p)
    assert {c.code for c in rep.conflicts} >= {"coverage_impossible"}
    r = solve(p, FAST)
    assert r.status == SolveStatus.infeasible and r.assignments == []
    assert any(x.id == "RSK-FEAS-001" and x.severity == "critical" for x in r.risks)


def test_solver_core_explains_rest_conflict_between_locks():
    p = SchedulingProblem.model_validate({
        "start_date": "2027-01-04", "days": 2,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"},
                   {"id": "N", "name": "Night", "start": "23:00", "end": "07:00"}],
        "employees": [{"id": "A", "name": "A"}, {"id": "B", "name": "B"}],
        "demand": [{"shift_id": "D", "min_staff": 1}, {"shift_id": "N", "min_staff": 1}],
        "locks": [{"employee_id": "A", "day": 0, "shift_id": "N"}, {"employee_id": "A", "day": 1, "shift_id": "D"}],
    })
    assert precheck(p).conflicts == []  # only the solver can see this
    r = solve(p, FAST)
    assert r.status == SolveStatus.infeasible
    codes = {c.code for c in r.conflicts if c.source == "solver_core"}
    assert "min_rest" in codes and "lock" in codes


def test_hard_rules_are_never_relaxed_silently():
    p = problem(demand=[{"shift_id": "D", "min_staff": 5}])  # 4 employees
    r = solve(p, FAST)
    assert r.status == SolveStatus.infeasible and r.assignments == []


# ---------------------------------------------------------------- validation of given schedules
def test_evaluate_reports_every_violation_kind():
    p = problem(days=2, employees=[{"id": "E0", "name": "A", "absences": [{"from_day": 1, "to_day": 1}]},
                                   {"id": "E1", "name": "B"}],
                shifts=[{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"},
                        {"id": "N", "name": "Night", "start": "23:00", "end": "07:00", "required_qualifications": ["n"]}],
                locks=[{"employee_id": "E1", "day": 1, "shift_id": "D"}], fairness={})
    ev = evaluate(EvaluateRequest(problem=p, assignments=[
        {"employee_id": "E0", "day": 0, "shift_id": "N"},
        {"employee_id": "E0", "day": 0, "shift_id": "D"},
        {"employee_id": "E0", "day": 1, "shift_id": "D"},
    ]))
    codes = {v.code for v in ev.hard_violations}
    assert {"unqualified", "multiple_shifts_same_day", "absent", "understaffed", "lock_broken",
            "insufficient_rest"} <= codes
    assert not ev.valid


def test_metrics_do_not_equate_equal_counts_with_equal_load():
    p = problem(days=2, employees=[{"id": "A", "name": "A"}, {"id": "B", "name": "B"}], fairness={})
    ev = evaluate(EvaluateRequest(problem=p, assignments=[
        {"employee_id": "A", "day": 0, "shift_id": "N"}, {"employee_id": "B", "day": 0, "shift_id": "D"},
        {"employee_id": "A", "day": 1, "shift_id": "N"}, {"employee_id": "B", "day": 1, "shift_id": "D"}]))
    m = {e.employee_id: e for e in ev.employees}
    assert m["A"].shifts == m["B"].shifts == 2
    assert m["A"].weighted_load > m["B"].weighted_load and m["A"].deviation > 0 > m["B"].deviation


# ---------------------------------------------------------------- scenarios and resilience
def test_scenario_absence_and_warnings():
    sc = Scenario.model_validate({"id": "s1", "name": "Two absent", "changes": [
        {"kind": "absence", "employee_id": "E0", "from_day": 0, "to_day": 3},
        {"kind": "absence", "employee_id": "NOPE", "from_day": 0, "to_day": 1},
        {"kind": "demand_delta", "shift_id": "D", "delta": 1},
        {"kind": "add_employee", "employee": {"id": "E9", "name": "New"}},
    ]})
    p2, warnings = apply_scenario(problem(), sc)
    assert len(warnings) == 1 and "NOPE" in warnings[0]
    assert len(p2.employees) == 5 and p2.demand[0].min_staff == 2
    r = solve(p2, FAST)
    assert not [a for a in r.assignments if a.employee_id == "E0" and a.day <= 3]
    assert problem().demand[0].min_staff == 1  # original untouched


def test_resilience_and_qualification_risk():
    p = problem(shifts=[{"id": "D", "name": "Day", "start": "07:00", "end": "15:00", "required_qualifications": ["x"]}],
                employees=[{"id": "A", "name": "A", "qualifications": ["x"]}, {"id": "B", "name": "B", "qualifications": ["x"]},
                           {"id": "C", "name": "C"}],
                demand=[{"shift_id": "D", "min_staff": 1}], days=4, rules={"max_consecutive_days": 2}, fairness={})
    entry = feasible_without(p, "A", FAST)
    assert entry.feasible_without is False
    assert feasible_without(p, "C", FAST).feasible_without is True
    assert not any(r.id == "RSK-QUAL-x" for r in precheck(p).risks)  # 2 holders, need 1: one reserve
    tight = p.model_copy(update={"demand": [p.demand[0].model_copy(update={"min_staff": 2})]})
    risks = precheck(tight).risks
    assert any(r.id == "RSK-QUAL-x" and r.severity == "high" for r in risks)


def test_cancellation_stops_quickly():
    start = time.perf_counter()
    r = solve(example_problem(), SolverOptions(time_limit_seconds=60), should_stop=lambda: True)
    assert time.perf_counter() - start < 10
    assert r.status in (SolveStatus.cancelled, SolveStatus.feasible, SolveStatus.optimal)


def test_tag_balance_regression_ortools_abs_offset():
    """OR-Tools 9.12 mis-negated the offset in add_abs_equality; the night-balance term then made
    a feasible problem 'infeasible'. The engine works around it with an explicit difference variable."""
    p = example_problem()
    p = p.model_copy(update={"fairness": p.fairness.model_copy(update={
        "load_balance": 0, "max_deviation": 0, "weekend_balance": 0, "tag_balance": {"night": 4},
        "preferences": 0, "overstaffing": 0})})
    assert solve(p, SolverOptions(time_limit_seconds=3)).status in (SolveStatus.optimal, SolveStatus.feasible)


# ---------------------------------------------------------------- contract validation
@pytest.mark.parametrize("over, msg", [
    ({"demand": [{"shift_id": "ZZ", "min_staff": 1}]}, "unknown shift"),
    ({"locks": [{"employee_id": "nobody", "day": 0}]}, "unknown employee"),
    ({"locks": [{"employee_id": "E0", "day": 30}]}, "outside the horizon"),
    ({"employees": [{"id": "E0", "name": "A"}, {"id": "E0", "name": "B"}]}, "duplicate employee"),
])
def test_structural_errors_are_rejected(over, msg):
    with pytest.raises(ValidationError, match=msg):
        problem(**over)



def ward_problem(tmp_path) -> SchedulingProblem:
    """The synthetic ward roster (sample_data/ward_roster.py) imported as the e2e test imports it."""
    from tests.test_claude_exchange_e2e import KIND, SHIFTS, WARD
    from app.engines.schedule_import import build_problem, propose
    from app.models.schedule_import import PersonDecision, ScheduleImportRequest, ValueDecision
    from app.models.scheduling import ShiftType
    path = WARD.build(tmp_path / "ward.xlsx")
    prop = propose(path, "f", "ward")
    c = prop.candidates[0]
    req = ScheduleImportRequest(
        sha256=prop.sha256, candidate_id=c.candidate_id, model_name="ward", empty_means="off", empty_confirmed=True,
        derive_demand=True, people=[PersonDecision(index=x.index, include=True) for x in c.people],
        values=[ValueDecision(value=v.value, kind=KIND[v.value][0], shift_id=KIND[v.value][1], confirmed=True)
                for v in c.values],
        shifts=[ShiftType.model_validate(s) for s in SHIFTS], shift_times_confirmed=True)
    return build_problem(path, "f", "ward", c, req)[0]


def test_infeasible_scenario_with_failed_construction_does_not_abort(tmp_path):
    """Regression (found by the Claude-exchange e2e test): seven of fourteen nurses on leave in the same week make
    the ward infeasible and its construction invalid. CP-SAT 9.12's interleaved portfolio aborted the whole
    process when given that invalid construction as a hint; the feasibility search now runs without it."""
    p = ward_problem(tmp_path)
    changes = [{"kind": "absence", "employee_id": e.id, "from_day": 14, "to_day": 20} for e in p.employees[:7]]
    scen, _ = apply_scenario(p, Scenario(id="x", name="leave", changes=changes))
    r = solve(scen, SolverOptions(time_limit_seconds=2))
    assert r.status == SolveStatus.infeasible and r.conflicts
    six = [{"kind": "absence", "employee_id": e.id, "from_day": 14, "to_day": 20} for e in p.employees[:6]]
    tight, _ = apply_scenario(p, Scenario(id="y", name="leave", changes=six))
    entry = feasible_without(tight, tight.employees[-1].id, SolverOptions(time_limit_seconds=2))
    assert entry.status in (SolveStatus.infeasible, SolveStatus.feasible, SolveStatus.optimal, SolveStatus.unknown)
