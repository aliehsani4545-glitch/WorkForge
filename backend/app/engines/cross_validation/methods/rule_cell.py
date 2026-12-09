"""rule_check (stored project rule) and cell_value_check (Excel cached value)."""

from __future__ import annotations

import math
from typing import Any

from openpyxl.utils import coordinate_to_tuple, get_column_letter

from app.core.errors import ValidationFailed
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.engines.rule_engine import evaluate_rule
from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, VerificationContext

MAX_VIOLATIONS_LISTED = 50


def rule_check(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    rule_id = params["rule_id"]
    rule = ctx.get_rule(rule_id)
    if rule is None:
        raise NotVerifiable(f"Rule {rule_id!r} does not exist in this project.",
                            ["Assign the id of an existing project rule"], data_references=[{"rule_id": rule_id}])
    prop = f"Rule '{rule.name}' is violated by the data"
    refs = [{"rule_id": rule.id, "rule_version": rule.version, "file_id": rule.binding.file_id,
             "table_id": rule.binding.table_id}]
    df, ref_df = ctx.load_rule_tables(rule)
    res = evaluate_rule(rule, df, reference_df=ref_df)
    details = {"rule_status": res.status, "evaluated_count": res.evaluated_count,
               "violation_count": res.violation_count, "violations_truncated": res.violations_truncated,
               "rule_version": res.rule_version, "elapsed_ms": res.elapsed_ms}
    if res.status in ("error", "skipped"):
        why = (res.error or {}).get("message") if res.status == "error" else "the rule is disabled"
        code = (res.error or {}).get("code", "skipped")
        raise NotVerifiable(f"Rule evaluation {res.status} ({code}): {why}",
                            ["Fix or enable the rule so it can be evaluated on its table"],
                            tested_proposition=prop, calculation_details=details, data_references=refs)
    criteria = {"rule": "CONFIRMED if the rule engine reports status 'violated', CONTRADICTED if 'passed'",
                "rule_id": rule.id, "rule_version": rule.version, "explanation": res.explanation}
    violations = [v.model_dump(mode="json") for v in res.violations[:MAX_VIOLATIONS_LISTED]]
    limitations = ["The rule is the project's own definition; its correctness is not assessed."]
    if res.status == "violated":
        return MethodResult(status=S.CONFIRMED, tested_proposition=prop, criteria=criteria,
                            status_reason=(f"Rule '{rule.name}' is violated: {res.violation_count} of "
                                           f"{res.evaluated_count} evaluated rows/groups."),
                            evidence=[ev(f"Violations (sample, max {MAX_VIOLATIONS_LISTED})", violations),
                                      ev("Rule", {"explanation": res.explanation})],
                            calculation_details=details, data_references=refs, limitations=limitations)
    return MethodResult(status=S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                        status_reason=(f"Rule '{rule.name}' passed on all {res.evaluated_count} evaluated "
                                       "rows/groups."),
                        evidence=[ev("Rule evaluation", {"explanation": res.explanation,
                                                         "evaluated_count": res.evaluated_count,
                                                         "violation_count": 0})],
                        calculation_details=details, data_references=refs, limitations=limitations)


_OPS = {"eq": "==", "ne": "!=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}


def _kind(v: Any) -> str:
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    return type(v).__name__


def _compare(actual: Any, op: str, expected: Any, tol: float) -> bool:
    if isinstance(actual, (int, float)) and not isinstance(actual, bool) and op in ("eq", "ne"):
        equal = abs(float(actual) - float(expected)) <= tol
        return equal if op == "eq" else not equal
    return {"eq": actual == expected, "ne": actual != expected}.get(op) if op in ("eq", "ne") else {
        "lt": actual < expected, "le": actual <= expected, "gt": actual > expected, "ge": actual >= expected}[op]


def cell_value_check(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:
    file_id, sheet, op, expected = params["file_id"], params["sheet"], params["operator"], params["expected"]
    try:
        r, c = coordinate_to_tuple(params["cell"].replace("$", "").upper())
    except (ValueError, TypeError) as exc:
        raise ValidationFailed(f"Invalid cell address {params['cell']!r}", code="invalid_argument") from exc
    cell = f"{get_column_letter(c)}{r}"
    tol = float(params.get("tolerance") or 0.0)
    prop = f"The value of {sheet}!{cell} {_OPS[op]} {expected!r}"
    ref = {"file_id": file_id, "sheet": sheet, "cell": cell}
    limitations = ["The value is Excel's cached value at the last save; formulas are not recalculated."]
    actual = ctx.read_cell_cached_value(file_id, sheet, cell)
    fname = file.name if file else file_id
    if actual is None:
        raise NotVerifiable(f"{sheet}!{cell} in {fname} has no cached value (an empty cell, or a formula without a "
                            "stored result, so its value is unknown).",
                            ["Open and save the workbook in Excel so formula results are cached, or choose "
                             "a cell with a value"],
                            tested_proposition=prop, data_references=[ref], limitations=limitations)
    if isinstance(actual, float) and not math.isfinite(actual):
        raise NotVerifiable(f"{sheet}!{cell} holds a non-finite number.", ["A finite cached value is required"],
                            tested_proposition=prop, data_references=[ref], limitations=limitations)
    a_kind, e_kind = _kind(actual), _kind(expected)
    shown_actual = to_json_safe(actual)
    details = {"actual": shown_actual, "actual_type": a_kind, "expected": expected, "expected_type": e_kind,
               "operator": op, "tolerance": tol}
    evidence = [ev("Cached cell value", {"value": shown_actual, "type": a_kind}, {"sheet": sheet, "cell": cell})]
    if a_kind != e_kind:
        raise NotVerifiable(
            f"The cached value of {sheet}!{cell} is a {a_kind} ({shown_actual!r}) but the expected value is a "
            f"{e_kind}; values of different types are not compared (no conversion).",
            [f"Provide an expected value of type {a_kind}"], tested_proposition=prop, evidence=evidence,
            calculation_details=details, data_references=[ref], limitations=limitations)
    if a_kind in ("string", "boolean") and op not in ("eq", "ne"):
        raise NotVerifiable(f"Operator {op!r} is only defined for numbers; the cell holds a {a_kind}.",
                            ["Use operator 'eq' or 'ne' for text and boolean values"], tested_proposition=prop,
                            evidence=evidence, calculation_details=details, data_references=[ref],
                            limitations=limitations)
    if tol and not (a_kind == "number" and op in ("eq", "ne")):
        limitations.append("tolerance applies to numeric eq/ne only and was ignored.")
    holds = bool(_compare(actual, op, expected, tol))
    criteria = {"rule": f"CONFIRMED if cached_value {_OPS[op]} expected"
                        + (f" (|difference| <= {tol:g} counts as equal)" if a_kind == "number" and op in
                           ("eq", "ne") else "") + ", CONTRADICTED otherwise",
                "operator": op, "expected": expected, "tolerance": tol}
    return MethodResult(status=S.CONFIRMED if holds else S.CONTRADICTED, tested_proposition=prop, criteria=criteria,
                        status_reason=(f"Cached value of {sheet}!{cell} is {shown_actual!r}; "
                                       f"{shown_actual!r} {_OPS[op]} {expected!r} is {'true' if holds else 'false'}."),
                        evidence=evidence, calculation_details=details, data_references=[ref],
                        limitations=limitations)
