"""result_metric_check: test a reviewer's statement about one metric of a stored analysis result.

The stored value is compared with the reviewer's expected value; nothing is recomputed. A metric that is not
computable (stored as null) is NOT_VERIFIABLE, never treated as 0. A stated unit or basis that differs from the
stored one is NOT_VERIFIABLE with the reason: values in different units are not compared. When an input file of
the result has changed since it was computed, the outcome says so: the stored value describes the earlier data.
"""

from __future__ import annotations

import math
from typing import Any

from app.models.reviews import VerificationStatus as S

from ..outcome import MethodResult, NotVerifiable, ev
from ..providers import FileRef, ResultRef, VerificationContext

_OPS = {"eq": "equals", "le": "is at most", "ge": "is at least", "lt": "is below", "gt": "is above"}


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(float(v)) else None


def run(params: dict[str, Any], ctx: VerificationContext, file: FileRef | None) -> MethodResult:  # noqa: ARG001
    rid, key, op = params["result_id"], params["metric_key"], params["comparison"]
    expected = params["expected"]
    getter = getattr(ctx, "get_result", None)
    ref: ResultRef | None = getter(rid) if getter is not None else None
    refs: list[dict[str, Any]] = [{"result_id": rid, "metric_key": key}]
    if ref is None:
        raise NotVerifiable(f"Result {rid!r} does not exist in this project.",
                            ["Use a result_id from the review package's results section"], data_references=refs)
    r = ref.result
    prop = f"Metric '{key}' of result {r.id} ('{r.title[:120]}') {_OPS[op]} {expected!r}"
    metric = next((m for m in r.metrics if m.key == key), None)
    if metric is None:
        raise NotVerifiable(f"Result {r.id} has no metric '{key}'.",
                            ["Use a metric key listed for this result in the package"], tested_proposition=prop,
                            data_references=refs)
    stored = {"key": metric.key, "label": metric.label, "value": metric.value, "unit": metric.unit,
              "basis": metric.basis.value}
    details: dict[str, Any] = {"result_id": r.id, "module": r.module, "kind": r.kind, "created_at":
                               r.created_at.isoformat(), "input_fingerprint": r.provenance.input_fingerprint,
                               "stored_metric": stored, "changed_inputs": ref.changed_inputs,
                               "missing_inputs": ref.missing_inputs}
    limitations = ["The stored value was compared; the analysis was not run again."]
    if ref.changed_inputs or ref.missing_inputs:
        limitations.append(
            "Input file(s) of this result changed or were removed since it was computed ("
            + ", ".join([*ref.changed_inputs, *ref.missing_inputs][:20])
            + "); the stored value describes the earlier data.")
    evidence = [ev("Stored metric", stored)]
    if metric.value is None:
        raise NotVerifiable(f"Metric '{key}' is stored as not computable"
                            + (f" ({metric.note[:300]})" if metric.note else "") + "; it is not treated as 0.",
                            ["Check why the analysis could not compute it"], tested_proposition=prop,
                            evidence=evidence, calculation_details=details, data_references=refs,
                            limitations=limitations)
    for attr in ("unit", "basis"):
        want = params.get(attr)
        have = stored[attr]
        if want is not None and str(want).strip().casefold() != str(have or "").strip().casefold():
            raise NotVerifiable(f"The expected value is stated in {attr} {want!r} but the metric's {attr} is "
                                f"{have!r}; values are not compared across different {attr}s.",
                                [f"State the expected value in {attr} {have!r}"], tested_proposition=prop,
                                evidence=evidence, calculation_details=details, data_references=refs,
                                limitations=limitations)
    criteria = {"comparison": op, "expected": expected, "absolute_tolerance": params["absolute_tolerance"],
                "relative_tolerance": params["relative_tolerance"]}
    sv, xv = _num(metric.value), _num(expected)
    if sv is None or xv is None:
        if op != "eq" or (sv is None) != (xv is None):
            raise NotVerifiable(f"The stored value {metric.value!r} and the expected value {expected!r} cannot be "
                                f"compared with '{op}'.", ["Use a numeric expected value for numeric metrics"],
                                tested_proposition=prop, evidence=evidence, calculation_details=details,
                                data_references=refs, limitations=limitations)
        ok = str(metric.value) == str(expected)
        details["difference"] = None
    else:
        tol = max(params["absolute_tolerance"], params["relative_tolerance"] * abs(xv))
        diff = sv - xv
        details["difference"] = diff
        details["tolerance_used"] = tol
        ok = {"eq": abs(diff) <= tol, "le": sv <= xv + tol, "ge": sv >= xv - tol,
              "lt": sv < xv - tol, "gt": sv > xv + tol}[op]
    unit = f" {metric.unit}" if metric.unit else ""
    reason = f"Stored value {metric.value!r}{unit} {'satisfies' if ok else 'does not satisfy'} '{op} {expected!r}'"
    if details.get("tolerance_used"):
        reason += f" (tolerance {details['tolerance_used']:g})"
    return MethodResult(status=S.CONFIRMED if ok else S.CONTRADICTED, status_reason=reason + ".",
                        tested_proposition=prop, criteria=criteria, evidence=evidence, calculation_details=details,
                        data_references=refs, limitations=limitations)
