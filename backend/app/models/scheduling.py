"""Scheduling, fairness and resource-allocation contracts (Phase 10).

A :class:`SchedulingProblem` is a self-contained description of a staffing
problem: a planning horizon of days, shift types, employees, staffing demand,
hard rules, locks (protected assignments) and a configurable fairness policy.
It is not tied to any spreadsheet layout or industry.

Days are integer indices ``0 .. days-1`` from ``start_date``; ``weekday`` 0 is
Monday. Everything is validated structurally here (unknown ids, out-of-range
days) so that the engine only ever sees a consistent model.

Status semantics are strict: ``optimal`` is reported only when CP-SAT proved
optimality; a time-limited result is ``feasible``; ``infeasible`` is a proof
that no assignment satisfies the hard rules; ``unknown`` means the time limit
ended before any solution or proof was found.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.models.common import ApiModel

Ident = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["07:00"])]
Tag = Annotated[str, Field(pattern=r"^[a-z0-9_\-]{1,32}$")]

MAX_DAYS = 371
MAX_EMPLOYEES = 500
MAX_SHIFTS = 24


# ---------------------------------------------------------------- problem
class ShiftType(ApiModel):
    id: Ident
    name: str = Field(min_length=1, max_length=100)
    start: Clock
    end: Clock = Field(description="End time; an end at or before start means the shift crosses midnight")
    workload_weight: float = Field(1.0, ge=0, le=100,
                                   description="Intensity multiplier; workload = hours x weight")
    required_qualifications: list[Tag] = Field(default_factory=list, max_length=20)
    tags: list[Tag] = Field(default_factory=list, max_length=20,
                            description="Free labels such as 'night' or 'demanding', usable in fairness balancing")

    @property
    def start_minute(self) -> int:
        h, m = self.start.split(":")
        return int(h) * 60 + int(m)

    @property
    def duration_minutes(self) -> int:
        h, m = self.end.split(":")
        end = int(h) * 60 + int(m)
        d = end - self.start_minute
        return d if d > 0 else d + 1440


class DayRange(ApiModel):
    from_day: int = Field(ge=0, lt=MAX_DAYS)
    to_day: int = Field(ge=0, lt=MAX_DAYS, description="Inclusive")

    @model_validator(mode="after")
    def _order(self) -> DayRange:
        if self.to_day < self.from_day:
            raise ValueError("to_day must be >= from_day")
        return self


class Employee(ApiModel):
    id: Ident
    name: str = Field(min_length=1, max_length=200)
    team: str | None = Field(None, max_length=100)
    fte: float = Field(1.0, gt=0, le=1.5, description="Working-time fraction; fairness targets scale with it")
    qualifications: list[Tag] = Field(default_factory=list, max_length=50)
    absences: list[DayRange] = Field(default_factory=list, max_length=200)
    min_shifts: int | None = Field(None, ge=0, le=MAX_DAYS)
    max_shifts: int | None = Field(None, ge=0, le=MAX_DAYS)
    max_consecutive_days: int | None = Field(None, ge=1, le=MAX_DAYS)
    avoid_shift_ids: list[Ident] = Field(default_factory=list, description="Soft preference")
    historical_load: float = Field(0.0, ge=0, le=1e6,
                                   description="Weighted load carried over from earlier periods (hours x weight)")

    def absent_days(self, days: int) -> set[int]:
        out: set[int] = set()
        for r in self.absences:
            out.update(range(r.from_day, min(r.to_day, days - 1) + 1))
        return out


class Demand(ApiModel):
    shift_id: Ident
    min_staff: int = Field(ge=0, le=MAX_EMPLOYEES)
    max_staff: int | None = Field(None, ge=0, le=MAX_EMPLOYEES)
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] | None = Field(
        None, description="Restrict to these weekdays (0 = Monday); null = every day")
    days: list[Annotated[int, Field(ge=0, lt=MAX_DAYS)]] | None = Field(
        None, description="Restrict to these day indices; overrides weekdays when given")

    @model_validator(mode="after")
    def _range(self) -> Demand:
        if self.max_staff is not None and self.max_staff < self.min_staff:
            raise ValueError("max_staff must be >= min_staff")
        return self


class Assignment(ApiModel):
    employee_id: Ident
    day: int = Field(ge=0, lt=MAX_DAYS)
    shift_id: Ident


class Lock(ApiModel):
    """A protected cell. ``shift_id`` null means the employee is locked off that day."""
    employee_id: Ident
    day: int = Field(ge=0, lt=MAX_DAYS)
    shift_id: Ident | None = None


class SchedulingRules(ApiModel):
    min_rest_hours: float = Field(11.0, ge=0, le=48)
    max_consecutive_days: int = Field(6, ge=1, le=MAX_DAYS)
    weekend_days: list[Annotated[int, Field(ge=0, le=6)]] = Field(default_factory=lambda: [5, 6])


class FairnessPolicy(ApiModel):
    """Integer weights of the soft objective (0 disables a term). At weight 1, one weighted hour of
    load deviation, one shift of weekend/tag imbalance, one avoided assignment, one changed baseline
    assignment and one assignment above minimum staffing cost the same. Fairness targets share the
    assigned load in proportion to FTE x available days, so absences and part-time are accounted for."""
    load_balance: int = Field(10, ge=0, le=1000, description="Deviation of weighted workload from target")
    max_deviation: int = Field(5, ge=0, le=1000, description="Largest individual deviation (worst-off person)")
    weekend_balance: int = Field(3, ge=0, le=1000)
    tag_balance: dict[Tag, Annotated[int, Field(ge=0, le=1000)]] = Field(
        default_factory=dict, description="Balance the count of shifts carrying each tag, e.g. {'night': 3}")
    preferences: int = Field(2, ge=0, le=1000, description="Penalty per assignment to an avoided shift")
    stability: int = Field(0, ge=0, le=1000, description="Penalty per baseline assignment that is changed")
    overstaffing: int = Field(10, ge=0, le=1000, description="Penalty per assignment above a cell's minimum")
    include_history: bool = Field(True, description="Count historical_load towards targets")


class SchedulingProblem(ApiModel):
    name: str = Field("Schedule", min_length=1, max_length=200)
    start_date: date
    days: int = Field(ge=1, le=MAX_DAYS)
    shifts: list[ShiftType] = Field(min_length=1, max_length=MAX_SHIFTS)
    employees: list[Employee] = Field(min_length=1, max_length=MAX_EMPLOYEES)
    demand: list[Demand] = Field(default_factory=list, max_length=2000)
    rules: SchedulingRules = Field(default_factory=SchedulingRules)
    fairness: FairnessPolicy = Field(default_factory=FairnessPolicy)
    locks: list[Lock] = Field(default_factory=list, max_length=20000)
    baseline: list[Assignment] | None = Field(
        None, max_length=200000, description="Current schedule; used for stability and change counts")

    @model_validator(mode="after")
    def _references(self) -> SchedulingProblem:
        errors: list[str] = []
        shift_ids = [s.id for s in self.shifts]
        emp_ids = [e.id for e in self.employees]
        for label, ids in (("shift", shift_ids), ("employee", emp_ids)):
            dup = sorted({i for i in ids if ids.count(i) > 1})
            if dup:
                errors.append(f"duplicate {label} id(s): {', '.join(dup)}")
        s_set, e_set = set(shift_ids), set(emp_ids)
        for i, d in enumerate(self.demand):
            if d.shift_id not in s_set:
                errors.append(f"demand[{i}]: unknown shift '{d.shift_id}'")
            if d.days and any(x >= self.days for x in d.days):
                errors.append(f"demand[{i}]: day outside the horizon")
        for i, e in enumerate(self.employees):
            for s in e.avoid_shift_ids:
                if s not in s_set:
                    errors.append(f"employees[{i}]: unknown avoided shift '{s}'")
        for label, items in (("locks", self.locks), ("baseline", self.baseline or [])):
            for i, a in enumerate(items):
                if a.employee_id not in e_set:
                    errors.append(f"{label}[{i}]: unknown employee '{a.employee_id}'")
                if a.shift_id is not None and a.shift_id not in s_set:
                    errors.append(f"{label}[{i}]: unknown shift '{a.shift_id}'")
                if a.day >= self.days:
                    errors.append(f"{label}[{i}]: day {a.day} outside the horizon")
        seen: set[tuple[str, int]] = set()
        for i, lk in enumerate(self.locks):
            if (lk.employee_id, lk.day) in seen:
                errors.append(f"locks[{i}]: more than one lock for {lk.employee_id} on day {lk.day}")
            seen.add((lk.employee_id, lk.day))
        if errors:
            raise ValueError("; ".join(errors[:20]))
        return self


# ---------------------------------------------------------------- scenarios
class AbsenceChange(ApiModel):
    kind: Literal["absence"] = "absence"
    employee_id: Ident
    from_day: int = Field(ge=0, lt=MAX_DAYS)
    to_day: int = Field(ge=0, lt=MAX_DAYS)


class RemoveEmployeeChange(ApiModel):
    kind: Literal["remove_employee"] = "remove_employee"
    employee_id: Ident


class AddEmployeeChange(ApiModel):
    kind: Literal["add_employee"] = "add_employee"
    employee: Employee


class DemandDeltaChange(ApiModel):
    kind: Literal["demand_delta"] = "demand_delta"
    shift_id: Ident | None = Field(None, description="null = every shift")
    delta: int = Field(ge=-MAX_EMPLOYEES, le=MAX_EMPLOYEES, description="Added to min_staff (floored at 0)")


class SetFteChange(ApiModel):
    kind: Literal["set_fte"] = "set_fte"
    employee_id: Ident
    fte: float = Field(gt=0, le=1.5)


ScenarioChange = Annotated[AbsenceChange | RemoveEmployeeChange | AddEmployeeChange | DemandDeltaChange
                           | SetFteChange, Field(discriminator="kind")]


class Scenario(ApiModel):
    id: Ident
    name: str = Field(min_length=1, max_length=200)
    changes: list[ScenarioChange] = Field(min_length=1, max_length=100)


class SolverOptions(ApiModel):
    time_limit_seconds: float = Field(10.0, ge=0.1, le=600)
    random_seed: int = Field(0, ge=0, le=2**31 - 1)
    workers: int = Field(1, ge=1, le=16, description="1 = deterministic; more workers are faster but not reproducible")


# ---------------------------------------------------------------- results
class SolveStatus(StrEnum):
    optimal = "optimal"
    feasible = "feasible"
    infeasible = "infeasible"
    unknown = "unknown"
    cancelled = "cancelled"


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    informational = "informational"


class Conflict(ApiModel):
    """A reason the hard rules cannot all be met (pre-check or solver core)."""
    code: str
    message: str
    source: Literal["precheck", "solver_core"]
    day: int | None = None
    shift_id: str | None = None
    employee_id: str | None = None


class HardViolation(ApiModel):
    code: str
    message: str
    employee_id: str | None = None
    day: int | None = None
    shift_id: str | None = None


class CoverageCell(ApiModel):
    day: int
    shift_id: str
    required: int
    maximum: int | None
    assigned: int
    eligible: int = Field(description="Available and qualified employees for this cell")


class EmployeeMetrics(ApiModel):
    employee_id: str
    name: str
    team: str | None
    fte: float
    available_days: int
    shifts: int
    hours: float
    weighted_load: float
    historical_load: float
    target_load: float
    deviation: float = Field(description="weighted_load + counted history - target")
    weekend_shifts: int
    weekend_target: float
    tag_counts: dict[str, int]
    avoided_assignments: int
    longest_run: int
    changed_from_baseline: int | None


class FairnessSummary(ApiModel):
    total_weighted_load: float
    mean_abs_deviation: float
    max_abs_deviation: float
    load_per_fte_gap: float = Field(description="Max - min of load (incl. history) per capacity share, in weighted hours per average employee")
    gini: float = Field(description="Gini coefficient of load per capacity unit; 0 = perfectly proportional")
    weekend_gap: float = Field(description="Max - min of weekend shifts relative to target")
    tag_gaps: dict[str, float]
    preference_violations: int
    changes_from_baseline: int | None


class RiskItem(ApiModel):
    id: str
    category: Literal["feasibility", "capacity", "fairness", "dependency", "resilience", "data"]
    severity: Severity
    kind: Literal["existing_defect", "potential_risk"]
    title: str
    description: str
    evidence: list[str]
    mitigation: str
    affected: list[str] = Field(default_factory=list)


class OptimisationQuality(StrEnum):
    """How far the fairness objective was optimised, stated from measurements only."""
    proven_optimal = "proven_optimal"            # CP-SAT proved no schedule scores better
    optimised = "optimised"                      # improvement ran its full budget; gap to bound reported
    partially_optimised = "partially_optimised"  # improvement stopped early (time or user)
    not_optimised = "not_optimised"              # a hard-rule-valid schedule only


class OptimisationPhase(ApiModel):
    name: Literal["construction", "feasibility_search", "local_search", "cp_sat_polish"]
    seconds: float
    objective: float | None = Field(None, description="Objective after the phase (recomputed from the schedule)")
    outcome: str


class OptimisationReport(ApiModel):
    quality: OptimisationQuality
    objective: float | None = Field(description="Soft objective of the returned schedule, recomputed independently "
                                                "of the solver (penalty units: 10 = one weighted hour, one shift or one preference "
                                                "at weight 1)")
    lower_bound: float | None = Field(description="Proven lower bound from CP-SAT for the same objective, if any")
    gap_percent: float | None = Field(description="(objective - lower_bound) / objective x 100; the true optimum "
                                                  "lies between the two")
    construction_objective: float | None = None
    phases: list[OptimisationPhase]
    deterministic: bool = Field(description="True if the same input and seed give the same schedule")
    explanation: str


class ScheduleResult(ApiModel):
    status: SolveStatus
    status_explanation: str
    objective: float | None
    best_bound: float | None
    wall_time_seconds: float
    assignments: list[Assignment]
    employees: list[EmployeeMetrics]
    fairness: FairnessSummary | None
    coverage_shortfalls: list[CoverageCell]
    tight_cells: int = Field(description="Cells where eligible staff equals the minimum (no slack)")
    conflicts: list[Conflict]
    hard_violations: list[HardViolation] = Field(
        description="Independent re-check of the returned assignments; must be empty for solver output")
    risks: list[RiskItem]
    notes: list[str]
    optimisation: OptimisationReport | None = None


class ResilienceEntry(ApiModel):
    employee_id: str
    name: str
    feasible_without: bool | None = Field(description="null = undecided within the time limit")
    status: SolveStatus


class ScenarioResult(ApiModel):
    scenario_id: str
    name: str
    changes: list[ScenarioChange]
    warnings: list[str]
    result: ScheduleResult


class ScheduleRunRequest(ApiModel):
    problem: SchedulingProblem
    scenarios: list[Scenario] = Field(default_factory=list, max_length=20)
    solver: SolverOptions = Field(default_factory=SolverOptions)
    analyze_resilience: bool = Field(False, description="Re-solve without each employee (feasibility only)")


class ScheduleRun(ApiModel):
    id: str
    project_id: str
    created_at: datetime
    problem_name: str
    problem_fingerprint: str = Field(description="SHA-256 of the canonical problem JSON")
    request: ScheduleRunRequest
    baseline: ScheduleResult
    scenarios: list[ScenarioResult]
    resilience: list[ResilienceEntry] | None


class ScheduleRunSummary(ApiModel):
    id: str
    created_at: datetime
    problem_name: str
    problem_fingerprint: str
    status: SolveStatus
    scenario_count: int
    max_abs_deviation: float | None


class EvaluateRequest(ApiModel):
    problem: SchedulingProblem
    assignments: list[Assignment] = Field(max_length=200000)


class Evaluation(ApiModel):
    """Independent check of a given schedule (manual or imported) against the problem."""
    valid: bool
    hard_violations: list[HardViolation]
    coverage_shortfalls: list[CoverageCell]
    employees: list[EmployeeMetrics]
    fairness: FairnessSummary
    risks: list[RiskItem]


class PrecheckReport(ApiModel):
    conflicts: list[Conflict]
    total_required_shifts: int
    total_available_shift_capacity: int
    tight_cells: int
    risks: list[RiskItem]
