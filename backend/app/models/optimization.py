"""Optimization Lab contracts (Engine 07, phase 9).

A general linear / integer / constraint model as structured data. Nothing is ever parsed or evaluated
from text: variables, linear constraints and objectives are typed records, and every reference is
checked here, so the engine only ever sees a consistent model.

Status semantics are strict (see ``docs/OPTIMIZATION_LAB.md``):

- ``optimal``: the solver proved optimality and the returned solution's objective matches the proven
  bound within the stated tolerance. A time-limited result is never ``optimal``.
- ``feasible``: a solution satisfying every hard constraint was found, but optimality is not proven
  (time limit, first-solution mode, an unproven lexicographic stage or a non-zero gap).
- ``infeasible``: the solver proved that no assignment satisfies the hard constraints.
- ``unbounded``: the objective can improve without limit.
- ``unknown``: the limit ended before a solution or a proof was found.

Quality flags refine that: ``proven_optimal``, ``approximate`` (proved within a non-zero gap the user
allowed, or a first-order LP method), ``heuristic`` (first-solution mode, or a lexicographic stage that
was not proven), ``time_limited`` and ``optimality_proven``.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.models.common import ApiModel

# Names fit the results index key pattern once prefixed (opt.slack.<name>, opt.value.<name>):
# a base of at most 40 characters plus up to two members of at most 30 characters.
BASE_NAME = r"[A-Za-z_][A-Za-z0-9_.\-]{0,39}"
MEMBER = r"[A-Za-z0-9_.\-]{1,30}"
NAME_PATTERN = rf"^{BASE_NAME}$"
REF_PATTERN = rf"^{BASE_NAME}(\[{MEMBER}(,{MEMBER})?\])?$"
MEMBER_PATTERN = rf"^{MEMBER}$"

Name = Annotated[str, Field(pattern=NAME_PATTERN)]
Ref = Annotated[str, Field(pattern=REF_PATTERN)]
Member = Annotated[str, Field(pattern=MEMBER_PATTERN)]
Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e12, le=1e12)]

MAX_EXPANDED_VARIABLES = 200_000
MAX_CONSTRAINTS = 100_000
MAX_TERMS = 2_000_000
MODEL_ID_PATTERN = r"^opm_[0-9a-f]{16}$"


# ---------------------------------------------------------------- model
class SetMember(ApiModel):
    id: Member
    label: str | None = Field(None, max_length=200)


class IndexSet(ApiModel):
    """A simple index set. Variable families indexed by it expand to ``name[member]``."""
    name: Name
    label: str | None = Field(None, max_length=200)
    members: list[SetMember] = Field(min_length=1, max_length=5000)


class VariableDef(ApiModel):
    """One decision variable, or a family indexed by one or two sets (``x[i]``, ``x[i,j]``)."""
    name: Name
    label: str | None = Field(None, max_length=200)
    kind: Literal["continuous", "integer", "binary"] = "continuous"
    lower: Number | None = Field(0.0, description="Lower bound; null = unbounded below")
    upper: Number | None = Field(None, description="Upper bound; null = unbounded above")
    index_sets: list[Name] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def _bounds(self) -> VariableDef:
        if self.kind == "binary":
            lo = 0.0 if self.lower is None else self.lower
            hi = 1.0 if self.upper is None else self.upper
            if lo < 0 or hi > 1:
                raise ValueError(f"binary variable '{self.name}' must have bounds within [0, 1]")
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError(f"variable '{self.name}': lower bound {self.lower} exceeds upper bound {self.upper}")
        if self.kind == "integer" and self.lower is not None and self.upper is not None \
                and math.ceil(self.lower) > math.floor(self.upper):
            raise ValueError(f"integer variable '{self.name}' has no integer value within its bounds")
        return self


class Term(ApiModel):
    var: Ref
    coef: Number


class ConstraintDef(ApiModel):
    """A linear constraint ``sum(coef * var) <sense> rhs``.

    Hard constraints must hold. Soft constraints may be violated at a penalty: ``per_unit`` costs
    ``weight`` per unit of violation (elastic slack); ``per_violation`` costs ``weight`` once when the
    constraint is violated at all (needs finite bounds on its variables)."""
    name: Ref
    label: str | None = Field(None, max_length=300)
    group: str | None = Field(None, max_length=80, description="Display grouping, for example 'capacity'")
    terms: list[Term] = Field(min_length=1, max_length=200_000)
    sense: Literal["le", "ge", "eq"]
    rhs: Number
    kind: Literal["hard", "soft"] = "hard"
    weight: Annotated[float, Field(allow_inf_nan=False, ge=0, le=1e9)] = 1.0
    penalty: Literal["per_unit", "per_violation"] = "per_unit"


class AllDifferentDef(ApiModel):
    """Constraint-satisfaction constraint: the listed integer variables take pairwise different values.
    Solved by CP-SAT, or by HiGHS through an exact binary linearization (finite integer bounds only)."""
    name: Name
    vars: list[Ref] = Field(min_length=2, max_length=2000)


class ObjectiveDef(ApiModel):
    name: Name
    label: str | None = Field(None, max_length=300)
    sense: Literal["minimize", "maximize"] = "minimize"
    terms: list[Term] = Field(default_factory=list, max_length=200_000)
    constant: Number = 0.0
    weight: Annotated[float, Field(allow_inf_nan=False, gt=0, le=1e9)] = 1.0
    priority: int = Field(0, ge=0, le=100, description="Lexicographic level: 0 is optimised first")


class OptimizationModel(ApiModel):
    name: str = Field("Model", min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    sets: list[IndexSet] = Field(default_factory=list, max_length=50)
    variables: list[VariableDef] = Field(min_length=1, max_length=10_000)
    constraints: list[ConstraintDef] = Field(default_factory=list, max_length=MAX_CONSTRAINTS)
    all_different: list[AllDifferentDef] = Field(default_factory=list, max_length=500)
    objectives: list[ObjectiveDef] = Field(default_factory=list, max_length=20,
                                           description="Empty = constraint satisfaction (find any feasible point)")
    multi_objective: Literal["weighted_sum", "lexicographic"] = "weighted_sum"
    lexicographic_tolerance: Annotated[float, Field(allow_inf_nan=False, ge=0, le=1)] = Field(
        0.0, description="Relative degradation allowed for a higher-priority level when fixing it (0 = exact)")
    penalty_priority: int | None = Field(None, ge=0, le=100, description=(
        "Lexicographic: the level at which the soft-constraint penalty is minimised (null = the first level)"))

    def expanded_variable_names(self) -> list[str]:
        sets = {s.name: [m.id for m in s.members] for s in self.sets}
        out: list[str] = []
        for v in self.variables:
            if not v.index_sets:
                out.append(v.name)
            elif len(v.index_sets) == 1:
                out.extend(f"{v.name}[{a}]" for a in sets.get(v.index_sets[0], []))
            else:
                out.extend(f"{v.name}[{a},{b}]" for a in sets.get(v.index_sets[0], [])
                           for b in sets.get(v.index_sets[1], []))
        return out

    @model_validator(mode="after")
    def _references(self) -> OptimizationModel:
        errors: list[str] = []

        def dup(label: str, names: list[str]) -> None:
            seen: set[str] = set()
            d = sorted({n for n in names if n in seen or seen.add(n)})  # type: ignore[func-returns-value]
            if d:
                errors.append(f"duplicate {label} name(s): {', '.join(d[:10])}")

        dup("set", [s.name for s in self.sets])
        for s in self.sets:
            dup(f"member of set '{s.name}'", [m.id for m in s.members])
        dup("variable", [v.name for v in self.variables])
        dup("constraint", [c.name for c in self.constraints])
        dup("objective", [o.name for o in self.objectives])
        dup("all-different", [a.name for a in self.all_different])
        set_names = {s.name for s in self.sets}
        for v in self.variables:
            for s in v.index_sets:
                if s not in set_names:
                    errors.append(f"variable '{v.name}': unknown index set '{s}'")
        if errors:
            raise ValueError("; ".join(errors[:20]))
        names = self.expanded_variable_names()
        if len(names) > MAX_EXPANDED_VARIABLES:
            raise ValueError(f"the model expands to {len(names)} variables (limit {MAX_EXPANDED_VARIABLES})")
        known = set(names)
        if len(known) != len(names):
            errors.append("expanded variable names collide")
        kinds: dict[str, str] = {}
        families = {v.name: v for v in self.variables}
        for n in names:
            kinds[n] = families[n.split("[", 1)[0]].kind
        total_terms = 0
        for c in self.constraints:
            total_terms += len(c.terms)
            unknown = [t.var for t in c.terms if t.var not in known]
            if unknown:
                errors.append(f"constraint '{c.name}': unknown variable(s) {', '.join(unknown[:5])}")
            if len({t.var for t in c.terms}) != len(c.terms):
                errors.append(f"constraint '{c.name}': a variable appears more than once")
        for o in self.objectives:
            total_terms += len(o.terms)
            unknown = [t.var for t in o.terms if t.var not in known]
            if unknown:
                errors.append(f"objective '{o.name}': unknown variable(s) {', '.join(unknown[:5])}")
            if len({t.var for t in o.terms}) != len(o.terms):
                errors.append(f"objective '{o.name}': a variable appears more than once")
        for a in self.all_different:
            for r in a.vars:
                if r not in known:
                    errors.append(f"all-different '{a.name}': unknown variable '{r}'")
                elif kinds[r] == "continuous":
                    errors.append(f"all-different '{a.name}': '{r}' is continuous (integer variables only)")
        if total_terms > MAX_TERMS:
            errors.append(f"the model has {total_terms} terms (limit {MAX_TERMS})")
        if self.penalty_priority is not None and self.multi_objective != "lexicographic":
            errors.append("penalty_priority applies only to lexicographic models")
        if errors:
            raise ValueError("; ".join(errors[:20]))
        return self


# ---------------------------------------------------------------- solve request
class SolverSettings(ApiModel):
    backend: Literal["auto", "cp_sat", "glop", "pdlp", "scip", "cbc", "highs"] = Field(
        "auto", description=("auto: GLOP for LP, CP-SAT for bounded integral integer models, SCIP for other MIPs; "
                             "HiGHS (SciPy) for LP and MIP when OR-Tools is unavailable"))
    time_limit_seconds: Annotated[float, Field(allow_inf_nan=False, ge=0.1, le=600)] = 10.0
    deterministic: bool = Field(True, description=(
        "CP-SAT: one worker, fixed seed and a deterministic-time budget (the wall clock is only a 3x safety net)"))
    random_seed: int = Field(0, ge=0, le=2_147_483_647)
    workers: int = Field(1, ge=1, le=8, description="CP-SAT search workers; more than one is not reproducible")
    relative_gap: Annotated[float, Field(allow_inf_nan=False, ge=0, le=1)] = Field(
        0.0, description="Stop when the proven relative gap is at most this (0 = prove optimality)")
    mode: Literal["optimize", "first_feasible"] = Field(
        "optimize", description="first_feasible: stop at the first feasible solution (labelled heuristic)")


class ParametricStudy(ApiModel):
    """Re-solve the model for each value of one parameter."""
    target: Literal["rhs", "objective_coef", "lower_bound", "upper_bound"]
    constraint: Ref | None = Field(None, description="For target 'rhs'")
    objective: Name | None = Field(None, description="For target 'objective_coef'")
    var: Ref | None = Field(None, description="For 'objective_coef', 'lower_bound' and 'upper_bound'")
    values: list[Number] = Field(min_length=1, max_length=25)

    @model_validator(mode="after")
    def _target(self) -> ParametricStudy:
        if self.target == "rhs" and not self.constraint:
            raise ValueError("a 'rhs' study needs a constraint")
        if self.target == "objective_coef" and not (self.objective and self.var):
            raise ValueError("an 'objective_coef' study needs an objective and a variable")
        if self.target in ("lower_bound", "upper_bound") and not self.var:
            raise ValueError(f"a '{self.target}' study needs a variable")
        return self


class TradeoffStudy(ApiModel):
    """Trade-off curve between two objectives by the epsilon-constraint method: optimise ``primary`` while
    ``secondary`` is held to evenly spaced limits between its two extreme values."""
    primary: Name
    secondary: Name
    points: int = Field(7, ge=3, le=15, description="Limits on the secondary objective, including both ends")


class TradeoffPoint(ApiModel):
    index: int
    secondary_limit: float | None = Field(description="Limit on the secondary objective (None for the two anchors)")
    status: str
    primary: float | None
    secondary: float | None
    proven_optimal: bool = Field(description="The constrained solve proved optimality; otherwise the point may not lie "
                                              "on the true trade-off curve")
    verified: bool = Field(description="The solution passed the independent constraint check")
    dominated: bool = Field(description="Another verified point is at least as good on both objectives and better on one")


class TradeoffResult(ApiModel):
    primary: str
    secondary: str
    primary_sense: Literal["minimize", "maximize"]
    secondary_sense: Literal["minimize", "maximize"]
    points: list[TradeoffPoint]
    notes: list[str] = Field(default_factory=list)


class AnalysisOptions(ApiModel):
    diagnose_infeasibility: bool = True
    conflict_time_limit_seconds: Annotated[float, Field(allow_inf_nan=False, ge=0.5, le=120)] = 10.0
    max_conflict_constraints: int = Field(300, ge=1, le=5000, description=(
        "The deletion filter (minimal conflict set) runs only up to this many candidate constraints"))
    sensitivity: bool = Field(True, description="LP duals (shadow prices) and reduced costs, when the solver gives them")
    parametric: list[ParametricStudy] = Field(default_factory=list, max_length=5)
    alternatives: int = Field(0, ge=0, le=20, description="Number of alternative solutions to look for")
    alternative_tolerance: Annotated[float, Field(allow_inf_nan=False, ge=0, le=1)] = Field(
        0.0, description="Relative objective degradation allowed for alternatives (0 = equally good)")
    baseline: dict[Ref, Number] | None = Field(None, description="A solution to evaluate under the same model")
    tradeoff: TradeoffStudy | None = Field(None, description="Trade-off curve between two objectives")

    @model_validator(mode="after")
    def _baseline_size(self) -> AnalysisOptions:
        if self.baseline is not None and len(self.baseline) > MAX_EXPANDED_VARIABLES:
            raise ValueError("the baseline has too many values")
        return self


class OptimizeRequest(ApiModel):
    model: OptimizationModel
    solver: SolverSettings = Field(default_factory=SolverSettings)
    analysis: AnalysisOptions = Field(default_factory=AnalysisOptions)
    model_id: str | None = Field(None, pattern=MODEL_ID_PATTERN, description="Saved model this solve came from")
    model_version: int | None = Field(None, ge=1)


# ---------------------------------------------------------------- results
SolveStatusLiteral = Literal["optimal", "feasible", "infeasible", "unbounded", "unknown"]
QualityLabel = Literal["optimal", "approximate", "feasible", "heuristic", "infeasible", "unbounded", "no_solution"]


class Quality(ApiModel):
    label: QualityLabel
    proven_optimal: bool
    optimality_proven: bool = Field(description="Same as proven_optimal; kept explicit for readers")
    approximate: bool
    heuristic: bool
    time_limited: bool
    feasibility_verified: bool = Field(description="The independent evaluator confirmed every hard constraint")


class ObjectiveValue(ApiModel):
    name: str
    label: str | None
    sense: Literal["minimize", "maximize"]
    weight: float
    priority: int
    value: float | None


class StageReport(ApiModel):
    priority: int
    objectives: list[str]
    includes_penalty: bool
    status: str
    objective: float | None
    best_bound: float | None
    gap: float | None
    seconds: float
    time_limited: bool
    backend: str


class VariableValue(ApiModel):
    name: str
    label: str | None
    kind: str
    value: float | None
    lower: float | None
    upper: float | None
    reduced_cost: float | None = None
    at_bound: Literal["lower", "upper"] | None = None


class ConstraintReport(ApiModel):
    name: str
    label: str | None
    group: str | None
    kind: Literal["hard", "soft"]
    sense: Literal["le", "ge", "eq"]
    rhs: float
    activity: float | None
    slack: float | None = Field(description="rhs - activity for 'le', activity - rhs for 'ge', -|activity - rhs| for 'eq'")
    binding: bool
    violation: float = Field(description="Amount by which the constraint is violated (0 when satisfied)")
    penalty: float = Field(description="Soft constraints: penalty paid; hard: 0")
    dual: float | None = Field(None, description="Shadow price: change of the objective per unit increase of rhs (LP only)")


class Verification(ApiModel):
    feasible: bool
    tolerance: float
    max_hard_violation: float
    bound_violations: list[str]
    integrality_violations: list[str]
    hard_violations: list[str]
    objective_recomputed: float | None
    notes: list[str]


class ElasticEntry(ApiModel):
    name: str
    relaxation: float


class ConflictReport(ApiModel):
    method: str
    constraints: list[str] = Field(description="Hard constraints that conflict (given the variable bounds)")
    minimal: bool = Field(description="True only when a deletion filter proved every member necessary")
    elastic: list[ElasticEntry] = Field(default_factory=list,
                                        description="Smallest total relaxation found per constraint (phase-1 slack)")
    elastic_total: float | None = None
    elastic_status: str | None = None
    notes: list[str] = Field(default_factory=list)


class SensitivityReport(ApiModel):
    available: bool
    reason: str
    convention: str | None = None


class ParametricPoint(ApiModel):
    value: float
    status: str
    label: str
    objective: float | None
    best_bound: float | None


class ParametricResult(ApiModel):
    study: ParametricStudy
    base_value: float | None
    points: list[ParametricPoint]


class ChangedValue(ApiModel):
    var: str
    main: float | None
    alternative: float | None


class AlternativeSolution(ApiModel):
    rank: int
    objective: float | None
    label: str
    changed: list[ChangedValue]
    values: dict[str, float]


class BaselineConstraint(ApiModel):
    name: str
    kind: Literal["hard", "soft"]
    activity: float | None
    violation: float | None
    penalty: float | None


class BaselineEvaluation(ApiModel):
    feasible: bool | None = Field(description="Null when values are missing")
    missing_vars: list[str]
    unknown_vars: list[str]
    bound_violations: list[str]
    integrality_violations: list[str]
    constraints: list[BaselineConstraint]
    hard_violation_count: int | None
    soft_penalty: float | None
    objectives: list[ObjectiveValue]
    combined_objective: float | None
    optimized_combined_objective: float | None
    improvement: float | None = Field(description="Optimized minus baseline in the improving direction (>0 = better)")
    changed_vars: int | None


class ModelSummary(ApiModel):
    variables: int
    continuous: int
    integer: int
    binary: int
    hard_constraints: int
    soft_constraints: int
    all_different: int
    objectives: int
    multi_objective: str
    problem_class: Literal["LP", "MIP", "IP", "CSP"]


class Explanation(ApiModel):
    optimized: str
    constraints: str
    solver: str
    proof: str
    limitations: list[str]


class OptimizationResultPayload(ApiModel):
    model_name: str
    model_fingerprint: str
    status: SolveStatusLiteral
    status_explanation: str
    quality: Quality
    objective_sense: Literal["minimize", "maximize"] | None
    objective: float | None = Field(description="Combined objective (first lexicographic level for lexicographic models)")
    best_bound: float | None
    gap: float | None = Field(description="|objective - bound| / |objective|; null when unknown or undefined")
    soft_penalty: float | None
    objectives: list[ObjectiveValue]
    stages: list[StageReport]
    backend: str
    backend_reason: str
    deterministic: bool
    solve_seconds: float
    summary: ModelSummary
    variables: list[VariableValue]
    constraints: list[ConstraintReport]
    verification: Verification | None
    conflict: ConflictReport | None
    sensitivity: SensitivityReport
    parametric: list[ParametricResult]
    alternatives: list[AlternativeSolution]
    alternatives_note: str | None
    tradeoff: TradeoffResult | None = None
    baseline: BaselineEvaluation | None
    explanation: Explanation
    notes: list[str]
    engine_version: str


# ---------------------------------------------------------------- saved models
class OptimizationChange(ApiModel):
    """One edit of a saved model, used by reviewer scenarios (optimization_scenario).

    ``set_rhs`` / ``remove_constraint``: a constraint by name. ``set_lower_bound`` / ``set_upper_bound``: a variable
    definition by name (all its members). ``set_objective_coef``: the coefficient of one (expanded) variable in one
    objective (added if absent)."""
    kind: Literal["set_rhs", "remove_constraint", "set_lower_bound", "set_upper_bound", "set_objective_coef"]
    constraint: Ref | None = None
    variable: Name | None = None
    objective: Name | None = None
    var: Ref | None = None
    value: Number | None = Field(None, description="New value; null on a bound means unbounded")

    @model_validator(mode="after")
    def _fields(self) -> OptimizationChange:
        need = {"set_rhs": ("constraint", "value"), "remove_constraint": ("constraint",),
                "set_lower_bound": ("variable",), "set_upper_bound": ("variable",),
                "set_objective_coef": ("objective", "var", "value")}[self.kind]
        missing = [f for f in need if getattr(self, f) is None]
        if missing:
            raise ValueError(f"{self.kind} needs {', '.join(missing)}")
        return self


class OptimizationModelBody(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    model: OptimizationModel
    source: str | None = Field(None, max_length=500, description="Template and inputs that built the model, if any")


class SavedOptimizationModel(OptimizationModelBody):
    id: str = Field(pattern=MODEL_ID_PATTERN)
    project_id: str
    version: int
    created_at: datetime
    updated_at: datetime


class SavedOptimizationModelSummary(ApiModel):
    id: str
    name: str
    version: int
    updated_at: datetime
    variables: int
    constraints: int
    objectives: int


# ---------------------------------------------------------------- templates
class ColumnTableRef(ApiModel):
    file_id: str = Field(min_length=1, max_length=100)
    table_id: str = Field(min_length=1, max_length=1024)


class AssignmentTemplate(ApiModel):
    """Rows of a cost table are agents, the chosen numeric columns are tasks. A blank or non-numeric cost
    means the pair is not allowed (never cost 0)."""
    template: Literal["assignment"] = "assignment"
    table: ColumnTableRef
    row_label_column: str | None = Field(None, max_length=255)
    cost_columns: list[str] = Field(default_factory=list, max_length=500, description="Empty = every numeric column")
    sense: Literal["minimize", "maximize"] = "minimize"
    tasks_per_row: int = Field(1, ge=1, le=1000, description="Maximum tasks per agent")
    row_coverage: Literal["exactly", "at_most"] = "at_most"
    column_coverage: Literal["exactly", "at_most"] = "exactly"


class AllocationTemplate(ApiModel):
    """Allocate resource capacity to demands at minimum cost; unmet demand is a soft constraint (or hard)."""
    template: Literal["allocation"] = "allocation"
    demand_table: ColumnTableRef
    demand_id_column: str = Field(min_length=1, max_length=255)
    demand_amount_column: str = Field(min_length=1, max_length=255)
    demand_penalty_column: str | None = Field(None, max_length=255, description="Penalty per unmet unit (per demand)")
    capacity_table: ColumnTableRef
    resource_id_column: str = Field(min_length=1, max_length=255)
    capacity_column: str = Field(min_length=1, max_length=255)
    unit_cost_column: str | None = Field(None, max_length=255, description="Cost per allocated unit (per resource)")
    expansion_cost_column: str | None = Field(None, max_length=255, description=(
        "Cost per unit of extra capacity; when given, capacity may be expanded (capacity planning)"))
    fixed_cost_column: str | None = Field(None, max_length=255, description=(
        "Fixed cost of using a resource at all (capacity planning with open/close decisions); a blank value means "
        "the resource is already available, without an activation decision"))
    max_open_resources: int | None = Field(None, ge=1, le=2000, description=(
        "With fixed costs: at most this many resources with an activation decision may be used"))
    unmet_demand: Literal["soft", "hard"] = "soft"
    default_unmet_penalty: Annotated[float, Field(allow_inf_nan=False, ge=0, le=1e9)] = 1000.0
    integer_allocation: bool = False


class WorkerSpec(ApiModel):
    id: Member
    label: str | None = Field(None, max_length=200)
    capacity: Annotated[float, Field(allow_inf_nan=False, gt=0, le=1e9)]


class WorkloadTemplate(ApiModel):
    """Assign every task (rows of a table, with an effort column) to one worker, balancing load relative to
    capacity: first minimise the largest load/capacity ratio, then the total deviation from each worker's
    capacity-proportional share."""
    template: Literal["workload"] = "workload"
    table: ColumnTableRef
    task_id_column: str | None = Field(None, max_length=255)
    effort_column: str = Field(min_length=1, max_length=255)
    workers: list[WorkerSpec] = Field(min_length=2, max_length=200)
    enforce_capacity: bool = True


class ScheduleCapacityTemplate(ApiModel):
    """Minimum headcount per shift that covers a scheduling model's demand with weekly work patterns."""
    template: Literal["schedule_capacity"] = "schedule_capacity"
    schedule_model_id: str = Field(min_length=1, max_length=100)
    work_days_per_week: int | None = Field(None, ge=1, le=7, description=(
        "Days each person works per week; null = 5, capped by the model's max consecutive days rule"))
    cost: Literal["headcount", "weighted_hours"] = "headcount"


