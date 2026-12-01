"""Change-impact analysis for a scheduling model (offline, deterministic, no solve).

Given a model and a list of proposed changes (the same change kinds a scenario uses: add or remove
an employee, an absence, a working-time change, a demand change) the analysis compares the model
before and after the change on:

* **group composition**: team sizes and qualification holders, and shifts whose required
  qualification is left with no reserve or no holder;
* **staffing capacity**: required shifts against the capacity the staff can give, cells with no
  slack and cells that cannot be covered;
* **rotation frequency**: how often each person would work weekends / tagged shifts / each shift,
  *derived from minimum demand and eligibility* (not from a solved schedule);
* **fairness**: each person's capacity share and the target workload derived from demand; with a
  solved run of the same model, each person's deviation when the same workload is re-shared;
* **workbook formulas**: for a model imported from a workbook grid, the formulas that read the
  person block, and what an added or removed person line means for them.

Every number says what it is based on (``basis``). The analysis never claims what a solver would
do after the change; a scenario solve answers that.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.models.common import ApiModel
from app.models.scheduling import RiskItem, ScenarioChange

Basis = Literal["model", "derived_from_demand", "solved_run", "workbook"]


class ScheduleImpactRequest(ApiModel):
    changes: list[ScenarioChange] = Field(min_length=1, max_length=100)
    run_id: str | None = Field(None, description="A solved run of this model: adds per-person deviations under the "
                                                 "re-shared workload. Ignored (with a note) when the run was solved "
                                                 "from a different problem")
    include_workbook: bool = Field(True, description="Analyse the source workbook's formulas (imported models only)")


class TeamCount(ApiModel):
    team: str | None
    before: int
    after: int


class QualificationCoverage(ApiModel):
    qualification: str
    shifts: list[str] = Field(description="Shift ids that require it")
    peak_daily_need: int = Field(description="Most people with this qualification required on one day")
    holders_before: int
    holders_after: int
    status_before: Literal["ok", "no_reserve", "none", "unused"]
    status_after: Literal["ok", "no_reserve", "none", "unused"]
    teams_after: dict[str, int] = Field(description="Holders per team after the change ('' = no team)")


class CompositionImpact(ApiModel):
    employees_before: int
    employees_after: int
    teams: list[TeamCount]
    qualifications: list[QualificationCoverage]
    changed_qualifications: list[str] = Field(description="Qualifications whose holder count or status changes")


class ShiftCapacity(ApiModel):
    shift_id: str
    required_before: int
    required_after: int
    eligible_person_days_before: int = Field(description="Sum over operated days of available, qualified people")
    eligible_person_days_after: int
    tight_cells_before: int
    tight_cells_after: int
    impossible_cells_before: int
    impossible_cells_after: int


class CapacityImpact(ApiModel):
    basis: Basis = "model"
    required_shifts_before: int
    required_shifts_after: int
    capacity_before: int = Field(description="Most shifts the staff can work (availability, shift and "
                                             "consecutive-day limits); an upper bound, not a schedule")
    capacity_after: int
    available_person_days_before: int
    available_person_days_after: int
    utilisation_before: float | None = Field(description="required / capacity")
    utilisation_after: float | None
    tight_cells_before: int
    tight_cells_after: int
    impossible_cells_before: int
    impossible_cells_after: int
    daily_capacity_conflicts_before: int
    daily_capacity_conflicts_after: int
    shifts: list[ShiftCapacity]


class RotationItem(ApiModel):
    key: str = Field(description="'weekend', 'tag:<tag>' or 'shift:<id>'")
    label: str
    slots_before: int = Field(description="Required assignments over the horizon (minimum demand)")
    slots_after: int
    eligible_people_before: int
    eligible_people_after: int
    eligible_fte_before: float
    eligible_fte_after: float
    per_fte_per_4_weeks_before: float | None = Field(description="Average such shifts per full-time person per 4 "
                                                                 "weeks")
    per_fte_per_4_weeks_after: float | None
    interval_weeks_before: float | None = Field(description="On average one such shift every N weeks per full-time "
                                                            "person")
    interval_weeks_after: float | None


class RotationImpact(ApiModel):
    basis: Basis = "derived_from_demand"
    explanation: str
    items: list[RotationItem]


class PersonFairness(ApiModel):
    employee_id: str
    status: Literal["unchanged", "changed", "added", "removed"]
    fte_before: float | None
    fte_after: float | None
    share_before: float | None = Field(description="Capacity share (FTE x available days / total)")
    share_after: float | None
    demand_target_before: float | None = Field(description="Weighted hours: demand workload x capacity share")
    demand_target_after: float | None
    run_load: float | None = Field(None, description="Weighted load in the solved run (plus counted history)")
    run_deviation_before: float | None = None
    run_deviation_after: float | None = Field(None, description="Same load measured against the re-shared target")


class FairnessImpact(ApiModel):
    basis: list[Basis]
    demand_workload_before: float = Field(description="Weighted hours of minimum demand over the horizon")
    demand_workload_after: float
    target_per_fte_before: float | None = Field(description="Demand target of a full-time person available every day")
    target_per_fte_after: float | None
    run_id: str | None
    run_note: str | None
    largest_shift_in_target: float | None = Field(description="Largest |target change| of a person present before "
                                                              "and after")
    persons: list[PersonFairness]


class FormulaDependent(ApiModel):
    kind: Literal["range_ends_at_last_person", "range_extends_past_block", "partial_block", "whole_lines",
                  "per_person_family", "specific_person", "indirect"]
    sheet: str
    formula_cells: int
    families: int = Field(description="Distinct relative formula forms among them")
    person_lines_read: int = Field(description="Person lines of the grid these formulas read")
    example_cell: str
    example_formula: str
    counts_people: bool = Field(False, description="Uses COUNT/COUNTA/COUNTIF(S)/ROWS/COLUMNS on the block")
    level: int = Field(1, description="1 = reads the person block; 2+ = reads formulas of the previous level")
    affects: list[Literal["add_employee", "remove_employee", "absence"]]
    explanation: str


class WorkbookImpact(ApiModel):
    basis: Basis = "workbook"
    status: Literal["analysed", "not_available", "skipped"]
    reason: str | None = None
    file_id: str | None = None
    file_name: str | None = None
    sha256: str | None = None
    sheet: str | None = None
    layout: str | None = None
    person_block: str | None = Field(None, description="Range of the person lines (with the day span)")
    person_lines: int = 0
    last_person_line: int | None = Field(None, description="Row (people as rows) or column number of the last person")
    formulas_scanned: int = 0
    dependents: list[FormulaDependent] = Field(default_factory=list)
    removed_lines: dict[str, int] = Field(default_factory=dict, description="Removed employee id -> person line")
    reads_of_removed_lines: int = Field(0, description="Formula cells reading a removed person's line")
    seconds: float = 0
    notes: list[str] = Field(default_factory=list)


class ScheduleImpactReport(ApiModel):
    model_name: str
    changes: list[ScenarioChange]
    applied_warnings: list[str] = Field(description="Changes that could not be applied, and why")
    composition: CompositionImpact
    capacity: CapacityImpact
    rotation: RotationImpact
    fairness: FairnessImpact
    workbook: WorkbookImpact
    risks: list[RiskItem] = Field(description="Consequences worth acting on, with fixed thresholds")
    summary: list[str]


class ScheduleImpactRecord(ApiModel):
    impact_id: str = Field(description="'SCI-<yyyymmdd>-<8 hex>'")
    project_id: str
    model_id: str
    created_at: datetime
    problem_fingerprint: str
    request: ScheduleImpactRequest
    report: ScheduleImpactReport
