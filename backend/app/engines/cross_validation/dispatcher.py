"""Cross-Validation Engine entry point: :func:`verify`.

Dispatch is on method id + typed parameters + location only. The finding's
claim, reasoning and evidence prose are never interpreted, and every
reviewer-supplied value is untrusted data. It is validated against the method's
JSON Schema and used only as a lookup key or a typed operand.

Method selection: explicit ``method_id`` > ``finding.suggested_method`` (only
if catalogued and available) > none.

Parameter precedence (lowest to highest): ``finding.suggested_parameters``
(only keys the selected method accepts; others are recorded as ignored) <
values derived from ``finding.location`` < explicit ``parameters`` (validated
strictly). Schema defaults are applied last. The provenance of each final
value is recorded in ``calculation_details['parameter_sources']``.
"""

from __future__ import annotations

import json
import math
import logging
from typing import Any

from jsonschema import Draft202012Validator

from app.core.errors import WorkForgeError
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.models.reviews import EvidenceItem, Finding, MethodDescriptor
from app.models.reviews import VerificationStatus as S

from .catalogue import CATALOGUE, candidate_methods, get_method
from .methods import IMPLEMENTATIONS
from .outcome import MethodResult, NotVerifiable, VerificationOutcome
from .providers import Ambiguous, FileRef, NotFound, VerificationContext

log = logging.getLogger("workforge.cross_validation")

MAX_MESSAGE = 300
# location key -> parameter name (applied only when the method accepts the parameter)
LOCATION_KEYS = {"sheet": "sheet", "cell": "cell", "table": "table_id", "column": "column", "rule_id": "rule_id"}
FILE_KEYS = ("file_id", "source_id", "file", "sha256")


LONG_TEXT = 20_000
MAX_LIST = 1000
# data reference keys -> WRP location vocabulary (common.schema.json#/$defs/location); file_id is kept as
# WorkForge's own project file id (the location schema allows additional keys).
REF_KEYS = {"table_id": "table"}


def _short(text: Any) -> str:
    s = str(text)
    return s if len(s) <= MAX_MESSAGE else s[:MAX_MESSAGE] + "..."


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _wrp_ref(ref: dict[str, Any], file_ref: FileRef | None) -> dict[str, Any]:
    out = {REF_KEYS.get(k, k): v for k, v in ref.items() if v is not None}
    if file_ref is not None and out.get("file_id") == file_ref.file_id:
        out.setdefault("file", file_ref.name)
        if file_ref.sha256:
            out.setdefault("sha256", file_ref.sha256)
    return out


def _non_finite(value: Any, path: str = "") -> list[str]:
    if isinstance(value, float) and not math.isfinite(value):
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in _non_finite(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _non_finite(v, f"{path}[{i}]")]
    return []


def _nv(reason: str, requirements: list[str], *, method: MethodDescriptor | None = None,
        parameters: dict[str, Any] | None = None, details: dict[str, Any] | None = None) -> VerificationOutcome:
    return _finalise(VerificationOutcome(
        method_id=method.method_id if method else None, method_version=method.version if method else None,
        parameters=parameters or {}, tested_proposition=None, status=S.NOT_VERIFIABLE, status_reason=reason,
        calculation_details=details or {}, additional_requirements=requirements))


def _finalise(out: VerificationOutcome) -> VerificationOutcome:
    """Enforce the record invariants and strict JSON safety (no NaN/inf)."""
    data = out.model_dump(mode="python")
    for key in ("parameters", "criteria", "calculation_details", "data_references"):
        data[key] = to_json_safe(data[key])
    # WRP verification_result limits: evidence <= 1000 items (description <= 5000 chars),
    # data_references <= 1000, limitations/additional_requirements <= 100 long_text (<= 20000 chars).
    data["evidence"] = [EvidenceItem(description=_clip(str(e["description"]), 5000),
                                     location=to_json_safe(e["location"]), values=to_json_safe(e["values"]))
                        for e in data["evidence"][:MAX_LIST]]
    data["data_references"] = data["data_references"][:MAX_LIST]
    for key in ("limitations", "additional_requirements"):
        data[key] = [_clip(str(x), LONG_TEXT) for x in data[key][:100]]
    data["status_reason"] = _clip(str(data["status_reason"]), LONG_TEXT)
    if data["tested_proposition"] is not None:
        data["tested_proposition"] = _clip(str(data["tested_proposition"]), 5000)
    if not str(data["status_reason"]).strip():
        data["status_reason"] = "No reason recorded."
    status = data["status"]
    if status in (S.CONFIRMED, S.CONTRADICTED) and (not data["criteria"] or not data["evidence"]):
        data["status_reason"] = (f"{data['status_reason']} (Downgraded from {status.value}: no recorded criterion "
                                 "or evidence.)")
        data["status"] = S.REQUIRES_HUMAN_REVIEW
    if data["status"] == S.NOT_VERIFIABLE and not data["additional_requirements"]:
        data["additional_requirements"] = ["Assign a catalogued method and valid parameters, or review manually"]
    result = VerificationOutcome(**data)
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    return result


