"""Built-in rule templates.

Each template has a JSON-schema description of its parameters and a complete
example ``RuleCreate`` bound to the placeholder table ``("fil_example",
"data")``. The examples use these columns: ``Employee ID`` (text),
``Employee`` (text), ``Department`` (text), ``Email`` (text), ``Status``
(text), ``Hours`` (number), ``Start Date``/``End Date`` (dates),
``Shift Start``/``Shift End`` (date-times); the reference example points at
table ``sheet:Departments`` with column ``Name``.
"""

from __future__ import annotations

from typing import Any

from app.models.rules import RuleCreate, RuleTemplate

_BINDING = {"file_id": "fil_example", "table_id": "data"}


def _col(name: str) -> dict[str, Any]:
    return {"type": "column", "name": name}


def _lit(value: Any, value_type: str = "auto") -> dict[str, Any]:
    return {"type": "literal", "value": value, "value_type": value_type}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


_COLUMN = {"type": "string", "minLength": 1, "description": "Column name"}
_COLUMNS = {"type": "array", "items": _COLUMN, "minItems": 1}


def _template(template_id: str, name: str, description: str, params: dict[str, Any],
              required: list[str], example: dict[str, Any]) -> RuleTemplate:
    return RuleTemplate(template_id=template_id, name=name, description=description,
                        parameters_schema=_schema(params, required),
                        example=RuleCreate.model_validate({"binding": _BINDING, **example}))


TEMPLATES: list[RuleTemplate] = [
    _template(
        "not_null", "Required value", "A column must not have empty values.",
        {"column": _COLUMN}, ["column"],
        {"name": "Employee ID is required",
         "body": {"kind": "row", "condition": {"type": "compare", "op": "not_null", "left": _col("Employee ID")}}},
    ),
    _template(
        "numeric_range", "Numeric range", "Numbers must lie between a minimum and a maximum (inclusive).",
        {"column": _COLUMN, "min": {"type": "number"}, "max": {"type": "number"}}, ["column", "min", "max"],
        {"name": "Hours between 0 and 24",
         "body": {"kind": "row", "condition": {"type": "compare", "op": "between", "left": _col("Hours"),
                                               "right": _lit(0), "upper": _lit(24)}}},
    ),
    _template(
        "allowed_values", "Allowed values", "Values must come from a fixed list.",
        {"column": _COLUMN, "values": {"type": "array", "items": {"type": ["string", "number", "boolean"]},
                                       "minItems": 1},
         "case_sensitive": {"type": "boolean", "default": True}}, ["column", "values"],
        {"name": "Valid status",
         "body": {"kind": "row", "condition": {"type": "compare", "op": "in", "left": _col("Status"),
                                               "right": _lit(["Active", "On leave", "Terminated"]),
                                               "case_sensitive": False}}},
    ),
    _template(
        "regex_format", "Text format", "Text must match a regular expression (anchor with ^ and $).",
        {"column": _COLUMN, "pattern": {"type": "string", "minLength": 1},
         "case_sensitive": {"type": "boolean", "default": True}}, ["column", "pattern"],
        {"name": "Email format",
         "body": {"kind": "row", "condition": {"type": "compare", "op": "matches", "left": _col("Email"),
                                               "right": _lit(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")}}},
    ),
    _template(
        "unique_key", "Unique key", "A column (or combination of columns) must not repeat.",
        {"columns": _COLUMNS, "ignore_nulls": {"type": "boolean", "default": True}}, ["columns"],
        {"name": "Employee ID is unique", "body": {"kind": "unique", "columns": ["Employee ID"]}},
    ),
    _template(
        "reference_integrity", "Lookup must exist",
        "Every non-null value must exist in a column of another table.",
        {"columns": _COLUMNS, "reference_file_id": {"type": "string"}, "reference_table_id": {"type": "string"},
         "reference_columns": _COLUMNS},
        ["columns", "reference_file_id", "reference_table_id", "reference_columns"],
        {"name": "Department exists",
         "body": {"kind": "reference", "columns": ["Department"],
                  "reference": {"file_id": "fil_example", "table_id": "sheet:Departments"},
                  "reference_columns": ["Name"]}},
    ),
    _template(
        "max_per_group", "Maximum total per group", "The sum of a column per group must not exceed a limit.",
        {"group_by": _COLUMNS, "column": _COLUMN, "max": {"type": "number"}}, ["group_by", "column", "max"],
        {"name": "Max 40 hours per employee", "constraint": "soft", "weight": 2.0,
         "body": {"kind": "aggregate", "group_by": ["Employee"], "aggregate": "sum", "column": "Hours",
                  "op": "le", "value": 40}},
    ),
    _template(
        "max_rows_per_group", "Maximum rows per group", "A group must not have more than N rows.",
        {"group_by": _COLUMNS, "max": {"type": "integer", "minimum": 0}}, ["group_by", "max"],
        {"name": "Max 5 shifts per employee",
         "body": {"kind": "aggregate", "group_by": ["Employee"], "aggregate": "count", "op": "le", "value": 5}},
    ),
    _template(
        "date_order", "Date order", "An end date must not be before its start date.",
        {"start_column": _COLUMN, "end_column": _COLUMN}, ["start_column", "end_column"],
        {"name": "End date after start date",
         "body": {"kind": "row", "condition": {"type": "compare", "op": "ge", "left": _col("End Date"),
                                               "right": _col("Start Date")}}},
    ),
    _template(
        "max_duration_hours", "Maximum duration (hours)",
        "The time between a start and an end must not exceed a number of hours "
        "(times of day crossing midnight count as overnight).",
        {"start_column": _COLUMN, "end_column": _COLUMN, "max_hours": {"type": "number", "minimum": 0}},
        ["start_column", "end_column", "max_hours"],
        {"name": "Shift at most 12 hours",
         "body": {"kind": "row",
                  "condition": {"type": "compare", "op": "le",
                                "left": {"type": "function", "name": "hours_between",
                                         "args": [_col("Shift Start"), _col("Shift End")]},
                                "right": _lit(12)}}},
    ),
]

TEMPLATES_BY_ID: dict[str, RuleTemplate] = {t.template_id: t for t in TEMPLATES}
