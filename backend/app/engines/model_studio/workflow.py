"""Workflow structure: dependencies, field paths, parameter checks, binding resolution and validation.

Pure functions over ``WorkflowBody``. A step may only reference steps before it, so every valid workflow is a
DAG and the list order is a topological order.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError

from app.engines.statistics.common import col_key
from app.models.model_studio import (ParameterBinding, ParameterType, StepMetricBinding, StepOutputBinding,
                                     ValidationIssue, WorkflowBody, WorkflowParameter, WorkflowStep,
                                     WorkflowValidation)

from .catalogue import OPERATIONS, PLACEHOLDER_FILE_ID, OperationSpec

FILE_ID_RE = re.compile(r"^pfl_[0-9a-f]{16}$")
TEMPLATE_RE = re.compile(r"\$\{([a-z][a-z0-9_]{0,31})\}")


class BindingError(Exception):
    """A binding could not be resolved when the step was about to run."""

    def __init__(self, message: str, code: str = "binding_unresolved", target: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.target = target


# ---------------------------------------------------------------- dependencies
def step_dependencies(step: WorkflowStep) -> list[str]:
    """Earlier steps this step needs, in first-mention order (bindings, then ``after``)."""
    out: list[str] = []
    for b in step.bindings:
        if isinstance(b, (StepOutputBinding, StepMetricBinding)) and b.step not in out:
            out.append(b.step)
    for s in step.after:
        if s not in out:
            out.append(s)
    return out


# ---------------------------------------------------------------- field paths
def _segments(path: str) -> list[str | int]:
    return [int(p) if p.isdigit() else p for p in path.split(".")]


def set_path(doc: dict[str, Any], path: str, value: Any) -> None:
    """Set ``value`` at a dotted path. Missing object keys are created; a list index may address an existing item
    or append exactly one past the end. Raises ``BindingError`` (code ``invalid_target``) otherwise."""
    segs = _segments(path)
    cur: Any = doc
    for i, seg in enumerate(segs):
        last = i == len(segs) - 1
        nxt = None if last else segs[i + 1]
        if isinstance(seg, int):
            if not isinstance(cur, list):
                raise BindingError(f"'{path}': '{'.'.join(map(str, segs[:i])) or '(root)'}' is not a list",
                                   "invalid_target", path)
            if seg > len(cur):
                raise BindingError(f"'{path}': index {seg} is beyond the end of the list (length {len(cur)})",
                                   "invalid_target", path)
            if seg == len(cur):
                cur.append(value if last else ([] if isinstance(nxt, int) else {}))
            elif last:
                cur[seg] = value
            cur = cur[seg]
        else:
            if not isinstance(cur, dict):
                raise BindingError(f"'{path}': '{'.'.join(map(str, segs[:i])) or '(root)'}' is not an object",
                                   "invalid_target", path)
            if last:
                cur[seg] = value
            else:
                if cur.get(seg) is None:
                    cur[seg] = [] if isinstance(nxt, int) else {}
                cur = cur[seg]


# ---------------------------------------------------------------- parameters
def check_parameter_value(p: WorkflowParameter, value: Any) -> str | None:
    """None when ``value`` fits the parameter's type, else the reason."""
    t = p.type
    if t == ParameterType.file:
        return None if isinstance(value, str) and FILE_ID_RE.fullmatch(value) else "must be a project file id (pfl_...)"
    if t in (ParameterType.table, ParameterType.column, ParameterType.string):
        return None if isinstance(value, str) and value.strip() and len(value) <= 1024 else "must be a non-empty text"
    if t == ParameterType.columns:
        ok = isinstance(value, list) and value and all(isinstance(c, str) and c for c in value) \
            and len(set(value)) == len(value) and len(value) <= 200
        return None if ok else "must be a non-empty list of distinct column names"
    if t == ParameterType.boolean:
        return None if isinstance(value, bool) else "must be true or false"
    if t == ParameterType.integer:
        return None if isinstance(value, int) and not isinstance(value, bool) else "must be a whole number"
    if t == ParameterType.number:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))
        return None if ok else "must be a finite number"
    return "unknown parameter type"  # pragma: no cover


def _placeholder(p: WorkflowParameter) -> Any:
    """A type-correct stand-in, distinct per parameter (two column parameters must not look equal)."""
    return {ParameterType.file: PLACEHOLDER_FILE_ID, ParameterType.columns: [p.name], ParameterType.number: 1.0,
            ParameterType.integer: 1, ParameterType.boolean: True}.get(p.type, p.name)


