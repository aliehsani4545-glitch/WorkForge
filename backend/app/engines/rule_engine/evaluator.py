"""Rule validation and evaluation on Polars DataFrames.

Evaluation semantics
--------------------
Row rules
    The ``when`` filter is applied first; a row whose ``when`` evaluates to
    **null is excluded** (not evaluated), exactly like SQL ``WHERE``. Every
    remaining row is evaluated (``evaluated_count``). A row **violates** when
    its condition evaluates to ``False`` **or null** (fail-closed: an unknown
    result cannot show the rule is satisfied). Comparisons follow SQL
    three-valued logic (``and``/``or`` use Kleene logic, so
    ``null or true`` is true). ``is_null``/``not_null`` never yield null.
    When at least one violation is due to a null condition the result's
    explanation gets the suffix :data:`NULL_SUFFIX`.

Aggregate rules
    Rows are filtered by ``when`` (null -> excluded), then grouped by
    ``group_by`` (null keys form their own group; groups are reported in
    first-appearance order). With no ``group_by`` there is one global group,
    which exists even when no rows remain (``count``/``sum`` are then 0;
    ``mean``/``min``/``max`` are null). ``count`` without a column counts
    rows, with a column it counts non-null values; ``distinct_count``
    counts distinct non-null values; ``sum``/``mean``/``min``/``max`` ignore
    nulls. A group violates when ``aggregate op value`` is False or null
    (an all-null group's mean is a violation, fail-closed).
    ``evaluated_count`` is the number of groups; each violation has
    ``row_index=None``, ``group`` = the group key values (``{}`` for the
    global group) and ``values`` = group keys plus ``"<aggregate>(<column>)"``
    (``"count"`` when there is no column).

Unique rules
    With ``ignore_nulls`` (default) rows where **any** key column is null are
    not considered; otherwise null equals null. ``evaluated_count`` is the
    number of rows considered; every row taking part in a duplicated key is a
    violation (so two equal rows give two violations).

Reference rules
    Rows where any key column is null are ignored. ``evaluated_count`` is the
    number of rows with a complete key; a violation is every such row whose
    key does not occur in the reference table's columns (anti-join). Key
    columns of different numeric types are compared as floats; text kinds
    (String/Categorical/Enum) as strings.

Results
    ``row_index`` is the 0-based position in the input frame. ``values``
    holds the involved columns (those referenced by the rule), JSON-safe
    (dates/times ISO 8601, NaN/inf -> null). The sample is capped at
    ``max_violations`` (clamped to 0..1000); ``violation_count`` is always
    the full count and ``violations_truncated`` tells whether the sample is
    partial. Soft rules: ``penalty = weight * violation_count``; hard rules:
    0. Disabled rules return ``status='skipped'``.

Errors
    ``evaluate_rule`` never raises for rule or data problems; it returns
    ``status='error'`` with ``error={'code', 'message'}``. Codes:
    ``invalid_rule`` (static validation failed), ``table_not_available``
    (missing table or reference table), ``evaluation_failed`` (Polars failed
    at run time). Exceptions raised by ``cancel_check`` propagate unchanged.
"""

from __future__ import annotations

import operator
import time as _time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.models.rules import (
    AggregateRule,
    ReferenceRule,
    RowRule,
    Rule,
    RuleCreate,
    RuleResult,
    UniqueRule,
    Violation,
)

from .compiler import CompiledRule, compile_rule, internal_name
from .explain import explain_rule
from .kinds import NUMERIC, STRING, kind_of

NULL_SUFFIX = " (rows where the condition cannot be evaluated because of missing values count as violations)"
MAX_SAMPLE = 1000

_ROW = "__wf_row"
_OK = "__wf_ok"
_AGG = "__wf_agg"

CancelCheck = Callable[[], None] | None
Tables = Mapping[tuple[str, str], pl.DataFrame]

