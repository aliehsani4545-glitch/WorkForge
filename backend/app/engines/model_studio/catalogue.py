"""The operations a workflow step can call, with their request models and named outputs.

Each operation reuses its engine's own request model where one fits (``StatisticsRequest``,
``SimulationRunRequest``, ``GraphBuildRequest``, ``GraphAnalysisRequest``, ``OptimizeRequest``,
``RuleRunRequest``), and extends it only by the file id an endpoint would take from the URL
(``DataQualityRequest``, ``XRayRequest``). Scheduling solves reference a saved Scheduling Lab model by id, because
a scheduling problem is edited in Scheduling Lab, not in a workflow.

This module is pure: the executors that call the engines' services live in ``app.storage.model_studio_ops``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from app.models.common import ApiModel
from app.models.data_quality import DataQualityRequest
from app.models.graph import GraphAnalysisRequest, GraphBuildRequest
from app.models.optimization import AnalysisOptions, OptimizeRequest, SolverSettings, TemplateRequest
from app.models.rules import RuleRunRequest
from app.models.scheduling import SolverOptions
from app.models.simulation import SimulationRunRequest
from app.models.statistics import FILE_ID_PATTERN, StatisticsRequest
from app.models.xray import XRayRequest

PLACEHOLDER_FILE_ID = "pfl_0000000000000000"
PLACEHOLDER_RESULT_ID = "RES-00000000-000000000000"


class QualityStepParams(DataQualityRequest):
    """``DataQualityRequest`` plus the file it analyses (the endpoint takes it from the URL)."""
    file_id: str = Field(pattern=FILE_ID_PATTERN)


class XRayStepParams(XRayRequest):
    """``XRayRequest`` plus the workbook it analyses."""
    file_id: str = Field(pattern=FILE_ID_PATTERN)


class TemplateSolveParams(ApiModel):
    """Build an Optimization Lab template model from project tables at run time, then solve it."""
    template: TemplateRequest
    solver: SolverSettings = Field(default_factory=SolverSettings)
    analysis: AnalysisOptions = Field(default_factory=AnalysisOptions)


class ScheduleSolveParams(ApiModel):
    """Solve a saved Scheduling Lab model (its current version) with the given solver options."""
    model_id: str = Field(pattern=r"^scm_[0-9a-f]{16}$")
    include_scenarios: bool = Field(True, description="Also solve the model's saved scenarios")
    solver: SolverOptions = Field(default_factory=SolverOptions)
    analyze_resilience: bool = False


@dataclass(frozen=True)
class OutputSpec:
    name: str
    kind: str  # result_id | record_id | columns | value
    description: str
    placeholder: Any  # a type-correct stand-in used to validate bound fields before the workflow runs


@dataclass(frozen=True)
class OperationSpec:
    id: str
    module: str
    label: str
    description: str
    params_model: type[BaseModel]
    record_kind: str  # result | quality_record | rule_run | schedule_run | xray_record
    outputs: tuple[OutputSpec, ...]
    default_params: dict[str, Any] = field(default_factory=dict)

    def output(self, name: str) -> OutputSpec | None:
        return next((o for o in self.outputs if o.name == name), None)


_RESULT_ID = OutputSpec("result_id", "result_id", "Id of the stored result in the results index", PLACEHOLDER_RESULT_ID)

OPERATIONS: dict[str, OperationSpec] = {s.id: s for s in [
    OperationSpec(
        "data_quality.profile", "data_intelligence", "Data quality profile",
        "Profile one table: missing values, duplicates, outliers, category variants (Data Intelligence). Stored "
        "as a Data Intelligence quality record.",
        QualityStepParams, "quality_record",
        (OutputSpec("quality_id", "record_id", "Id of the stored quality record", "dqr_0000000000000000"),
         OutputSpec("columns", "columns", "Every column of the table", ["column_a"]),
         OutputSpec("numeric_columns", "columns", "Columns inferred as integer or float", ["column_a"]),
         OutputSpec("clean_numeric_columns", "columns",
                    "Numeric columns that are not constant and that no finding of medium, high or critical "
                    "severity names (fails the binding when there are none)", ["column_a"])),
        {"file_id": "", "table_id": ""}),
    OperationSpec(
        "statistics.analyze", "statistics", "Statistical analysis",
        "Run one Statistics Lab analysis (descriptive, distribution, correlation, tests, regression, ...) on a "
        "table. Stored in the results index.",
        StatisticsRequest, "result", (_RESULT_ID,),
        {"file_id": "", "table_id": "", "analysis": "descriptive", "variables": []}),
    OperationSpec(
        "simulation.run", "simulation", "Simulation",
        "Run a Simulation Lab model (parametric Monte Carlo, staffing absences or a queue) with its seed. Stored "
        "in the results index.",
        SimulationRunRequest, "result", (_RESULT_ID,),
        {"name": "Simulation", "definition": {
            "kind": "parametric",
            "variables": [{"name": "x", "distribution": {"kind": "normal", "mean": 100, "sd": 10}}],
            "outputs": [{"name": "y", "expression": {"type": "var", "name": "x"}}],
            "settings": {"mode": "monte_carlo", "runs": 2000, "seed": 42, "sensitivity": False, "extremes": False}}}),
    OperationSpec(
        "optimization.solve", "optimization", "Optimization solve",
        "Solve an Optimization Lab model (LP, MIP or CP) with an independent feasibility check. Stored in the "
        "results index.",
        OptimizeRequest, "result", (_RESULT_ID,),
        {"model": {"name": "Model", "variables": [], "constraints": [], "objectives": []}}),
    OperationSpec(
        "optimization.solve_template", "optimization", "Optimization template solve",
        "Build an Optimization Lab template (assignment, allocation, workload, schedule capacity, selection) "
        "from project tables when the step runs, then solve it. Stored in the results index.",
        TemplateSolveParams, "result", (_RESULT_ID,),
        {"template": {"template": "workload", "table": {"file_id": "", "table_id": ""}, "effort_column": ""}}),
    OperationSpec(
        "graph.build", "graph_intelligence", "Graph build",
        "Build a graph from an edge-list table, a workbook (after an X-Ray) or a scheduling model. Stored in the "
        "results index.",
        GraphBuildRequest, "result", (OutputSpec("result_id", "result_id", "Id of the stored graph (for graph "
                                                                            "analyses)", PLACEHOLDER_RESULT_ID),),
        {"spec": {"source": "table", "file_id": "", "table_id": "", "source_column": "", "target_column": ""}}),
    OperationSpec(
        "graph.analyze", "graph_intelligence", "Graph analysis",
        "Analyse a stored graph: components, paths, centrality, cycles, communities, dependencies or the longest "
        "chain. Stored in the results index.",
        GraphAnalysisRequest, "result", (_RESULT_ID,),
        {"graph_result_id": "", "params": {"analysis": "components"}}),
    OperationSpec(
        "rules.run", "rule_engine", "Rule check",
        "Evaluate the project's saved validation rules (all enabled rules, or the listed ones). Stored as a Rule "
        "Builder run.",
        RuleRunRequest, "rule_run",
        (OutputSpec("run_id", "record_id", "Id of the stored rule run", "run_0000000000000000"),),
        {"rule_ids": []}),
    OperationSpec(
        "scheduling.solve", "scheduling", "Schedule solve",
        "Solve a saved Scheduling Lab model (and its scenarios) with CP-SAT. Stored as a Scheduling Lab run.",
        ScheduleSolveParams, "schedule_run",
        (OutputSpec("run_id", "record_id", "Id of the stored schedule run (for staffing simulations)",
                    "srn_0000000000000000"),),
        {"model_id": "", "include_scenarios": True, "solver": {"time_limit_seconds": 10, "random_seed": 0,
                                                                "workers": 1}}),
    OperationSpec(
        "workbook.xray", "workbook_xray", "Workbook X-Ray",
        "Formula inventory, inconsistencies, broken references and cycles of an .xlsx/.xlsm workbook (formulas "
        "are read, never executed). Stored as a Workbook X-Ray record; workbook graphs use the latest one.",
        XRayStepParams, "xray_record",
        (OutputSpec("xray_id", "record_id", "Id of the stored X-Ray record", "xry_0000000000000000"),),
        {"file_id": ""}),
]}


def get_operation(op_id: str) -> OperationSpec | None:
    return OPERATIONS.get(op_id)