def _select(finding: Finding, method_id: str | None) -> tuple[MethodDescriptor | None, str | None, dict[str, Any]]:
    """(method, how it was selected, notes) or (None, None, notes)."""
    notes: dict[str, Any] = {}
    if finding.suggested_method:
        notes["reviewer_suggested_method"] = _short(finding.suggested_method)
    if method_id is not None:
        return get_method(method_id), "explicit", notes
    suggested = get_method(finding.suggested_method) if finding.suggested_method else None
    if suggested is not None and suggested.status == "available":
        return suggested, "reviewer_suggestion", notes
    if finding.suggested_method:
        notes["reviewer_suggested_method_ignored"] = "not an available method in the WorkForge catalogue"
    return None, None, notes


def _no_method(finding: Finding, notes: dict[str, Any]) -> VerificationOutcome:
    if finding.requires_human_review is True:
        return _finalise(VerificationOutcome(
            method_id=None, method_version=None, tested_proposition=None, status=S.REQUIRES_HUMAN_REVIEW,
            status_reason=("The reviewer marked this as requiring human judgement; no catalogued method applies."),
            calculation_details=notes,
            limitations=["WorkForge does not interpret claim text; no deterministic check was run."]))
    cands = candidate_methods(finding.category)
    reqs = ["A verification method and its parameters must be assigned (VerifyRequest.method_id/parameters)."]
    if cands:
        reqs.append(f"Catalogue methods matching category {_short(finding.category)!r}: {', '.join(cands)}")
    else:
        avail = [m.method_id for m in CATALOGUE if m.status == "available"]
        reqs.append(f"No catalogue method lists category {_short(finding.category)!r}; available methods: "
                    f"{', '.join(avail)}")
    notes["candidate_methods"] = cands
    reason = "No catalogued verification method was assigned or suggested for this finding."
    if "reviewer_suggested_method_ignored" in notes:
        reason = (f"The reviewer's suggested method {notes['reviewer_suggested_method']!r} is not in the WorkForge "
                  "catalogue, and no other method was assigned.")
    return _nv(reason, reqs, details=notes)


def _resolution_problem(res: Ambiguous | NotFound, what: str) -> tuple[str, list[str]]:
    if isinstance(res, Ambiguous):
        names = [f"{c.name} ({c.file_id})" for c in res.candidates[:20]]
        return (f"The file reference {what} is ambiguous: {len(res.candidates)} project files match "
                f"({', '.join(names)}).", ["Specify file_id (or sha256) to select one file"])
    return (f"The file reference {what} does not match any project file: {_short(res.reason)}.",
            ["Specify the file_id of an existing project file"])


def _validate(schema: dict[str, Any], params: dict[str, Any]) -> list[str]:
    props = schema.get("properties", {})
    problems: list[str] = []
    for name in schema.get("required", []):
        if name not in params:
            spec = props.get(name, {})
            kind = spec.get("type") or ("one of " + ", ".join(map(str, spec["enum"])) if "enum" in spec else "value")
            problems.append(f"Missing parameter '{name}' ({kind})")
    for name in sorted(set(params) - set(props)):
        problems.append(f"Unknown parameter {_short(name)!r} is not accepted by this method")
    seen: set[str] = set()
    for err in sorted(Draft202012Validator(schema).iter_errors(params), key=lambda e: list(e.absolute_path)):
        if err.validator in ("required", "additionalProperties"):
            continue
        name = str(err.absolute_path[0]) if err.absolute_path else "(parameters)"
        if name in seen:
            continue
        seen.add(name)
        problems.append(f"Invalid parameter {_short(name)!r}: {_short(err.message)}")
    return problems


def verify(finding: Finding, ctx: VerificationContext, *, method_id: str | None = None,
           parameters: dict[str, Any] | None = None) -> VerificationOutcome:
    """Verify one finding with WorkForge's own deterministic methods. Never raises for bad input."""
    try:
        return _verify(finding, ctx, method_id, parameters)
    except Exception as exc:  # noqa: BLE001 - one bad finding must never crash a batch
        log.exception("cross-validation failed for finding %s", getattr(finding, "id", "?"))
        return _nv(f"verification_error: {type(exc).__name__}: {_short(exc)}",
                   ["Report this error; the verification could not be completed"])


