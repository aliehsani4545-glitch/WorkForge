"""Built-in workflow templates. Each one is a real, runnable data flow between existing engines (every template
runs end to end in ``tests/test_model_studio_api.py``). Creating a workflow from a template copies it; the copy
is then edited like any other workflow."""

from __future__ import annotations

from typing import Any

from app.models.model_studio import TemplateInfo, WorkflowBody


def _p(name: str, type_: str, label: str, default: Any = None, description: str = "") -> dict[str, Any]:
    return {"name": name, "type": type_, "label": label, "default": default, "description": description}


def _bp(target: str, parameter: str) -> dict[str, str]:
    return {"source": "parameter", "target": target, "parameter": parameter}


def _bo(target: str, step: str, output: str) -> dict[str, str]:
    return {"source": "step_output", "target": target, "step": step, "output": output}


def _bm(target: str, step: str, key: str) -> dict[str, str]:
    return {"source": "step_metric", "target": target, "step": step, "metric_key": key}


_FILE_TABLE = [_p("file", "file", "Data file"), _p("table", "table", "Table", "data",
                                                    "Table id inside the file ('data' for CSV, a sheet name for Excel)")]

_RAW: list[dict[str, Any]] = [
    {
        "id": "quality_then_descriptive",
        "name": "Data quality, then descriptive statistics on the clean columns",
        "description": "Profiles a table with Data Intelligence, then describes only the numeric columns that the "
                       "profile did not flag.",
        "data_flow": [
            "Step 1 stores a Data Intelligence quality record for the table.",
            "Its output 'clean_numeric_columns' (numeric, not constant, named by no finding of medium or higher "
            "severity) becomes the variables of step 2.",
            "Step 2 also reads the quality record as context, and is stored in the results index.",
        ],
        "workflow": {
            "name": "Quality-checked descriptive statistics",
            "description": "Data quality profile, then descriptive statistics on the columns it did not flag.",
            "parameters": _FILE_TABLE,
            "steps": [
                {"id": "quality", "title": "Profile data quality", "operation": "data_quality.profile",
                 "params": {}, "bindings": [_bp("file_id", "file"), _bp("table_id", "table")]},
                {"id": "describe", "title": "Describe the clean numeric columns", "operation": "statistics.analyze",
                 "params": {"analysis": "descriptive"},
                 "bindings": [_bp("file_id", "file"), _bp("table_id", "table"),
                              _bo("variables", "quality", "clean_numeric_columns")]},
            ],
        },
    },
    {
        "id": "descriptive_then_monte_carlo",
        "name": "Descriptive statistics, then a Monte Carlo simulation from the observed mean and spread",
        "description": "Describes one numeric column, then simulates it as a normal variable with the observed mean "
                       "and standard deviation and reports the share of runs above a threshold.",
        "data_flow": [
            "Step 1 computes the column's mean and standard deviation (metrics '<column>.mean' and "
            "'<column>.std' in the results index).",
            "Step 2 uses those two metrics as the mean and standard deviation of a normal input variable.",
            "The normal shape is an assumption stated with the result; check it with a distribution analysis.",
        ],
        "workflow": {
            "name": "Monte Carlo from observed statistics",
            "description": "Descriptive statistics of one column feed a seeded Monte Carlo simulation.",
            "parameters": _FILE_TABLE + [
                _p("column", "column", "Numeric column"),
                _p("threshold", "number", "Threshold", None, "Report the share of simulated values above this"),
                _p("runs", "integer", "Monte Carlo runs", 5000),
                _p("seed", "integer", "Random seed", 42),
            ],
            "steps": [
                {"id": "describe", "title": "Describe the column", "operation": "statistics.analyze",
                 "params": {"analysis": "descriptive", "variables": []},
                 "bindings": [_bp("file_id", "file"), _bp("table_id", "table"), _bp("variables.0", "column")]},
                {"id": "simulate", "title": "Simulate with the observed mean and spread", "operation": "simulation.run",
                 "params": {"name": "Monte Carlo from observed statistics", "definition": {
                     "kind": "parametric",
                     "variables": [{"name": "x", "label": "Simulated value",
                                    "distribution": {"kind": "normal", "mean": 0, "sd": 1}}],
                     "outputs": [{"name": "value", "label": "Simulated value", "expression": {"type": "var",
                                                                                               "name": "x"},
                                  "threshold_side": "above"}],
                     "settings": {"mode": "monte_carlo", "runs": 5000, "seed": 42, "sensitivity": False,
                                  "extremes": False},
                     "assumptions": [
                         "The variable is modelled as normal with the mean and standard deviation observed in step 1; "
                         "the data were not tested for normality by this workflow.",
                         "Simulated shares are frequencies under these assumptions, not forecasts."]}},
                 "bindings": [_bm("definition.variables.0.distribution.mean", "describe", "${column}.mean"),
                              _bm("definition.variables.0.distribution.sd", "describe", "${column}.std"),
                              _bp("definition.outputs.0.threshold", "threshold"),
                              _bp("definition.settings.runs", "runs"), _bp("definition.settings.seed", "seed")]},
            ],
        },
    },
    {
        "id": "edge_list_graph",
        "name": "Edge-list graph, then centrality and cycles",
        "description": "Builds a directed graph from a table of relationships, then ranks the most central nodes "
                       "and lists dependency cycles.",
        "data_flow": [
            "Step 1 stores the graph in the results index.",
            "Steps 2 and 3 both analyse that stored graph (its result id is bound to 'graph_result_id'); they do "
            "not depend on each other.",
        ],
        "workflow": {
            "name": "Relationship graph analysis",
            "description": "Graph from an edge list, then centrality and cycles.",
            "parameters": _FILE_TABLE + [_p("source_column", "column", "Source column"),
                                         _p("target_column", "column", "Target column")],
            "steps": [
                {"id": "build", "title": "Build the graph", "operation": "graph.build",
                 "params": {"spec": {"source": "table", "directed": True}},
                 "bindings": [_bp("spec.file_id", "file"), _bp("spec.table_id", "table"),
                              _bp("spec.source_column", "source_column"), _bp("spec.target_column", "target_column")]},
                {"id": "centrality", "title": "Rank central nodes", "operation": "graph.analyze",
                 "params": {"params": {"analysis": "centrality", "top_n": 10}},
                 "bindings": [_bo("graph_result_id", "build", "result_id")]},
                {"id": "cycles", "title": "Find cycles", "operation": "graph.analyze",
                 "params": {"params": {"analysis": "cycles", "max_cycles": 100}},
                 "bindings": [_bo("graph_result_id", "build", "result_id")]},
            ],
        },
    },
    {
        "id": "schedule_then_staffing",
        "name": "Schedule solve, then a staffing absence simulation",
        "description": "Solves a saved Scheduling Lab model, then simulates random absences on the solved schedule "
                       "to measure coverage shortfalls.",
        "data_flow": [
            "Step 1 stores a Scheduling Lab run with the solved schedule.",
            "Its run id becomes the 'run_id' of the staffing simulation in step 2, which is stored in the results "
            "index.",
        ],
        "workflow": {
            "name": "Schedule resilience to absences",
            "description": "Solve a scheduling model, then simulate unplanned absences on the solved schedule.",
            "parameters": [_p("schedule_model", "string", "Scheduling model id", None, "A saved Scheduling Lab model "
                                                                                       "(scm_...)"),
                           _p("absence_rate", "number", "Absence rate", 0.05, "Share of scheduled person-days lost"),
                           _p("runs", "integer", "Simulation runs", 500),
                           _p("seed", "integer", "Random seed", 42)],
            "steps": [
                {"id": "solve", "title": "Solve the schedule", "operation": "scheduling.solve",
                 "params": {"include_scenarios": False,
                            "solver": {"time_limit_seconds": 10, "random_seed": 0, "workers": 1}},
                 "bindings": [_bp("model_id", "schedule_model")]},
                {"id": "absences", "title": "Simulate absences", "operation": "simulation.run",
                 "params": {"name": "Staffing absences", "definition": {
                     "kind": "staffing", "replacement": "reassign_idle",
                     "scenarios": [{"id": "base", "name": "Unplanned absence"}]}},
                 "bindings": [_bo("definition.run_id", "solve", "run_id"),
                              _bp("definition.scenarios.0.absence_rate", "absence_rate"),
                              _bp("definition.runs", "runs"), _bp("definition.seed", "seed")]},
            ],
        },
    },
    {
        "id": "workbook_dependencies",
        "name": "Workbook X-Ray, then the sheet dependency graph and its cycles",
        "description": "Analyses the formulas of a workbook, builds its sheet-level dependency graph and lists "
                       "circular dependencies between sheets.",
        "data_flow": [
            "Step 1 stores a Workbook X-Ray record (formulas are read, never executed).",
            "Step 2 builds the workbook graph from the latest X-Ray of the file, so it runs after step 1 "
            "('after').",
            "Step 3 analyses the stored graph (its result id is bound to 'graph_result_id').",
        ],
        "workflow": {
            "name": "Workbook dependency check",
            "description": "X-Ray, sheet dependency graph and cycles of a workbook.",
            "parameters": [_p("workbook", "file", "Workbook (.xlsx or .xlsm)")],
            "steps": [
                {"id": "xray", "title": "X-Ray the workbook", "operation": "workbook.xray", "params": {},
                 "bindings": [_bp("file_id", "workbook")]},
                {"id": "graph", "title": "Build the sheet graph", "operation": "graph.build",
                 "params": {"spec": {"source": "workbook", "granularity": "sheet"}},
                 "bindings": [_bp("spec.file_id", "workbook")], "after": ["xray"]},
                {"id": "cycles", "title": "Find circular dependencies", "operation": "graph.analyze",
                 "params": {"params": {"analysis": "cycles"}},
                 "bindings": [_bo("graph_result_id", "graph", "result_id")]},
            ],
        },
    },
]

TEMPLATES: dict[str, TemplateInfo] = {
    t["id"]: TemplateInfo(id=t["id"], name=t["name"], description=t["description"], data_flow=t["data_flow"],
                          workflow=WorkflowBody.model_validate(t["workflow"]))
    for t in _RAW
}


def get_template(template_id: str) -> TemplateInfo | None:
    return TEMPLATES.get(template_id)