class SelectionTemplate(ApiModel):
    """Choose rows of a table (0/1 each) to maximise a value column subject to column budgets, and to the
    project's Rule Builder rules bound to the same table where they can be mapped exactly."""
    template: Literal["selection"] = "selection"
    table: ColumnTableRef
    row_label_column: str | None = Field(None, max_length=255)
    value_column: str = Field(min_length=1, max_length=255)
    budgets: list[tuple[str, Number]] = Field(default_factory=list, max_length=20,
                                              description="(column, limit): sum of the column over chosen rows <= limit")
    min_selected: int | None = Field(None, ge=0)
    max_selected: int | None = Field(None, ge=0)
    use_rules: bool = True
    rule_ids: list[str] = Field(default_factory=list, max_length=200, description="Empty = every enabled rule on the table")


TemplateRequest = Annotated[AssignmentTemplate | AllocationTemplate | WorkloadTemplate | ScheduleCapacityTemplate
                            | SelectionTemplate, Field(discriminator="template")]


class RuleMapping(ApiModel):
    rule_id: str
    rule_name: str
    mapped: bool
    reason: str
    constraints: list[str] = Field(default_factory=list)


class TemplateResult(ApiModel):
    model: OptimizationModel
    source: str
    notes: list[str]
    rule_mappings: list[RuleMapping] = Field(default_factory=list)
    inputs: list[dict[str, str]] = Field(default_factory=list, description="Input references with fingerprints")


class ExampleModel(ApiModel):
    id: str
    title: str
    description: str
    known_optimum: float | None
    model: OptimizationModel
