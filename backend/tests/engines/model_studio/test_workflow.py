"""Model Studio engine: validation (per-step issues, stand-ins for bound fields), field paths, parameters, and the
runner (order, bindings, failure propagation, cancellation, run status) with injected executors."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from pydantic import BaseModel

from app.core.errors import ValidationFailed
from app.engines.model_studio import (TEMPLATES, BindingError, StepOutcome, bind_parameters, expand_metric_key,
                                      run_workflow, set_path, validate_workflow)
from app.engines.model_studio.catalogue import OperationSpec, OutputSpec
from app.jobs.context import JobCancelled, JobContext
from app.models.common import ApiModel
from app.models.model_studio import RunStatus, StepOutputRef, StepStatus, WorkflowBody


def body(steps: list[dict[str, Any]], parameters: list[dict[str, Any]] | None = None) -> WorkflowBody:
    return WorkflowBody.model_validate({"name": "W", "parameters": parameters or [], "steps": steps})


def ctx(event: threading.Event | None = None, reports: list | None = None) -> JobContext:
    sink = (lambda p, m: reports.append((p, m))) if reports is not None else (lambda p, m: None)
    return JobContext("job_test", event or threading.Event(), sink)


# ---------------------------------------------------------------- validation
def test_templates_are_valid():
    for t in TEMPLATES.values():
        v = validate_workflow(t.workflow)
        assert v.valid, (t.id, v.issues)


def test_per_step_schema_errors_with_field_paths():
    v = validate_workflow(body([
        {"id": "a", "operation": "statistics.analyze",
         "params": {"file_id": "pfl_0123456789abcdef", "table_id": "data", "analysis": "nonsense"}},
        {"id": "b", "operation": "statistics.analyze",
         "params": {"file_id": "bad", "table_id": "data", "analysis": "correlation", "variables": ["x"]}},
    ]))
    assert not v.valid
    by_step = {(i.step_id, i.field) for i in v.issues}
    assert ("a", "analysis") in by_step
    assert ("b", "file_id") in by_step
    # A model-level rule (role counts) is reported without a field path.
    v = validate_workflow(body([{"id": "c", "operation": "statistics.analyze", "params": {
        "file_id": "pfl_0123456789abcdef", "table_id": "data", "analysis": "correlation", "variables": ["x"]}}]))
    assert [(i.step_id, i.field) for i in v.issues] == [("c", None)]
    assert "correlation needs between 2 and 30 variables" in v.issues[0].message


def test_structural_errors():
    v = validate_workflow(body([
        {"id": "a", "operation": "nope.op"},
        {"id": "b", "operation": "graph.analyze", "params": {"params": {"analysis": "components"}},
         "bindings": [{"source": "step_output", "target": "graph_result_id", "step": "c", "output": "result_id"}]},
        {"id": "c", "operation": "graph.build", "params": {}},
        {"id": "c", "operation": "graph.build", "params": {}},
        {"id": "d", "operation": "graph.analyze", "params": {"params": {"analysis": "components"}},
         "bindings": [{"source": "step_output", "target": "graph_result_id", "step": "b", "output": "nope"},
                      {"source": "parameter", "target": "x", "parameter": "missing"}]},
    ]))
    codes = {(i.step_id, i.code) for i in v.issues}
    assert {("a", "unknown_operation"), ("b", "forward_reference"), ("c", "duplicate_step"),
            ("d", "unknown_output"), ("d", "unknown_parameter")} <= codes


def test_metric_binding_needs_a_results_index_step():
    v = validate_workflow(body([
        {"id": "q", "operation": "data_quality.profile", "params": {"file_id": "pfl_0123456789abcdef",
                                                                    "table_id": "data"}},
        {"id": "s", "operation": "simulation.run", "params": TEMPLATES["descriptive_then_monte_carlo"]
         .workflow.steps[1].params,
         "bindings": [{"source": "step_metric", "target": "definition.variables.0.distribution.mean", "step": "q",
                       "metric_key": "x.mean"}]},
    ]))
    assert [i.code for i in v.issues] == ["no_metrics"]


def test_bound_list_field_is_validated_with_one_and_two_items():
    # A correlation needs two variables: the stand-in list is retried with two items, so the binding is accepted.
    steps = [
        {"id": "q", "operation": "data_quality.profile", "params": {"file_id": "pfl_0123456789abcdef",
                                                                    "table_id": "data"}},
        {"id": "c", "operation": "statistics.analyze",
         "params": {"file_id": "pfl_0123456789abcdef", "table_id": "data", "analysis": "correlation"},
         "bindings": [{"source": "step_output", "target": "variables", "step": "q",
                       "output": "clean_numeric_columns"}]}]
    assert validate_workflow(body(steps)).valid
    # A distribution analysis accepts exactly one variable: the one-item stand-in passes.
    steps[1]["params"]["analysis"] = "distribution"
    assert validate_workflow(body(steps)).valid


def test_parameter_defaults_and_values():
    params = body([{"id": "a", "operation": "rules.run"}], [
        {"name": "f", "type": "file"}, {"name": "n", "type": "number", "default": 1.5},
        {"name": "cols", "type": "columns", "default": ["a", "a"]}]).parameters
    v = validate_workflow(body([{"id": "a", "operation": "rules.run"}],
                               [p.model_dump() for p in params]))
    assert [i.code for i in v.issues] == ["invalid_default"]
    bound, errors = bind_parameters(params[:2], {"f": "pfl_0123456789abcdef", "zzz": 1})
    assert bound == {"f": "pfl_0123456789abcdef", "n": 1.5} and errors == ["Unknown parameter 'zzz'"]
    _, errors = bind_parameters(params[:2], {"n": True})
    assert "Parameter 'f' needs a value (it has no default)" in errors and "Parameter 'n' must be a finite number" in errors


def test_set_path_and_metric_keys():
    doc: dict[str, Any] = {"definition": {"variables": [{"distribution": {}}]}, "variables": []}
    set_path(doc, "definition.variables.0.distribution.mean", 3)
    set_path(doc, "variables.0", "Hours")
    set_path(doc, "new.inner", True)
    assert doc == {"definition": {"variables": [{"distribution": {"mean": 3}}]}, "variables": ["Hours"],
                   "new": {"inner": True}}
    with pytest.raises(BindingError):
        set_path(doc, "variables.5", "x")
    with pytest.raises(BindingError):
        set_path(doc, "new.inner.deeper", 1)
    assert expand_metric_key("${col}.mean", {"col": "Hours"}) == "Hours.mean"
    assert expand_metric_key("${col}.mean", {"col": "Work hours"}).startswith("Work_hours-h")


# ---------------------------------------------------------------- runner with fake engines
class Echo(ApiModel):
    value: float = 0.0
    fail: bool = False
    items: list[str] = []


def _ops() -> dict[str, OperationSpec]:
    out = (OutputSpec("value", "value", "the value", 1.0), OutputSpec("items", "columns", "items", ["a"]))
    return {"fake.echo": OperationSpec("fake.echo", "fake", "Echo", "", Echo, "result", out)}


class FakeEngine:
    def __init__(self, cancel_on: str | None = None, event: threading.Event | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.cancel_on, self.event = cancel_on, event

    def __call__(self, spec: OperationSpec, req: BaseModel, sctx: Any) -> StepOutcome:
        assert isinstance(req, Echo)
        n = len(self.calls)
        self.calls.append((spec.id, req.model_dump()))
        sctx.report(0.5, "half")
        if self.cancel_on is not None and req.items == [self.cancel_on]:
            self.event.set()
            sctx.check_cancelled()
        if req.fail:
            raise ValidationFailed("engine said no", code="engine_error")
        return StepOutcome(record=StepOutputRef(kind="result", ref=f"RES-{n}"), result_status="completed",
                           outputs={"value": req.value * 2, "items": req.items}, metrics={"m.double": req.value * 2,
                                                                                          "m.none": None})


def _step(sid: str, params: dict[str, Any] | None = None, bindings: list | None = None, after: list | None = None):
    return {"id": sid, "operation": "fake.echo", "params": params or {}, "bindings": bindings or [],
            "after": after or []}


def test_runner_order_bindings_and_progress():
    b = body([
        _step("a", {"value": 2}),
        _step("b", bindings=[{"source": "step_output", "target": "value", "step": "a", "output": "value"}]),
        _step("c", bindings=[{"source": "step_metric", "target": "value", "step": "b", "metric_key": "m.double"},
                             {"source": "parameter", "target": "items", "parameter": "names"}]),
    ], [{"name": "names", "type": "columns"}])
    eng, reports = FakeEngine(), []
    out = run_workflow(b, {"names": ["x", "y"]}, eng, ctx(reports=reports), operations=_ops())
    assert [c[1]["value"] for c in eng.calls] == [2, 4, 8]
    assert eng.calls[2][1]["items"] == ["x", "y"]
    assert out.status == RunStatus.completed and out.explanation is None
    assert [s.status for s in out.steps] == [StepStatus.succeeded] * 3
    assert out.steps[2].depends_on == ["b"] and out.steps[2].resolved_params == {"value": 8, "items": ["x", "y"]}
    progress = [p for p, _ in reports if p is not None]
    assert progress == sorted(progress) and progress[-1] <= 1.0
    assert ("Step 1: half" in [m for _, m in reports])


def test_failure_skips_dependents_and_independent_steps_continue():
    b = body([
        _step("a", {"fail": True}),
        _step("b", bindings=[{"source": "step_output", "target": "value", "step": "a", "output": "value"}]),
        _step("c", {"value": 1}),
        _step("d", after=["b"]),
        _step("e", bindings=[{"source": "step_metric", "target": "value", "step": "c", "metric_key": "m.none"}]),
    ])
    eng = FakeEngine()
    out = run_workflow(b, {}, eng, ctx(), operations=_ops())
    st = {s.step_id: s for s in out.steps}
    assert st["a"].status == StepStatus.failed and st["a"].error.code == "engine_error"
    assert st["b"].status == StepStatus.skipped and st["b"].error.details == {"blocked_by": ["a"]}
    assert st["d"].status == StepStatus.skipped  # transitively, through 'after'
    assert st["c"].status == StepStatus.succeeded
    assert st["e"].status == StepStatus.failed and st["e"].error.code == "metric_not_computable"
    assert [c[1]["value"] for c in eng.calls] == [0.0, 1]  # a and c only
    assert out.status == RunStatus.partial and "step 'a' failed" in out.explanation


def test_all_failed_is_failed_and_invalid_resolved_request_is_reported():
    b = body([_step("a", bindings=[{"source": "parameter", "target": "value", "parameter": "p"}])],
             [{"name": "p", "type": "string"}])
    out = run_workflow(b, {"p": "not a number"}, FakeEngine(), ctx(), operations=_ops())
    assert out.status == RunStatus.failed
    assert out.steps[0].error.code == "invalid_params" and "value" in out.steps[0].error.message


def test_cancellation_inside_a_step_stops_the_run():
    ev = threading.Event()
    b = body([_step("a", {"value": 1}), _step("b", {"items": ["stop"]}), _step("c", {"value": 3})])
    eng = FakeEngine(cancel_on="stop", event=ev)
    out = run_workflow(b, {}, eng, ctx(ev), operations=_ops())
    assert [s.status for s in out.steps] == [StepStatus.succeeded, StepStatus.cancelled, StepStatus.cancelled]
    assert len(eng.calls) == 2 and out.status == RunStatus.cancelled


def test_cancellation_between_steps():
    ev = threading.Event()
    b = body([_step("a", {"value": 1}), _step("b", {"value": 2})])
    calls = []

    def engine(spec, req, sctx):
        calls.append(req.value)
        ev.set()  # requested after the first step finished
        return StepOutcome(record=StepOutputRef(kind="result", ref="RES-x"), result_status="completed")

    out = run_workflow(b, {}, engine, ctx(ev), operations=_ops())
    assert calls == [1] and out.status == RunStatus.cancelled
    assert [s.status for s in out.steps] == [StepStatus.succeeded, StepStatus.cancelled]


def test_unexpected_engine_error_is_contained():
    def engine(spec, req, sctx):
        raise RuntimeError("boom")

    out = run_workflow(body([_step("a"), _step("b")]), {}, engine, ctx(), operations=_ops())
    assert [s.error.code for s in out.steps] == ["internal_error", "internal_error"]
    assert out.status == RunStatus.failed


def test_non_completed_result_makes_the_run_partial():
    def engine(spec, req, sctx):
        return StepOutcome(record=StepOutputRef(kind="result", ref="RES-x"), result_status="not_computable")

    out = run_workflow(body([_step("a")]), {}, engine, ctx(), operations=_ops())
    assert out.status == RunStatus.partial and "not_computable" in out.explanation


def test_job_cancelled_type_is_what_engines_raise():
    # The runner relies on engines raising JobCancelled through the step context.
    ev = threading.Event()
    ev.set()
    with pytest.raises(JobCancelled):
        ctx(ev).check_cancelled()