_AGG_OPS: dict[str, Callable[[pl.Expr, Any], pl.Expr]] = {
    "eq": operator.eq, "ne": operator.ne, "lt": operator.lt,
    "le": operator.le, "gt": operator.gt, "ge": operator.ge,
}


class _Cancelled(BaseException):
    """Carries a cancel_check exception past the 'never raises' handlers."""

    def __init__(self, original: BaseException) -> None:
        super().__init__(str(original))
        self.original = original


def _cancel_wrapper(cancel_check: CancelCheck) -> Callable[[], None]:
    def check() -> None:
        if cancel_check is None:
            return
        try:
            cancel_check()
        except BaseException as exc:  # noqa: BLE001 - re-raised unchanged by the caller
            raise _Cancelled(exc) from exc
    return check


@dataclass
class _Outcome:
    evaluated: int = 0
    count: int = 0
    violations: list[Violation] = field(default_factory=list)
    null_caused: bool = False


def _internal_frame(df: pl.DataFrame, with_row_index: bool = True) -> pl.DataFrame:
    """Rename columns positionally to pattern-safe internal names."""
    out = df.select([pl.nth(i).alias(internal_name(i)) for i in range(df.width)])
    return out.with_row_index(_ROW) if with_row_index else out


def _empty_frame(columns: Mapping[str, pl.DataType]) -> pl.DataFrame:
    return pl.DataFrame(schema={internal_name(i): dt for i, dt in enumerate(columns.values())})


def _names(columns: Mapping[str, pl.DataType]) -> dict[str, str]:
    return {name: internal_name(i) for i, name in enumerate(columns)}


def _all_present(keys: list[str]) -> pl.Expr:
    return pl.all_horizontal([pl.col(k).is_not_null() for k in keys])


def _row_violations(frame: pl.DataFrame, internal: dict[str, str], used: list[str],
                    limit: int) -> list[Violation]:
    cols = [internal[u] for u in used]
    rows = frame.head(limit).select([_ROW, *cols]).to_dicts() if limit > 0 else []
    return [Violation(row_index=int(r[_ROW]),
                      values={u: to_json_safe(r[internal[u]]) for u in used}) for r in rows]


