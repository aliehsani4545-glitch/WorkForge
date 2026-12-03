"""Model Studio contracts (engine 12, ``model_studio``): reusable multi-engine analytical workflows.

A workflow is an ordered list of steps. Each step calls one operation of an existing engine (Data
Intelligence, Rule Engine, Statistics, Simulation, Optimization, Graph, Scheduling, Workbook X-Ray) with
parameters validated against that engine's own request model. Steps may consume earlier steps' outputs
through *bindings*, so a workflow is a DAG by construction (a step can only reference steps before it).

* **Workflow parameters** (file, table, column, number, ...) are bound into step fields, so one workflow can be
  re-run on another file.
* **Bindings** write a value into a field of the step's request (``target`` is a dotted path such as
  ``variables`` or ``definition.variables.0.distribution.mean``). Sources: a workflow parameter, a named
  output of an earlier step (``result_id``, ``run_id``, ``clean_numeric_columns``, ...), or a metric of an
  earlier step's result in the results index.
* **Runs** are jobs. Every step's result is stored by the engine that produced it (results index for
  Statistics, Simulation, Optimization and Graph; the engine's own records for Data Intelligence, Rules,
  Scheduling and X-Ray). The run itself is stored as an ``AnalysisResult`` (module ``model_studio``, kind
  ``workflow_run``) whose provenance lists every step output, the workflow version and the bound parameters.

Nothing a workflow contains is ever executed as code: parameters are structured data validated by Pydantic.
Patterns are anchored (Pydantic applies ``pattern`` as a search).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Union

from pydantic import Field

from app.models.common import ApiModel, ErrorBody

WORKFLOW_ID_PATTERN = r"^wfl_[0-9a-f]{16}$"
WORKFLOW_RUN_ID_PATTERN = r"^wrn_[0-9a-f]{16}$"
IDENT_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
TARGET_PATTERN = r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+){0,15}$"
MAX_STEPS = 20
MAX_PARAMETERS = 20

Ident = Annotated[str, Field(pattern=IDENT_PATTERN)]


class ParameterType(StrEnum):
    file = "file"          # a project file id (pfl_...)
    table = "table"        # a table id inside a file ("data" for CSV, a sheet name, ...)
    column = "column"      # one column name
    columns = "columns"    # a list of column names
    number = "number"
    integer = "integer"
    string = "string"
    boolean = "boolean"


class WorkflowParameter(ApiModel):
    name: Ident
    label: str = Field("", max_length=200)
    type: ParameterType
    default: Any | None = Field(None, description="Used when a run does not set the parameter; null = required")
    description: str = Field("", max_length=1000)


class ParameterBinding(ApiModel):
    source: Literal["parameter"] = "parameter"
    target: str = Field(pattern=TARGET_PATTERN, description="Dotted path of the field in the step's parameters")
    parameter: Ident


class StepOutputBinding(ApiModel):
    source: Literal["step_output"] = "step_output"
    target: str = Field(pattern=TARGET_PATTERN)
    step: Ident = Field(description="Id of an earlier step")
    output: Ident = Field(description="A named output of that step's operation (see the operation catalogue)")


class StepMetricBinding(ApiModel):
    """A metric value of an earlier step's result in the results index. ``${name}`` in ``metric_key`` is replaced
    by the value of workflow parameter ``name`` in metric-key form (the Statistics Lab column key)."""
    source: Literal["step_metric"] = "step_metric"
    target: str = Field(pattern=TARGET_PATTERN)
    step: Ident
    metric_key: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:\-${}]+$")


Binding = Annotated[Union[ParameterBinding, StepOutputBinding, StepMetricBinding], Field(discriminator="source")]


class WorkflowStep(ApiModel):
    id: Ident
    title: str = Field("", max_length=200)
    operation: str = Field(pattern=r"^[a-z_]+\.[a-z_]+$", description="Operation id from the catalogue")
    params: dict[str, Any] = Field(default_factory=dict, description="The operation's request (its engine's model)")
    bindings: list[Binding] = Field(default_factory=list, max_length=50)
    after: list[Ident] = Field(default_factory=list, max_length=MAX_STEPS,
                               description="Extra ordering dependencies on earlier steps (besides bindings)")


class WorkflowBody(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    parameters: list[WorkflowParameter] = Field(default_factory=list, max_length=MAX_PARAMETERS)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=MAX_STEPS)


class Workflow(WorkflowBody):
    id: str = Field(pattern=WORKFLOW_ID_PATTERN)
    project_id: str
    version: int = Field(ge=1, description="Incremented on every update")
    template_id: str | None = Field(None, description="Built-in template this workflow was created from")
    created_at: datetime
    updated_at: datetime


class WorkflowSummary(ApiModel):
    id: str
    name: str
    description: str
    version: int
    step_count: int
    template_id: str | None
    updated_at: datetime
    last_run_status: str | None = None
    last_run_at: datetime | None = None


class WorkflowDeleted(ApiModel):
    deleted: bool = True


# ---------------------------------------------------------------- validation
class ValidationIssue(ApiModel):
    step_id: str | None = Field(None, description="null = a workflow-level issue")
    field: str | None = Field(None, description="Dotted path inside the step's parameters, when known")
    code: str
    message: str


class WorkflowValidation(ApiModel):
    valid: bool
    issues: list[ValidationIssue] = Field(description="Errors; a workflow with any issue cannot be saved or run")
    notes: list[ValidationIssue] = Field(default_factory=list,
                                         description="Not errors: what can only be checked when the workflow runs")


# ---------------------------------------------------------------- catalogue
class OperationOutput(ApiModel):
    name: str
    kind: Literal["result_id", "record_id", "columns", "value"]
    description: str


class OperationInfo(ApiModel):
    id: str
    module: str = Field(description="Engine id (registry)")
    label: str
    description: str
    record_kind: Literal["result", "quality_record", "rule_run", "schedule_run", "xray_record"] = Field(
        description="Where the step's result is stored: 'result' = the results index, otherwise the engine's own "
                    "records (linked from the run)")
    outputs: list[OperationOutput]
    params_schema: dict[str, Any] = Field(description="JSON Schema of the operation's request")
    default_params: dict[str, Any]


class TemplateInfo(ApiModel):
    id: str
    name: str
    description: str
    data_flow: list[str] = Field(description="How data moves between the steps, in plain words")
    workflow: WorkflowBody


class FromTemplateRequest(ApiModel):
    template_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str | None = Field(None, min_length=1, max_length=200)


# ---------------------------------------------------------------- runs
class RunStatus(StrEnum):
    running = "running"
    completed = "completed"    # every step produced a result whose own status is completed
    partial = "partial"        # some steps failed or were skipped, or a step's result is not fully computed
    failed = "failed"          # no step produced a result
    cancelled = "cancelled"


class StepStatus(StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"    # the engine produced and stored a result (its own status is in result_status)
    failed = "failed"
    skipped = "skipped"        # not run because a step it depends on did not succeed
    cancelled = "cancelled"


class StepOutputRef(ApiModel):
    kind: Literal["result", "quality_record", "rule_run", "schedule_run", "xray_record"]
    ref: str


class StepRun(ApiModel):
    step_id: str
    title: str
    operation: str
    module: str
    status: StepStatus
    depends_on: list[str] = Field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    record: StepOutputRef | None = Field(None, description="The stored result of the step")
    result_status: str | None = Field(None, description="Status reported by the engine for its result")
    summary: str | None = None
    figures: dict[str, float | int | str | bool | None] = Field(
        default_factory=dict, description="Key figures of a step whose engine stores its own records")
    outputs: dict[str, Any] = Field(default_factory=dict, description="Named outputs available to later steps")
    resolved_params: dict[str, Any] | None = Field(None, description="The request actually sent to the engine")
    error: ErrorBody | None = None


class WorkflowRunRequest(ApiModel):
    parameters: dict[str, Any] = Field(default_factory=dict, description="Workflow parameter values for this run")
    expected_version: int | None = Field(None, ge=1, description="Refuse to run when the workflow has changed")


class WorkflowRun(ApiModel):
    id: str = Field(pattern=WORKFLOW_RUN_ID_PATTERN)
    project_id: str
    workflow_id: str
    workflow_version: int
    workflow_name: str
    job_id: str | None
    status: RunStatus
    status_explanation: str | None = None
    parameters: dict[str, Any] = Field(description="Bound parameter values (defaults applied)")
    definition: WorkflowBody = Field(description="Snapshot of the workflow version that ran")
    steps: list[StepRun]
    result_id: str | None = Field(None, description="The run's AnalysisResult (module model_studio, kind workflow_run)")
    created_at: datetime
    finished_at: datetime | None = None


class WorkflowRunSummary(ApiModel):
    id: str
    workflow_id: str
    workflow_version: int
    status: RunStatus
    result_id: str | None
    step_count: int
    steps_succeeded: int
    created_at: datetime
    finished_at: datetime | None