def _verify(finding: Finding, ctx: VerificationContext, method_id: str | None,
            parameters: dict[str, Any] | None) -> VerificationOutcome:
    method, how, notes = _select(finding, method_id)
    if how == "explicit" and method is None:
        notes["requested_method_id"] = _short(method_id)
        return _nv(f"Method {_short(method_id)!r} is not in the WorkForge verification catalogue.",
                   ["Choose an available catalogue method: "
                    + ", ".join(m.method_id for m in CATALOGUE if m.status == "available")], details=notes)
    if method is None:
        return _no_method(finding, notes)
    if method.status != "available":
        return _nv(f"Method {method.method_id!r} is planned but not implemented.",
                   ["Choose an available catalogue method"], method=method, details=notes)
    notes["method_selected_by"] = how
    schema = method.parameters_schema
    props = schema.get("properties", {})

    merged: dict[str, Any] = {}
    sources: dict[str, str] = {}
    ignored: list[str] = []
    for k, v in (finding.suggested_parameters or {}).items():
        if k in props:
            merged[k], sources[k] = v, "reviewer_suggestion"
        else:
            ignored.append(_short(k))
    if ignored:
        notes["ignored_reviewer_parameters"] = sorted(ignored)

    loc = finding.location if isinstance(finding.location, dict) else {}
    file_ref: FileRef | None = None
    loc_problem: tuple[str, list[str]] | None = None
    if "file_id" in props:
        ref = {k: loc[k] for k in FILE_KEYS if isinstance(loc.get(k), str) and loc[k]}
        if ref:
            res = ctx.resolve_file(ref)
            if isinstance(res, FileRef):
                file_ref = res
                merged["file_id"], sources["file_id"] = res.file_id, "location"
            else:
                loc_problem = _resolution_problem(res, _short(json.dumps(ref, ensure_ascii=False)))
                notes["location_file_resolution"] = "ambiguous" if isinstance(res, Ambiguous) else "not_found"
    for lk, pk in LOCATION_KEYS.items():
        if pk in props and isinstance(loc.get(lk), str) and loc[lk]:
            merged[pk], sources[pk] = loc[lk], "location"

    for k, v in (parameters or {}).items():
        merged[k], sources[k] = v, "explicit"

    if "file_id" in props:
        if "file_id" not in merged and loc_problem is not None:
            reason, reqs = loc_problem
            notes["parameter_sources"] = sources
            return _nv(reason, reqs, method=method, parameters=merged, details=notes)
        if "file_id" in merged and (file_ref is None or sources.get("file_id") != "location"):
            fid = merged["file_id"]
            if isinstance(fid, str) and fid:
                res = ctx.resolve_file({"file_id": fid})
                if not isinstance(res, FileRef):
                    reason, reqs = _resolution_problem(res, _short(repr(fid)))
                    notes["parameter_sources"] = sources
                    return _nv(reason, reqs, method=method, parameters=merged, details=notes)
                file_ref = res

    problems = _validate(schema, merged)
    problems += [f"Invalid parameter {_short(p)!r}: must be a finite number (NaN/Infinity are not accepted)"
                 for p in _non_finite(merged)]
    if problems:
        notes["parameter_sources"] = sources
        return _nv(f"Parameters for {method.method_id} are missing or invalid: {'; '.join(problems)}.",
                   problems, method=method, parameters=merged, details=notes)
    for k, spec in props.items():
        if k not in merged and "default" in spec:
            merged[k], sources[k] = json.loads(json.dumps(spec["default"])), "default"

    run_params = dict(merged)
    try:
        result = IMPLEMENTATIONS[method.method_id](run_params, ctx, file_ref)
    except NotVerifiable as exc:
        result = exc.to_result()
    except WorkForgeError as exc:
        result = MethodResult(status=S.NOT_VERIFIABLE, status_reason=f"{exc.code}: {_short(exc.message)}",
                              additional_requirements=[_requirement_for(exc.code)])
    except Exception as exc:  # noqa: BLE001
        log.exception("verification method %s failed", method.method_id)
        result = MethodResult(status=S.NOT_VERIFIABLE,
                              status_reason=f"verification_error: {type(exc).__name__}: {_short(exc)}",
                              additional_requirements=["Report this error; the method could not complete"])
    for k, v in run_params.items():  # values a method filled in (e.g. method-dependent default threshold)
        if k not in merged:
            merged[k], sources[k] = v, "default"
    details = dict(result.calculation_details)
    details.update(notes)
    details["parameter_sources"] = sources
    data_refs = list(result.data_references)
    if not data_refs and file_ref is not None:
        data_refs = [{"file_id": file_ref.file_id}]
    data_refs = [_wrp_ref(r, file_ref) for r in data_refs]
    if file_ref is not None:
        details.setdefault("file", {"file_id": file_ref.file_id, "name": file_ref.name, "sha256": file_ref.sha256})
    return _finalise(VerificationOutcome(
        method_id=method.method_id, method_version=method.version, parameters=merged,
        tested_proposition=result.tested_proposition, status=result.status, status_reason=result.status_reason,
        criteria=result.criteria, evidence=result.evidence, calculation_details=details,
        data_references=data_refs, limitations=result.limitations,
        additional_requirements=result.additional_requirements))


def _requirement_for(code: str) -> str:
    return {
        "unknown_column": "Use column names that exist in the table",
        "column_not_numeric": "Use a numeric column",
        "table_not_found": "Use a table_id that exists in the file",
        "sheet_not_found": "Use a sheet that exists in the workbook",
        "not_found": "Reference existing project data",
        "invalid_argument": "Correct the invalid parameter value",
    }.get(code, "Correct the parameters or the referenced data and verify again")