def _execute(body: Any, compiled: CompiledRule, frame: pl.DataFrame, columns: Mapping[str, pl.DataType],
             ref_frame: pl.DataFrame | None, ref_columns: Mapping[str, pl.DataType] | None,
             limit: int, check: Callable[[], None]) -> _Outcome:
    internal = _names(columns)
    out = _Outcome()
    if isinstance(body, RowRule):
        if compiled.when is not None:
            frame = frame.filter(compiled.when)  # null 'when' -> row excluded
        check()
        out.evaluated = frame.height
        scored = frame.with_columns(compiled.condition.cast(pl.Boolean).alias(_OK))
        bad = scored.filter(pl.col(_OK).not_().fill_null(True))  # False or null -> violation
        out.count = bad.height
        out.null_caused = bad.height > 0 and bad.get_column(_OK).null_count() > 0
        check()
        out.violations = _row_violations(bad, internal, compiled.used, limit)
    elif isinstance(body, AggregateRule):
        if compiled.when is not None:
            frame = frame.filter(compiled.when)
        check()
        keys = [internal[g] for g in body.group_by]
        if keys:
            grouped = frame.group_by(keys, maintain_order=True).agg(compiled.aggregate.alias(_AGG))
        else:
            grouped = frame.select(compiled.aggregate.alias(_AGG))
        ok = _AGG_OPS[body.op](pl.col(_AGG).cast(pl.Float64), body.value)
        scored = grouped.with_columns(ok.alias(_OK))
        bad = scored.filter(pl.col(_OK).not_().fill_null(True))
        out.evaluated = grouped.height
        out.count = bad.height
        out.null_caused = bad.height > 0 and bad.get_column(_OK).null_count() > 0
        label = f"{body.aggregate}({body.column})" if body.column is not None else "count"
        for r in bad.head(limit).to_dicts() if limit > 0 else []:
            group = {g: to_json_safe(r[internal[g]]) for g in body.group_by}
            out.violations.append(Violation(row_index=None, group=group,
                                            values={**group, label: to_json_safe(r[_AGG])}))
    elif isinstance(body, UniqueRule):
        keys = [internal[c] for c in body.columns]
        if body.ignore_nulls:
            frame = frame.filter(_all_present(keys))
        out.evaluated = frame.height
        check()
        bad = frame.filter(pl.struct(keys).is_duplicated())
        out.count = bad.height
        out.violations = _row_violations(bad, internal, compiled.used, limit)
    elif isinstance(body, ReferenceRule):
        assert ref_frame is not None and ref_columns is not None
        keys = [internal[c] for c in body.columns]
        ref_internal = _names(ref_columns)
        frame = frame.filter(_all_present(keys))
        out.evaluated = frame.height
        left_exprs: list[pl.Expr] = []
        right_exprs: list[pl.Expr] = []
        for i, (mine, theirs) in enumerate(zip(body.columns, body.reference_columns)):
            ld, rd = columns[mine], ref_columns[theirs]
            lcol, rcol = pl.col(internal[mine]), pl.col(ref_internal[theirs])
            if ld != rd:
                kind = kind_of(ld)
                if kind == STRING:
                    lcol, rcol = lcol.cast(pl.String), rcol.cast(pl.String)
                elif kind == NUMERIC:
                    lcol, rcol = lcol.cast(pl.Float64), rcol.cast(pl.Float64)
                else:
                    rcol = rcol.cast(ld, strict=False)
            left_exprs.append(lcol.alias(f"__wf_k{i}"))
            right_exprs.append(rcol.alias(f"__wf_k{i}"))
        kcols = [f"__wf_k{i}" for i in range(len(keys))]
        left = frame.with_columns(left_exprs)
        right = ref_frame.select(right_exprs).filter(_all_present(kcols)).unique()
        check()
        bad = left.join(right, on=kcols, how="anti").sort(_ROW)
        out.count = bad.height
        out.violations = _row_violations(bad, internal, compiled.used, limit)
    else:  # pragma: no cover - compile_rule rejects unknown kinds
        raise ValueError("Unsupported rule kind.")
    return out


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def validate_rule(rule: RuleCreate | Rule, columns: Mapping[str, pl.DataType],
                  reference_columns: Mapping[str, pl.DataType] | None = None) -> list[str]:
    """Static validation of ``rule`` against a table schema.

    Returns plain-language error messages (empty when the rule is valid).
    Besides the type checks of :mod:`.compiler`, the compiled rule is
    dry-run on an empty frame with the given schema, which catches anything
    Polars itself would reject.
    """
    body = rule.body
    try:
        compiled = compile_rule(body, columns, reference_columns)
    except Exception as exc:  # noqa: BLE001 - validation never raises for rule problems
        return [f"The rule could not be compiled: {_first_line(exc)}"]
    if compiled.errors:
        return list(compiled.errors)
    if isinstance(body, ReferenceRule) and reference_columns is None:
        return []  # reference side unknown: nothing more to check
    ref_frame = _empty_frame(reference_columns) if reference_columns is not None else None
    try:
        frame = _empty_frame(columns).with_row_index(_ROW)
        _execute(body, compiled, frame, columns, ref_frame, reference_columns, 0, lambda: None)
    except Exception as exc:  # noqa: BLE001 - reported as a validation message
        return [f"The rule cannot be evaluated on this table: {_first_line(exc)}"]
    return []


def _result(rule: Rule, *, status: str, started: float, explanation: str, outcome: _Outcome | None = None,
            error: dict[str, Any] | None = None, limit: int = MAX_SAMPLE) -> RuleResult:
    outcome = outcome or _Outcome()
    penalty = float(rule.weight) * outcome.count if rule.constraint == "soft" else 0.0
    return RuleResult(
        rule_id=rule.id, rule_version=rule.version, rule_name=rule.name, constraint=rule.constraint,
        severity=rule.severity, status=status, evaluated_count=outcome.evaluated,
        violation_count=outcome.count, penalty=penalty, violations=outcome.violations,
        violations_truncated=outcome.count > len(outcome.violations), explanation=explanation,
        error=error, elapsed_ms=round((_time.perf_counter() - started) * 1000.0, 3),
    )


