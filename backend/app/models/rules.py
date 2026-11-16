"""Phase 5 contracts: Rule Engine (Engine 04).

Authoritative. Change only with the lead architect's approval.

Security: rules are structured data, namely a typed expression tree. They are
compiled to Polars expressions by a whitelist compiler. No rule text is ever
passed to eval, exec, SQL string building or a shell. Regular expressions run
on Polars' Rust regex engine, which guarantees linear-time matching (no ReDoS).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Union

from pydantic import Field

from app.models.common import ApiModel

# ---------------------------------------------------------------- expression tree
ScalarValue = Union[str, int, float, bool, None]


class ColumnRef(ApiModel):
    type: Literal["column"] = "column"
    name: str = Field(min_length=1, max_length=255)


class Literal_(ApiModel):
    type: Literal["literal"] = "literal"
    value: ScalarValue | list[ScalarValue]
    value_type: Literal["auto", "string", "number", "boolean", "date", "datetime", "time"] = "auto"


class FunctionCall(ApiModel):
    type: Literal["function"] = "function"
    name: Literal["abs", "length", "lower", "upper", "trim", "year", "month", "day", "weekday",
                  "hour", "minute", "date", "days_between", "hours_between", "coalesce", "round"]
    args: list["Expr"] = Field(max_length=4)


class Arithmetic(ApiModel):
    type: Literal["arithmetic"] = "arithmetic"
    op: Literal["+", "-", "*", "/"]
    left: "Expr"
    right: "Expr"


class Comparison(ApiModel):
    type: Literal["compare"] = "compare"
    op: Literal["eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "between",
                "is_null", "not_null", "matches", "contains", "starts_with", "ends_with"]
    left: "Expr"
    right: "Expr | None" = Field(default=None, description="Omitted for is_null/not_null")
    upper: "Expr | None" = Field(default=None, description="Upper bound for 'between' (inclusive)")
    case_sensitive: bool = True


class Logical(ApiModel):
    type: Literal["logical"] = "logical"
    op: Literal["and", "or", "not"]
    args: list["Expr"] = Field(min_length=1, max_length=50)


Expr = Annotated[Union[ColumnRef, Literal_, FunctionCall, Arithmetic, Comparison, Logical],
                 Field(discriminator="type")]

for _m in (FunctionCall, Arithmetic, Comparison, Logical):
    _m.model_rebuild()


# ---------------------------------------------------------------- rule kinds
class TableBinding(ApiModel):
    file_id: str
    table_id: str


class RowRule(ApiModel):
    """Every row satisfying ``when`` (default: all rows) must satisfy ``condition``."""

    kind: Literal["row"] = "row"
    when: Expr | None = None
    condition: Expr


class AggregateRule(ApiModel):
    """For each group, aggregate(column) must satisfy the comparison against ``value``."""

    kind: Literal["aggregate"] = "aggregate"
    when: Expr | None = Field(default=None, description="Row filter applied before grouping")
    group_by: list[str] = Field(default_factory=list, max_length=10)
    aggregate: Literal["count", "sum", "mean", "min", "max", "distinct_count"]
    column: str | None = Field(default=None, description="Required except for count")
    op: Literal["eq", "ne", "lt", "le", "gt", "ge"]
    value: float


class UniqueRule(ApiModel):
    kind: Literal["unique"] = "unique"
    columns: list[str] = Field(min_length=1, max_length=10)
    ignore_nulls: bool = True


class ReferenceRule(ApiModel):
    """Cross-table: non-null values of ``columns`` must exist in the reference table's columns."""

    kind: Literal["reference"] = "reference"
    columns: list[str] = Field(min_length=1, max_length=5)
    reference: TableBinding
    reference_columns: list[str] = Field(min_length=1, max_length=5)


RuleBody = Annotated[Union[RowRule, AggregateRule, UniqueRule, ReferenceRule], Field(discriminator="kind")]


class RuleCreate(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    binding: TableBinding
    constraint: Literal["hard", "soft"] = "hard"
    priority: int = Field(default=100, ge=0, le=10_000, description="Lower runs/reports first")
    severity: Literal["critical", "high", "medium", "low", "info"] = "medium"
    weight: float = Field(default=1.0, ge=0, description="Soft constraints: penalty per violation")
    enabled: bool = True
    tags: list[str] = Field(default_factory=list, max_length=20)
    body: RuleBody


class RuleUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    binding: TableBinding | None = None
    constraint: Literal["hard", "soft"] | None = None
    priority: int | None = Field(default=None, ge=0, le=10_000)
    severity: Literal["critical", "high", "medium", "low", "info"] | None = None
    weight: float | None = Field(default=None, ge=0)
    enabled: bool | None = None
    tags: list[str] | None = None
    body: RuleBody | None = None


class Rule(RuleCreate):
    id: str = Field(description="'rul_<16 hex>'")
    project_id: str
    version: int = Field(ge=1, description="Incremented on every update")
    created_at: datetime
    updated_at: datetime
    explanation: str = Field(description="Deterministic plain-language rendering of the rule")


# ---------------------------------------------------------------- results
class Violation(ApiModel):
    row_index: int | None = Field(description="0-based data row; null for group-level violations")
    group: dict[str, Any] | None = None
    values: dict[str, Any] = Field(description="Values of the columns involved, JSON-safe")


class RuleResult(ApiModel):
    rule_id: str
    rule_version: int
    rule_name: str
    constraint: Literal["hard", "soft"]
    severity: str
    status: Literal["passed", "violated", "error", "skipped"]
    evaluated_count: int = Field(description="Rows (or groups) evaluated after 'when' filtering")
    violation_count: int
    penalty: float = Field(description="Soft: weight x violation_count; hard: 0")
    violations: list[Violation] = Field(description="Sample, max 1000")
    violations_truncated: bool
    explanation: str
    error: dict[str, Any] | None = Field(default=None, description="{code, message} when status=error")
    elapsed_ms: float


class RuleRunRequest(ApiModel):
    rule_ids: list[str] = Field(default_factory=list, description="Empty = all enabled rules")


class RuleRun(ApiModel):
    run_id: str = Field(description="'run_<16 hex>'")
    project_id: str
    created_at: datetime
    results: list[RuleResult]
    hard_violations: int
    soft_penalty: float
    rules_passed: int
    rules_violated: int
    rules_errored: int
    data_fingerprints: dict[str, str] = Field(description="file_id -> sha256 of the data evaluated")


class RuleTemplate(ApiModel):
    template_id: str
    name: str
    description: str
    parameters_schema: dict[str, Any]
    example: RuleCreate
