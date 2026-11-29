"""Time & Scheduling Intelligence (engine 9): staffing schedules with hard rules,
configurable multi-dimensional fairness, CP-SAT optimisation, infeasibility
explanation, independent validation, scenarios and resilience analysis."""

from app.engines.scheduling.examples import example_problem
from app.engines.scheduling.index import build_index
from app.engines.scheduling.metrics import compute_metrics, validate
from app.engines.scheduling.precheck import build_risks, precheck_report
from app.engines.scheduling.precheck import precheck as _precheck
from app.engines.scheduling.scenarios import apply_scenario
from app.engines.scheduling.solver import feasible_without, solve
from app.models.scheduling import Evaluation, EvaluateRequest, PrecheckReport, SchedulingProblem

__all__ = ["apply_scenario", "evaluate", "example_problem", "feasible_without", "precheck", "solve"]


def evaluate(req: EvaluateRequest) -> Evaluation:
    """Check a given schedule (manual, imported or reviewer-proposed) against the problem."""
    idx = build_index(req.problem)
    violations, shortfalls = validate(idx, req.assignments)
    employees, fairness = compute_metrics(idx, req.assignments)
    _conflicts, tight = _precheck(idx)
    return Evaluation(valid=not violations, hard_violations=violations, coverage_shortfalls=shortfalls,
                      employees=employees, fairness=fairness,
                      risks=build_risks(idx, [], tight, fairness, shortfalls))


def precheck(problem: SchedulingProblem) -> PrecheckReport:
    return precheck_report(build_index(problem))
