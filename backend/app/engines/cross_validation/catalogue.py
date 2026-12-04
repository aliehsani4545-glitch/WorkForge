"""WorkForge's verification method catalogue (WRP ``method_descriptor`` entries).

Only methods implemented in :mod:`.methods` are listed as ``available``. Every
``parameters_schema`` is strict (``additionalProperties: false``) and is
validated locally with jsonschema; ``default`` values are applied by the
dispatcher after validation.
"""

from __future__ import annotations

from typing import Any

from app.models.reviews import MethodDescriptor

VERSION = "1.0"

_FILE_ID = {"type": "string", "minLength": 1, "maxLength": 128,
            "description": "Project file id; may be derived from the finding's location (file/source_id/sha256)"}
_TABLE_ID = {"type": "string", "minLength": 1, "maxLength": 255,
             "description": "Table id within the file (e.g. a sheet name or 'data'); may come from location.table"}
_SHEET = {"type": "string", "minLength": 1, "maxLength": 255}
_CELL = {"type": "string", "pattern": "^\\$?[A-Za-z]{1,3}\\$?[0-9]{1,7}$", "maxLength": 32,
         "description": "A1 address, e.g. 'G24'"}
_COLUMN = {"type": "string", "minLength": 1, "maxLength": 255}
_ENTITY = {"type": ["string", "number", "boolean"], "maxLength": 255}
_ENTITIES = {"type": "array", "items": _ENTITY, "maxItems": 10_000,
             "description": "Restrict to these values (compared as text)"}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": required}


