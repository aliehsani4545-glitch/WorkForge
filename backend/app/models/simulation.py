"""Simulation Lab contracts (engine 6, phase 8).

Three kinds of simulation model, each a plain structured definition (nothing is ever executed):

* ``parametric``: input variables (fixed or with a distribution) and output variables defined by a
  typed expression tree (a small safe AST: arithmetic, min/max/sum, comparisons, if, and/or/not).
  Run deterministically (every input at its base value) or by Monte Carlo with an explicit seed, with
  one-at-a-time sensitivity (tornado), a parameter sweep, best/base/worst cases and custom scenarios
  (stress tests are scenarios that combine several adverse overrides).
* ``staffing``: random absences (and optional demand increases and unavailable people) applied to a
  solved schedule from a Scheduling Lab run, measuring coverage shortfalls per day and shift.
* ``queue``: a discrete-event simulation of arrivals, service times, priorities and a server count
  that can change over time (unavailability windows), measuring waits, utilisation and backlog.

Every simulated figure is an outcome under the stated assumptions and seed. A "share of runs" is a
simulated frequency under those assumptions, never a probability of a real future event or a forecast.

Patterns are anchored (Pydantic applies ``pattern`` as a search).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import Field, model_validator

from app.models.common import ApiModel

# Short identifiers keep metric keys (<prefix>.<scenario>.<output>.<stat>) under 120 characters.
SimIdent = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$")]
ScenarioIdent = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")]
BASE_SCENARIO_ID = "base"

MAX_VARIABLES = 50
MAX_OUTPUTS = 30
MAX_SCENARIOS = 12
MAX_EXPR_DEPTH = 24
MAX_EXPR_NODES = 300
MAX_MC_RUNS = 100_000
MAX_SAMPLE_CELLS = 2_000_000  # runs x variables (and runs x sweep steps)
MAX_SWEEP_STEPS = 41


# ---------------------------------------------------------------- expression tree
class ConstExpr(ApiModel):
    type: Literal["const"] = "const"
    value: float


class VarExpr(ApiModel):
    type: Literal["var"] = "var"
    name: SimIdent


class BinaryExpr(ApiModel):
    type: Literal["binary"] = "binary"
    op: Literal["+", "-", "*", "/", "^"]
    left: "Expr"
    right: "Expr"


class NegExpr(ApiModel):
    type: Literal["neg"] = "neg"
    arg: "Expr"


class FuncExpr(ApiModel):
    type: Literal["func"] = "func"
    name: Literal["min", "max", "sum", "abs", "round", "floor", "ceil", "sqrt"]
    args: list["Expr"] = Field(min_length=1, max_length=20)


class CompareExpr(ApiModel):
    """1 when the comparison holds, else 0."""
    type: Literal["compare"] = "compare"
    op: Literal["lt", "le", "gt", "ge", "eq", "ne"]
    left: "Expr"
    right: "Expr"


class LogicExpr(ApiModel):
    """and/or over 1..n arguments, not over exactly one; non-zero counts as true; result is 1 or 0."""
    type: Literal["logic"] = "logic"
    op: Literal["and", "or", "not"]
    args: list["Expr"] = Field(min_length=1, max_length=20)


class IfExpr(ApiModel):
    type: Literal["if"] = "if"
    condition: "Expr"
    then: "Expr"
    otherwise: "Expr"


Expr = Annotated[Union[ConstExpr, VarExpr, BinaryExpr, NegExpr, FuncExpr, CompareExpr, LogicExpr, IfExpr],
                 Field(discriminator="type")]

for _m in (BinaryExpr, NegExpr, FuncExpr, CompareExpr, LogicExpr, IfExpr):
    _m.model_rebuild()


# ---------------------------------------------------------------- distributions
class FixedDist(ApiModel):
    kind: Literal["fixed"] = "fixed"
    value: float


class UniformDist(ApiModel):
    kind: Literal["uniform"] = "uniform"
    low: float
    high: float

    @model_validator(mode="after")
    def _order(self) -> UniformDist:
        if self.high <= self.low:
            raise ValueError("uniform: high must be greater than low")
        return self


class TriangularDist(ApiModel):
    kind: Literal["triangular"] = "triangular"
    low: float
    mode: float
    high: float

    @model_validator(mode="after")
    def _order(self) -> TriangularDist:
        if not (self.low <= self.mode <= self.high) or self.high <= self.low:
            raise ValueError("triangular: low <= mode <= high and low < high are required")
        return self


class NormalDist(ApiModel):
    kind: Literal["normal"] = "normal"
    mean: float
    sd: float = Field(gt=0)


class LognormalDist(ApiModel):
    """Parameterised by the mean and standard deviation of the variable itself (not of its logarithm)."""
    kind: Literal["lognormal"] = "lognormal"
    mean: float = Field(gt=0)
    sd: float = Field(gt=0)


class ExponentialDist(ApiModel):
    kind: Literal["exponential"] = "exponential"
    mean: float = Field(gt=0)


class DiscreteDist(ApiModel):
    kind: Literal["discrete"] = "discrete"
    values: list[float] = Field(min_length=1, max_length=200)
    weights: list[float] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _weights(self) -> DiscreteDist:
        if len(self.values) != len(self.weights):
            raise ValueError("discrete: values and weights must have the same length")
        if any(w < 0 for w in self.weights) or sum(self.weights) <= 0:
            raise ValueError("discrete: weights must be >= 0 with a positive sum")
        return self


class EmpiricalDist(ApiModel):
    """Resampled with replacement (bootstrap) from the numeric values of one column of an attached table."""
    kind: Literal["empirical"] = "empirical"
    file_id: str = Field(min_length=1, max_length=64)
    table_id: str = Field(min_length=1, max_length=1024)
    column: str = Field(min_length=1, max_length=255)


Distribution = Annotated[Union[FixedDist, UniformDist, TriangularDist, NormalDist, LognormalDist, ExponentialDist,
                               DiscreteDist, EmpiricalDist], Field(discriminator="kind")]


# ---------------------------------------------------------------- parametric model
class InputVariable(ApiModel):
    name: SimIdent
    label: str = Field("", max_length=200)
    unit: str | None = Field(None, max_length=40)
    distribution: Distribution
    base: float | None = Field(None, description="Value used by deterministic runs; null = the distribution's "
                                                 "central value (fixed value, mean, mode for triangular, median "
                                                 "for empirical)")
    low: float | None = Field(None, description="Sensitivity low value; null = P10 of the distribution "
                                                "(base - 10 % for a fixed value)")
    high: float | None = Field(None, description="Sensitivity high value; null = P90 (base + 10 % for a fixed value)")


class OutputVariable(ApiModel):
    name: SimIdent
    label: str = Field("", max_length=200)
    unit: str | None = Field(None, max_length=40)
    expression: Expr
    direction: Literal["higher_is_better", "lower_is_better", "neutral"] = "neutral"
    threshold: float | None = Field(None, description="Report the share of runs beyond this value")
    threshold_side: Literal["above", "below"] = "above"


class VariableOverride(ApiModel):
    variable: SimIdent
    mode: Literal["set", "scale", "shift"] = Field(description="set: fixed value; scale: multiply every sampled "
                                                               "value; shift: add to every sampled value")
    value: float


class SimScenario(ApiModel):
    id: ScenarioIdent
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["custom", "stress", "best", "worst"] = "custom"
    overrides: list[VariableOverride] = Field(min_length=1, max_length=MAX_VARIABLES)


class SweepSpec(ApiModel):
    variable: SimIdent
    start: float
    stop: float
    steps: int = Field(11, ge=2, le=MAX_SWEEP_STEPS)


class ParametricSettings(ApiModel):
    mode: Literal["deterministic", "monte_carlo"] = "monte_carlo"
    runs: int = Field(5000, ge=100, le=MAX_MC_RUNS)
    seed: int = Field(42, ge=0, le=2**32 - 1)
    sensitivity: bool = True
    extremes: bool = Field(True, description="Derive best and worst cases from the one-at-a-time sensitivity")
    primary_output: SimIdent | None = Field(None, description="Output used for best/worst and the tornado; "
                                                              "null = the first output")
    sweep: SweepSpec | None = None


class ParametricModel(ApiModel):
    kind: Literal["parametric"] = "parametric"
    variables: list[InputVariable] = Field(min_length=1, max_length=MAX_VARIABLES)
    outputs: list[OutputVariable] = Field(min_length=1, max_length=MAX_OUTPUTS)
    scenarios: list[SimScenario] = Field(default_factory=list, max_length=MAX_SCENARIOS)
    settings: ParametricSettings = Field(default_factory=ParametricSettings)
    assumptions: list[str] = Field(default_factory=list, max_length=50, description="Free-text assumptions shown "
                                                                                    "with every result")


# ---------------------------------------------------------------- staffing model
class Unavailability(ApiModel):
    employee_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    from_day: int = Field(ge=0, le=370)
    to_day: int = Field(ge=0, le=370, description="Inclusive")


class StaffingScenario(ApiModel):
    id: ScenarioIdent
    name: str = Field(min_length=1, max_length=120)
    absence_rate: float = Field(0.05, ge=0, le=0.9, description="Expected share of scheduled person-days lost "
                                                               "to unplanned absence")
    mean_absence_days: float = Field(1.0, ge=1, le=60, description="Mean length of an absence spell (1 = "
                                                                   "independent days)")
    demand_change_percent: float = Field(0.0, ge=-100, le=500)
    demand_change_staff: int = Field(0, ge=-100, le=100)
    demand_shift_ids: list[str] = Field(default_factory=list, max_length=24, description="Empty = every shift")
    unavailable: list[Unavailability] = Field(default_factory=list, max_length=500)


class StaffingModel(ApiModel):
    kind: Literal["staffing"] = "staffing"
    run_id: str = Field(pattern=r"^srn_[0-9a-f]{16}$", description="A Scheduling Lab run with a schedule")
    schedule_scenario_id: str | None = Field(None, max_length=64, description="Use this scenario's schedule of "
                                                                              "the run; null = the baseline")
    scenarios: list[StaffingScenario] = Field(min_length=1, max_length=MAX_SCENARIOS)
    replacement: Literal["none", "reassign_idle"] = Field(
        "reassign_idle", description="reassign_idle: greedily call in idle, available, qualified staff when the "
                                     "rest, consecutive-day and shift-limit rules allow (no re-solve)")
    runs: int = Field(1000, ge=10, le=20_000)
    seed: int = Field(42, ge=0, le=2**32 - 1)

    @model_validator(mode="after")
    def _ids(self) -> StaffingModel:
        ids = [s.id for s in self.scenarios]
        if len(set(ids)) != len(ids):
            raise ValueError("scenario ids must be unique")
        return self


# ---------------------------------------------------------------- queue model
class RatePeriod(ApiModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    rate: float = Field(ge=0, description="Mean arrivals per time unit in [start, end)")


class InterarrivalArrivals(ApiModel):
    kind: Literal["interarrival"] = "interarrival"
    distribution: Distribution


class ScheduledArrivals(ApiModel):
    """A Poisson process whose rate changes over time (piecewise constant; zero outside the periods)."""
    kind: Literal["rate_schedule"] = "rate_schedule"
    periods: list[RatePeriod] = Field(min_length=1, max_length=200)


Arrivals = Annotated[Union[InterarrivalArrivals, ScheduledArrivals], Field(discriminator="kind")]


class JobClass(ApiModel):
    name: SimIdent
    share: float = Field(gt=0, description="Relative share of arrivals (normalised)")
    priority: int = Field(0, ge=0, le=9, description="0 is served first; equal priority = first come, first served")
    service: Distribution


class CapacityWindow(ApiModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    servers: int = Field(ge=0, le=1000, description="Server count in [start, end) (fewer = unavailability)")


class QueueScenario(ApiModel):
    id: ScenarioIdent
    name: str = Field(min_length=1, max_length=120)
    arrival_rate_factor: float = Field(1.0, gt=0, le=20, description="Multiplies the arrival rate")
    service_time_factor: float = Field(1.0, gt=0, le=20, description="Multiplies every service time")
    server_delta: int = Field(0, ge=-1000, le=1000, description="Added to the server count at every time")
    extra_windows: list[CapacityWindow] = Field(default_factory=list, max_length=50,
                                                description="Applied after the model's windows")


class QueueModel(ApiModel):
    kind: Literal["queue"] = "queue"
    time_unit: str = Field("minutes", min_length=1, max_length=20)
    horizon: float = Field(gt=0, le=1e7)
    arrivals: Arrivals
    classes: list[JobClass] = Field(min_length=1, max_length=10)
    servers: int = Field(ge=0, le=1000)
    capacity_windows: list[CapacityWindow] = Field(default_factory=list, max_length=100)
    scenarios: list[QueueScenario] = Field(default_factory=list, max_length=MAX_SCENARIOS)
    replications: int = Field(200, ge=1, le=5000)
    seed: int = Field(42, ge=0, le=2**32 - 1)
    time_points: int = Field(48, ge=4, le=200, description="Grid points for backlog and utilisation over time")

    @model_validator(mode="after")
    def _windows(self) -> QueueModel:
        for w in self.capacity_windows:
            if w.end <= w.start:
                raise ValueError("capacity window: end must be after start")
        if isinstance(self.arrivals, ScheduledArrivals):
            for p in self.arrivals.periods:
                if p.end <= p.start:
                    raise ValueError("rate period: end must be after start")
        names = [c.name for c in self.classes]
        if len(set(names)) != len(names):
            raise ValueError("job class names must be unique")
        ids = [s.id for s in self.scenarios]
        if BASE_SCENARIO_ID in ids or len(set(ids)) != len(ids):
            raise ValueError("scenario ids must be unique and not 'base'")
        return self


ModelDefinition = Annotated[Union[ParametricModel, StaffingModel, QueueModel], Field(discriminator="kind")]


# ---------------------------------------------------------------- saved models and runs
class SimulationModelBody(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    definition: ModelDefinition


class SimulationModel(SimulationModelBody):
    id: str = Field(description="'sim_<16 hex>'")
    project_id: str
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class SimulationModelSummary(ApiModel):
    id: str
    name: str
    kind: Literal["parametric", "staffing", "queue"]
    version: int
    updated_at: datetime


class SimulationModelDeleted(ApiModel):
    status: Literal["deleted"] = "deleted"


class SimulationRunRequest(ApiModel):
    name: str = Field("Simulation", min_length=1, max_length=200)
    model_id: str | None = Field(None, max_length=40, description="Saved model this definition came from, if any")
    model_version: int | None = Field(None, ge=1)
    definition: ModelDefinition


class NumericColumn(ApiModel):
    name: str
    numeric_values: int
    total_rows: int
    mean: float | None
    minimum: float | None
    maximum: float | None


# ---------------------------------------------------------------- result payloads
class Histogram(ApiModel):
    edges: list[float]
    counts: list[int]


class Stats(ApiModel):
    """Summary of simulated values; None when no run produced a finite value."""
    n: int = Field(description="Runs with a finite value")
    undefined: int = Field(description="Runs where the value was not computable (e.g. division by zero)")
    mean: float | None
    sd: float | None
    p5: float | None
    p50: float | None
    p95: float | None
    minimum: float | None
    maximum: float | None
    threshold_share: float | None = Field(None, description="Share of runs beyond the threshold (of all runs); "
                                                            "a simulated frequency under the stated assumptions")


class OutputSummary(ApiModel):
    output: str
    deterministic: float | None = Field(description="Value with every input at its base value (scenario applied)")
    stats: Stats | None = Field(description="Monte Carlo summary; null in deterministic mode")
    histogram: Histogram | None


class ScenarioOutcome(ApiModel):
    scenario_id: str
    name: str
    kind: Literal["base", "custom", "stress", "best", "worst"]
    overrides: list[VariableOverride]
    outputs: list[OutputSummary]


class TornadoBar(ApiModel):
    variable: str
    low_input: float
    high_input: float
    output_at_low: float | None
    output_at_high: float | None
    swing: float | None


class SweepPoint(ApiModel):
    value: float
    deterministic: float | None
    p5: float | None
    p50: float | None
    p95: float | None
    mean: float | None


class SweepResult(ApiModel):
    variable: str
    output: str
    points: list[SweepPoint]


class VariableInfo(ApiModel):
    name: str
    label: str
    unit: str | None
    distribution: str = Field(description="Plain-language description of the distribution")
    base: float
    low: float
    high: float
    source_rows: int | None = Field(None, description="Numeric values available (empirical only)")


class ParametricResult(ApiModel):
    kind: Literal["parametric"] = "parametric"
    mode: Literal["deterministic", "monte_carlo"]
    runs: int
    seed: int
    primary_output: str
    variables: list[VariableInfo]
    formulas: dict[str, str] = Field(description="Output name -> rendered expression")
    scenarios: list[ScenarioOutcome]
    tornado: list[TornadoBar] | None
    sweep: SweepResult | None


class StaffingStats(ApiModel):
    mean: float | None
    sd: float | None
    p5: float | None
    p50: float | None
    p95: float | None
    maximum: float | None


class StaffingCell(ApiModel):
    day: int
    shift_id: str
    required: int
    scheduled: int
    mean_shortfall: float
    share_runs_short: float = Field(description="Share of simulated runs with at least one uncovered slot")


class StaffingDay(ApiModel):
    day: int
    required: int
    mean_uncovered: float
    p5: float
    p50: float
    p95: float


class StaffingOutcome(ApiModel):
    scenario_id: str
    name: str
    parameters: StaffingScenario
    deterministic_uncovered: int = Field(description="Uncovered slots with demand changes and unavailable people "
                                                     "applied, before random absences")
    uncovered_slots: StaffingStats
    short_cells: StaffingStats
    absences: StaffingStats
    replacements: StaffingStats
    share_runs_with_shortfall: float
    histogram: Histogram
    by_day: list[StaffingDay]
    worst_cells: list[StaffingCell]
    validated_samples: int = Field(description="Repaired schedules re-checked by the scheduling validator")
    validator_rule_violations: int = Field(description="Hard-rule violations other than coverage found in them")


class StaffingResult(ApiModel):
    kind: Literal["staffing"] = "staffing"
    run_id: str
    problem_name: str
    problem_fingerprint: str
    schedule_scenario_id: str | None
    days: int
    start_date: str
    shifts: list[str]
    employees: int
    scheduled_assignments: int
    required_slots: int
    baseline_shortfall_slots: int = Field(description="Uncovered slots of the source schedule itself (validator)")
    runs: int
    seed: int
    replacement: str
    outcomes: list[StaffingOutcome]


class QueueKpi(ApiModel):
    key: str
    label: str
    unit: str | None
    stats: StaffingStats
    undefined: int = Field(description="Replications where the KPI was not computable")


class QueueTimePoint(ApiModel):
    time: float
    backlog_p5: float
    backlog_p50: float
    backlog_p95: float
    backlog_mean: float
    servers: int
    utilisation_mean: float | None


class QueueOutcome(ApiModel):
    scenario_id: str
    name: str
    parameters: QueueScenario | None
    kpis: list[QueueKpi]
    over_time: list[QueueTimePoint]
    wait_histogram: Histogram
    class_waits: dict[str, StaffingStats]


class QueueResult(ApiModel):
    kind: Literal["queue"] = "queue"
    time_unit: str
    horizon: float
    replications: int
    seed: int
    outcomes: list[QueueOutcome]


SimulationPayload = Annotated[Union[ParametricResult, StaffingResult, QueueResult], Field(discriminator="kind")]