def bind_parameters(params: list[WorkflowParameter], values: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Values for every parameter (run value, else default). Returns (bound, errors)."""
    known = {p.name: p for p in params}
    errors = [f"Unknown parameter '{k}'" for k in values if k not in known]
    bound: dict[str, Any] = {}
    for p in params:
        v = values.get(p.name, p.default)
        if v is None:
            errors.append(f"Parameter '{p.name}' needs a value (it has no default)")
            continue
        why = check_parameter_value(p, v)
        if why:
            errors.append(f"Parameter '{p.name}' {why}")
            continue
        bound[p.name] = v
    return bound, errors


def expand_metric_key(key: str, params: Mapping[str, Any]) -> str:
    def sub(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in params:
            raise BindingError(f"Metric key '{key}' uses parameter '{name}', which has no value", "binding_unresolved")
        v = params[name]
        if isinstance(v, (list, dict)):
            raise BindingError(f"Metric key '{key}': parameter '{name}' is a list", "binding_unresolved")
        return col_key(str(v))
    return TEMPLATE_RE.sub(sub, key)


# ---------------------------------------------------------------- binding resolution (run time)
StepState = Mapping[str, Mapping[str, Any]]  # step id -> {"outputs": {...}, "metrics": {...}}


def resolve_params(step: WorkflowStep, params: Mapping[str, Any], states: StepState) -> dict[str, Any]:
    """The step's request with every binding applied (raises ``BindingError``)."""
    doc = copy.deepcopy(step.params)
    for b in step.bindings:
        if isinstance(b, ParameterBinding):
            if b.parameter not in params:
                raise BindingError(f"Parameter '{b.parameter}' has no value", target=b.target)
            value = copy.deepcopy(params[b.parameter])
        elif isinstance(b, StepOutputBinding):
            state = states.get(b.step)
            if state is None or b.output not in state.get("outputs", {}):
                raise BindingError(f"Step '{b.step}' produced no output '{b.output}'", target=b.target)
            value = copy.deepcopy(state["outputs"][b.output])
            if value is None or value == []:
                raise BindingError(f"Output '{b.output}' of step '{b.step}' is empty", "binding_empty", b.target)
        else:
            key = expand_metric_key(b.metric_key, params)
            state = states.get(b.step)
            metrics = (state or {}).get("metrics", {})
            if key not in metrics:
                raise BindingError(f"The result of step '{b.step}' has no metric '{key}'", "metric_not_found",
                                   b.target)
            value = metrics[key]
            if value is None:
                raise BindingError(f"Metric '{key}' of step '{b.step}' is not computable (null); it cannot be used "
                                   "as an input", "metric_not_computable", b.target)
        set_path(doc, b.target, value)
    return doc


# ---------------------------------------------------------------- validation (save time)
def _loc(loc: tuple[Any, ...]) -> str | None:
    parts = [str(x) for x in loc if not (isinstance(x, str) and x in ("function-after", "function-before"))]
    return ".".join(parts) or None


def validation_issues(exc: ValidationError, step_id: str | None, prefix: str = "") -> list[ValidationIssue]:
    out = []
    for e in exc.errors(include_url=False)[:50]:
        field = _loc(tuple(e.get("loc", ())))
        if prefix:
            field = f"{prefix}.{field}" if field else prefix
        out.append(ValidationIssue(step_id=step_id, field=field, code="invalid_params", message=str(e.get("msg"))))
    return out


def _placeholder_variants(step: WorkflowStep, spec_of: Callable[[str], OperationSpec | None],
                          params_by_name: Mapping[str, WorkflowParameter]) -> list[list[tuple[str, Any]]]:
    """(target, stand-in) lists for the bound fields; list stand-ins are tried with one and two items, because
    some requests constrain list lengths (for example a correlation needs two variables)."""
    one: list[tuple[str, Any]] = []
    two: list[tuple[str, Any]] = []
    for b in step.bindings:
        if isinstance(b, ParameterBinding):
            p = params_by_name.get(b.parameter)
            if p is None:
                continue
            v = p.default if p.default is not None and check_parameter_value(p, p.default) is None \
                else _placeholder(p)
        elif isinstance(b, StepOutputBinding):
            src = spec_of(b.step)
            out = src.output(b.output) if src is not None else None
            v = out.placeholder if out is not None else None
        else:
            v = 1.0
        one.append((b.target, v))
        two.append((b.target, [f"{v[0]}_1", f"{v[0]}_2"] if isinstance(v, list) and len(v) == 1 else v))
    return [one, two] if one != two else [one]


def validate_workflow(body: WorkflowBody, operations: Mapping[str, OperationSpec] = OPERATIONS) -> WorkflowValidation:
    issues: list[ValidationIssue] = []
    notes: list[ValidationIssue] = []

    def err(code: str, message: str, step_id: str | None = None, field: str | None = None) -> None:
        issues.append(ValidationIssue(step_id=step_id, field=field, code=code, message=message))

    params_by_name: dict[str, WorkflowParameter] = {}
    for p in body.parameters:
        if p.name in params_by_name:
            err("duplicate_parameter", f"Parameter '{p.name}' is defined twice")
            continue
        params_by_name[p.name] = p
        if p.default is not None:
            why = check_parameter_value(p, p.default)
            if why:
                err("invalid_default", f"The default of parameter '{p.name}' {why}", field=p.name)

    seen: dict[str, OperationSpec | None] = {}
    used_params: set[str] = set()
    for step in body.steps:
        sid = step.id
        if sid in seen:
            err("duplicate_step", f"Step id '{sid}' is used twice", sid)
            continue
        spec = operations.get(step.operation)
        if spec is None:
            err("unknown_operation", f"Unknown operation '{step.operation}'", sid, "operation")
            seen[sid] = None
            continue
        targets: set[str] = set()
        structural_ok = True
        for b in step.bindings:
            if b.target in targets:
                err("duplicate_binding", f"Two bindings write to '{b.target}'", sid, b.target)
                structural_ok = False
            targets.add(b.target)
            if isinstance(b, ParameterBinding):
                used_params.add(b.parameter)
                if b.parameter not in params_by_name:
                    err("unknown_parameter", f"Binding uses parameter '{b.parameter}', which the workflow does not "
                                             "define", sid, b.target)
                    structural_ok = False
                continue
            if b.step not in seen:
                err("forward_reference", f"Binding refers to step '{b.step}', which is not an earlier step", sid,
                    b.target)
                structural_ok = False
                continue
            src = seen[b.step]
            if isinstance(b, StepOutputBinding):
                if src is not None and src.output(b.output) is None:
                    err("unknown_output", f"Operation '{src.id}' (step '{b.step}') has no output '{b.output}'; "
                                          f"outputs: {', '.join(o.name for o in src.outputs)}", sid, b.target)
                    structural_ok = False
            else:
                if src is not None and src.record_kind != "result":
                    err("no_metrics", f"Step '{b.step}' ({src.label}) does not store a results-index result, so it "
                                      "has no metrics to bind", sid, b.target)
                    structural_ok = False
                for name in TEMPLATE_RE.findall(b.metric_key):
                    used_params.add(name)
                    if name not in params_by_name:
                        err("unknown_parameter", f"Metric key uses parameter '{name}', which the workflow does not "
                                                 "define", sid, b.target)
                        structural_ok = False
                notes.append(ValidationIssue(step_id=sid, field=b.target, code="checked_at_run_time",
                                             message=f"Metric '{b.metric_key}' of step '{b.step}' is looked up when "
                                                     "the workflow runs; the run fails this step if it is missing "
                                                     "or not computable"))
        for a in step.after:
            if a not in seen:
                err("forward_reference", f"'after' refers to step '{a}', which is not an earlier step", sid, "after")
                structural_ok = False
        seen[sid] = spec
        if not structural_ok:
            continue
        # Schema validation with type-correct stand-ins for bound fields.
        best: list[ValidationIssue] | None = None
        for variant in _placeholder_variants(step, lambda s: seen.get(s), params_by_name):
            doc = copy.deepcopy(step.params)
            try:
                for target, value in variant:
                    set_path(doc, target, value)
            except BindingError as e:
                best = [ValidationIssue(step_id=sid, field=e.target, code=e.code, message=e.message)]
                break
            try:
                spec.params_model.model_validate(doc)
                best = []
                break
            except ValidationError as exc:
                found = validation_issues(exc, sid)
                if best is None:
                    best = found
        standins = {b.target for b in step.bindings if not (
            isinstance(b, ParameterBinding) and b.parameter in params_by_name
            and params_by_name[b.parameter].default is not None)}
        for issue in best or []:
            if issue.field and any(issue.field == t or issue.field.startswith(t + ".") for t in standins):
                notes.append(issue.model_copy(update={
                    "code": "checked_at_run_time",
                    "message": f"Bound field checked with a stand-in value ({issue.message}); it is validated with "
                               "the real value when the step runs"}))
            else:
                issues.append(issue)
        best = [i for i in issues if i.step_id == sid]
        bound_targets = [b.target for b in step.bindings if not isinstance(b, StepMetricBinding)]
        if bound_targets and not best:
            notes.append(ValidationIssue(step_id=sid, field=None, code="checked_at_run_time",
                                         message="Bound fields (" + ", ".join(bound_targets) + ") were checked with "
                                                 "stand-in values; the request is validated again with the real "
                                                 "values when the step runs"))
    for name in params_by_name:
        if name not in used_params:
            notes.append(ValidationIssue(step_id=None, field=name, code="unused_parameter",
                                         message=f"Parameter '{name}' is not used by any step"))
    return WorkflowValidation(valid=not issues, issues=issues, notes=notes)