CATALOGUE: list[MethodDescriptor] = [
    MethodDescriptor(
        method_id="formula_pattern_comparison", version=VERSION, status="available",
        title="Formula pattern comparison",
        description=(
            "Tests whether the formula at a cell differs from the majority pattern of the contiguous formula cells "
            "in its column and row, using the latest stored Workbook X-Ray (static analysis of formula text; "
            "nothing is recalculated). CONFIRMED when the X-Ray inconsistency rule flags the cell "
            "(min_neighbors, strict majority); CONTRADICTED when the cell's form is the strict majority of every "
            "run of at least 3 formula cells it belongs to."),
        applicable_categories=["formula_anomaly", "structural_weakness", "calculation_error",
                               "logical_inconsistency"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "sheet": _SHEET, "cell": _CELL,
            "min_neighbors": {"type": "integer", "minimum": 1, "maximum": 100, "default": 2},
        }, ["file_id", "sheet", "cell"])),
    MethodDescriptor(
        method_id="workload_distribution", version=VERSION, status="available",
        title="Workload distribution",
        description=(
            "Aggregates a value column per entity (sum, count of non-null values, or mean) and computes the "
            "number of entities, mean, median, sample standard deviation (ddof=1), coefficient of variation, "
            "min/max entity with their ratio, and the Gini coefficient. 'Uneven' is decided only against "
            "thresholds given as parameters; without one the statistics are reported for human review."),
        applicable_categories=["workload_distribution", "risk", "improvement"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "table_id": _TABLE_ID, "entity_column": _COLUMN, "value_column": _COLUMN,
            "aggregate": {"enum": ["sum", "count", "mean"], "default": "sum"},
            "cv_threshold": {"type": "number", "exclusiveMinimum": 0},
            "max_to_min_ratio_threshold": {"type": "number", "exclusiveMinimum": 1},
            "entities": _ENTITIES,
        }, ["file_id", "table_id", "entity_column", "value_column"])),
    MethodDescriptor(
        method_id="interval_overlap", version=VERSION, status="available",
        title="Interval overlap",
        description=(
            "Checks whether any two intervals (start/end datetime columns) of the same group overlap, with a "
            "sweep line per group. Requires datetime columns; time-only or date-only columns are not accepted. "
            "Null or reversed intervals are reported and excluded."),
        applicable_categories=["scheduling_conflict", "contradiction", "logical_inconsistency", "data_quality"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "table_id": _TABLE_ID, "start_column": _COLUMN, "end_column": _COLUMN,
            "group_column": _COLUMN,
            "id_columns": {"type": "array", "items": _COLUMN, "maxItems": 10, "default": []},
            "allow_touching": {"type": "boolean", "default": True,
                               "description": "True: an interval ending exactly when another starts does not overlap"},
            "entities": _ENTITIES,
        }, ["file_id", "table_id", "start_column", "end_column", "group_column"])),
    MethodDescriptor(
        method_id="duplicate_records", version=VERSION, status="available",
        title="Duplicate records",
        description=("Groups rows on the key columns (all columns when empty; null equals null) and reports "
                     "groups with more than one row."),
        applicable_categories=["data_quality"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "table_id": _TABLE_ID,
            "key_columns": {"type": "array", "items": _COLUMN, "maxItems": 50, "default": []},
        }, ["file_id", "table_id"])),
    MethodDescriptor(
        method_id="missing_values", version=VERSION, status="available",
        title="Missing values",
        description=("Counts null values in a column (NaN is a value, not missing) and tests whether the "
                     "missing fraction exceeds min_fraction (default 0: any missing value)."),
        applicable_categories=["data_quality", "missing_constraint"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "table_id": _TABLE_ID, "column": _COLUMN,
            "min_fraction": {"type": "number", "minimum": 0, "maximum": 1, "default": 0},
        }, ["file_id", "table_id", "column"])),
    MethodDescriptor(
        method_id="outlier_presence", version=VERSION, status="available",
        title="Outlier presence",
        description=("Tests whether a numeric column has statistical outliers: 'iqr' (Tukey fences, k default "
                     "1.5) or 'mad' (modified z-score, cutoff default 3.5), the same definitions as Data "
                     "Intelligence. Outliers are statistical, not proof of error."),
        applicable_categories=["data_quality", "risk"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "table_id": _TABLE_ID, "column": _COLUMN,
            "method": {"enum": ["iqr", "mad"]},
            "threshold": {"type": "number", "exclusiveMinimum": 0},
        }, ["file_id", "table_id", "column", "method"])),
    MethodDescriptor(
        method_id="rule_check", version=VERSION, status="available",
        title="Project rule check",
        description="Evaluates a stored project rule on its bound table. Violated -> CONFIRMED, passed -> CONTRADICTED.",
        applicable_categories=["missing_constraint", "logical_inconsistency", "contradiction", "data_quality"],
        parameters_schema=_schema({
            "rule_id": {"type": "string", "minLength": 1, "maxLength": 128},
        }, ["rule_id"])),
    MethodDescriptor(
        method_id="cell_value_check", version=VERSION, status="available",
        title="Cell value check",
        description=("Compares the value Excel cached for a cell at the last save with an expected value. "
                     "Formulas are not recalculated. Tolerance applies to numeric eq/ne only."),
        applicable_categories=["calculation_error", "formula_anomaly", "contradiction"],
        parameters_schema=_schema({
            "file_id": _FILE_ID, "sheet": _SHEET, "cell": _CELL,
            "operator": {"enum": ["eq", "ne", "lt", "le", "gt", "ge"]},
            "expected": {"type": ["number", "string", "boolean"], "maxLength": 5000},
            "tolerance": {"type": "number", "minimum": 0},
        }, ["file_id", "sheet", "cell", "operator", "expected"])),
    MethodDescriptor(
        method_id="schedule_scenario", version=VERSION, status="available",
        title="Scheduling scenario",
        description=(
            "Applies proposed scenario changes (scheduling.scenario_change_kinds in the package) to the current "
            "version of a project scheduling model, solves the current model and the scenario with the same "
            "deterministic options (one worker, seed 0) and re-checks both schedules with the independent "
            "validator. claim 'feasible': CONFIRMED when the scenario schedule meets every hard rule and minimum, "
            "CONTRADICTED only when the solver proves the scenario infeasible. claim 'fairer': additionally "
            "compares the largest fairness deviation; a missing improvement is CONTRADICTED only when both "
            "schedules are proven optimal, otherwise PARTIALLY_CONFIRMED. Unknown ids, a changed model "
            "(problem_fingerprint) or no decision within the time limit give NOT_VERIFIABLE. Refer to people "
            "by employee id only."),
        applicable_categories=["schedule_scenario", "scheduling_recommendation"],
        parameters_schema=_schema({
            "model_id": {"type": "string", "minLength": 1, "maxLength": 128,
                         "description": "scheduling.models[].model_id from the package"},
            "problem_fingerprint": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$",
                                    "description": "scheduling.models[].problem_fingerprint; the proposal is not "
                                                   "run if the model changed since"},
            "changes": {"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "object"},
                        "description": "Scenario changes, e.g. {\"kind\": \"set_fte\", \"employee_id\": \"e003\", "
                                       "\"fte\": 0.8}; validated against the scheduling change kinds"},
            "claim": {"enum": ["feasible", "fairer"], "default": "feasible"},
            "time_limit_seconds": {"type": "number", "minimum": 1, "maximum": 60, "default": 10,
                                   "description": "Per solve; the method solves twice"},
        }, ["model_id", "changes"])),
    MethodDescriptor(
        method_id="result_metric_check", version=VERSION, status="available",
        title="Stored result metric check",
        description=(
            "Compares one metric of a stored analysis result (results[] in the package) with an expected value: "
            "eq (within the larger of absolute_tolerance and relative_tolerance x |expected|), le, ge, lt or gt. "
            "Nothing is recomputed. A metric stored as not computable, or a unit/basis that differs from the "
            "stored one, gives NOT_VERIFIABLE (values in different units are never compared). When an input file "
            "of the result changed since it was computed, the outcome says the value describes the earlier data."),
        # A stored-metric check verifies a value; it is not suggested for general risks or improvements.
        applicable_categories=["result_metric", "calculation_error", "logical_inconsistency"],
        parameters_schema=_schema({
            "result_id": {"type": "string", "pattern": "^RES-[0-9]{8}-[0-9a-f]{12}$",
                          "description": "results[].result_id from the package"},
            "metric_key": {"type": "string", "minLength": 1, "maxLength": 120},
            "expected": {"type": ["number", "string", "boolean"], "maxLength": 500},
            "comparison": {"enum": ["eq", "le", "ge", "lt", "gt"], "default": "eq"},
            "absolute_tolerance": {"type": "number", "minimum": 0, "default": 0},
            "relative_tolerance": {"type": "number", "minimum": 0, "maximum": 1, "default": 0},
            "unit": {"type": "string", "maxLength": 40, "description": "Unit of the expected value, if stated"},
            "basis": {"type": "string", "maxLength": 40, "description": "measured / calculated / ... if stated"},
        }, ["result_id", "metric_key", "expected"])),
    MethodDescriptor(
        method_id="optimization_scenario", version=VERSION, status="available",
        title="Optimization scenario",
        description=(
            "Applies proposed changes (optimization.scenario_change_kinds in the package) to a copy of the current "
            "version of a saved optimization model, solves the current model and the scenario with the same "
            "deterministic settings (one worker, seed 0) and reads the independent constraint check of each "
            "solution. claim 'feasible': CONFIRMED when the scenario has a verified solution, CONTRADICTED only "
            "when the solver proves it infeasible. claim 'better': CONFIRMED when the scenario's objective beats "
            "the current model's proven optimum; CONTRADICTED when it does not and the scenario is proven optimal; "
            "otherwise PARTIALLY_CONFIRMED. Unknown names, a changed model (model_fingerprint), an unbounded "
            "scenario or no decision within the time limit give NOT_VERIFIABLE. The saved model is never changed; "
            "a user may save the proposal as a new model from the Review Center."),
        applicable_categories=["optimization_scenario", "optimization_recommendation", "improvement"],
        parameters_schema=_schema({
            "model_id": {"type": "string", "pattern": "^opm_[0-9a-f]{16}$",
                         "description": "optimization.models[].model_id from the package"},
            "model_fingerprint": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$",
                                  "description": "optimization.models[].model_fingerprint; the proposal is not run "
                                                 "if the model changed since"},
            "changes": {"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "object"},
                        "description": "e.g. {\"kind\": \"set_rhs\", \"constraint\": \"cap_A\", \"value\": 12}"},
            "claim": {"enum": ["feasible", "better"], "default": "feasible"},
            "time_limit_seconds": {"type": "number", "minimum": 1, "maximum": 60, "default": 10,
                                   "description": "Per solve; the method solves twice"},
        }, ["model_id", "changes"])),
]

CATALOGUE_BY_ID: dict[str, MethodDescriptor] = {m.method_id: m for m in CATALOGUE}


def get_method(method_id: object) -> MethodDescriptor | None:
    return CATALOGUE_BY_ID.get(method_id) if isinstance(method_id, str) else None


def candidate_methods(category: str | None) -> list[str]:
    """Available method ids whose applicable_categories contain ``category`` (case-insensitive)."""
    if not category:
        return []
    c = category.strip().casefold()
    return [m.method_id for m in CATALOGUE
            if m.status == "available" and c in {a.casefold() for a in m.applicable_categories}]