def evaluate_rule(rule: Rule, df: pl.DataFrame, *, reference_df: pl.DataFrame | None = None,
                  max_violations: int = MAX_SAMPLE, cancel_check: CancelCheck = None) -> RuleResult:
    """Evaluate one rule on ``df`` (see module docstring for semantics)."""
    started = _time.perf_counter()
    explanation = explain_rule(rule)
    if not rule.enabled:
        return _result(rule, status="skipped", started=started, explanation=explanation)
    limit = max(0, min(int(max_violations), MAX_SAMPLE))
    check = _cancel_wrapper(cancel_check)
    try:
        check()
        body = rule.body
        if isinstance(body, ReferenceRule) and reference_df is None:
            return _result(rule, status="error", started=started, explanation=explanation,
                           error={"code": "table_not_available",
                                  "message": f"Reference table {body.reference.table_id!r} of file "
                                             f"{body.reference.file_id!r} is not available."})
        columns = df.schema
        ref_columns = reference_df.schema if reference_df is not None else None
        try:
            errors = validate_rule(rule, columns, ref_columns)
        except Exception as exc:  # noqa: BLE001 - defensive: never raise for rule problems
            errors = [f"The rule could not be validated: {_first_line(exc)}"]
        if errors:
            return _result(rule, status="error", started=started, explanation=explanation,
                           error={"code": "invalid_rule", "message": " ".join(errors)})
        check()
        try:
            compiled = compile_rule(body, columns, ref_columns)
            frame = _internal_frame(df)
            ref_frame = _internal_frame(reference_df, False) if reference_df is not None else None
            outcome = _execute(body, compiled, frame, columns, ref_frame, ref_columns, limit, check)
        except Exception as exc:  # noqa: BLE001 - data problems become an error result
            return _result(rule, status="error", started=started, explanation=explanation,
                           error={"code": "evaluation_failed",
                                  "message": f"The rule could not be evaluated: {_first_line(exc)}"})
    except _Cancelled as cancelled:
        raise cancelled.original from None
    if outcome.null_caused:
        explanation += NULL_SUFFIX
    status = "violated" if outcome.count > 0 else "passed"
    return _result(rule, status=status, started=started, explanation=explanation, outcome=outcome)


def evaluate_rules(rules: list[Rule], tables: Tables, *, max_violations: int = MAX_SAMPLE,
                   cancel_check: CancelCheck = None) -> list[RuleResult]:
    """Evaluate several rules; results are ordered by priority, then name (then id).

    ``tables`` maps ``(file_id, table_id)`` to frames. A rule whose table (or
    reference table) is missing yields an error result with code
    ``table_not_available``.
    """
    results: list[RuleResult] = []
    for rule in sorted(rules, key=lambda r: (r.priority, r.name, r.id)):
        if cancel_check is not None:
            cancel_check()
        if not rule.enabled:
            results.append(evaluate_rule(rule, pl.DataFrame()))
            continue
        df = tables.get((rule.binding.file_id, rule.binding.table_id))
        if df is None:
            started = _time.perf_counter()
            results.append(_result(
                rule, status="error", started=started, explanation=explain_rule(rule),
                error={"code": "table_not_available",
                       "message": f"Table {rule.binding.table_id!r} of file {rule.binding.file_id!r} "
                                  "is not available."}))
            continue
        ref_df = None
        if isinstance(rule.body, ReferenceRule):
            ref_df = tables.get((rule.body.reference.file_id, rule.body.reference.table_id))
        results.append(evaluate_rule(rule, df, reference_df=ref_df, max_violations=max_violations,
                                     cancel_check=cancel_check))
    return results
