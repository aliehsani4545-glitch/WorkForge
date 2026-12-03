"""Workflow execution order, failure propagation, cancellation and run status.

``run_workflow`` walks the steps in list order (a topological order, see ``workflow``). For each step it

1. stops when cancellation was requested (this and every later step become ``cancelled``);
2. skips the step when a step it depends on (through a binding or ``after``) did not succeed, so a failure stops
   its dependents while independent later steps still run;
3. resolves the bindings, validates the resolved request against the operation's model and calls the executor
   with a step context that shares the job's cancellation and maps progress into the step's slice.

The executor (the engine call) is injected, so the orchestration is testable without any engine.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from app.core.errors import WorkForgeError
from app.jobs.context import JobCancelled
from app.models.common import ErrorBody
from app.models.model_studio import RunStatus, StepOutputRef, StepRun, StepStatus, WorkflowBody
from app.models.results import InputRef
from app.storage.timeutil import utcnow

from .catalogue import OPERATIONS, OperationSpec
from .workflow import BindingError, resolve_params, step_dependencies, validation_issues

log = logging.getLogger("workforge.model_studio")


class ParentContext(Protocol):
    job_id: str

    @property
    def cancelled(self) -> bool: ...

    def check_cancelled(self) -> None: ...

    def report(self, progress: float | None = None, message: str | None = None) -> None: ...

    def sleep(self, seconds: float) -> None: ...


class StepContext:
    """What an engine call sees: the job's cancellation, and progress mapped into [lo, hi] of the whole run."""

    def __init__(self, parent: ParentContext, lo: float, hi: float, label: str) -> None:
        self.job_id = parent.job_id
        self._parent = parent
        self._lo, self._hi, self._label = lo, hi, label

    @property
    def cancelled(self) -> bool:
        return self._parent.cancelled

    def check_cancelled(self) -> None:
        self._parent.check_cancelled()

    def sleep(self, seconds: float) -> None:
        self._parent.sleep(seconds)

    def report(self, progress: float | None = None, message: str | None = None) -> None:
        p = None if progress is None else self._lo + (self._hi - self._lo) * min(1.0, max(0.0, float(progress)))
        self._parent.report(p, f"{self._label}: {message}" if message else None)


@dataclass
class StepOutcome:
    record: StepOutputRef
    result_status: str | None
    summary: str | None = None
    figures: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    inputs: list[InputRef] = field(default_factory=list)


Executor = Callable[[OperationSpec, BaseModel, StepContext], StepOutcome]


@dataclass
class RunOutcome:
    steps: list[StepRun]
    status: RunStatus
    explanation: str | None
    outcomes: dict[str, StepOutcome]


def initial_steps(body: WorkflowBody, operations: Mapping[str, OperationSpec] = OPERATIONS) -> list[StepRun]:
    out = []
    for s in body.steps:
        spec = operations.get(s.operation)
        out.append(StepRun(step_id=s.id, title=s.title or (spec.label if spec else s.operation), operation=s.operation,
                           module=spec.module if spec else "unknown", status=StepStatus.pending,
                           depends_on=step_dependencies(s)))
    return out


def aggregate_status(steps: list[StepRun]) -> tuple[RunStatus, str | None]:
    if any(s.status == StepStatus.cancelled for s in steps):
        done = sum(s.status == StepStatus.succeeded for s in steps)
        return RunStatus.cancelled, f"Cancelled after {done} of {len(steps)} step(s) succeeded."
    ok = [s for s in steps if s.status == StepStatus.succeeded]
    if not ok:
        return RunStatus.failed, "No step produced a result."
    problems = []
    for s in steps:
        if s.status == StepStatus.failed:
            problems.append(f"step '{s.step_id}' failed ({s.error.code if s.error else 'error'})")
        elif s.status == StepStatus.skipped:
            problems.append(f"step '{s.step_id}' was skipped because a step it depends on did not succeed")
        elif s.status == StepStatus.succeeded and s.result_status != "completed":
            problems.append(f"the result of step '{s.step_id}' is {s.result_status or 'of unknown status'}")
    if not problems:
        return RunStatus.completed, None
    return RunStatus.partial, ("Partial: " + "; ".join(problems) + ".")[:4000]


def run_workflow(body: WorkflowBody, params: Mapping[str, Any], execute: Executor, parent: ParentContext, *,
                 on_change: Callable[[list[StepRun]], None] = lambda _s: None,
                 operations: Mapping[str, OperationSpec] = OPERATIONS) -> RunOutcome:
    steps = initial_steps(body, operations)
    by_id = {s.step_id: s for s in steps}
    states: dict[str, dict[str, Any]] = {}
    outcomes: dict[str, StepOutcome] = {}
    n = len(body.steps)

    def cancel_rest(start: int) -> None:
        for s in steps[start:]:
            if s.status in (StepStatus.pending, StepStatus.running):
                s.status = StepStatus.cancelled
                s.finished_at = s.finished_at or utcnow()

    for i, step in enumerate(body.steps):
        run = by_id[step.id]
        if parent.cancelled:
            cancel_rest(i)
            break
        blocked = [d for d in run.depends_on if by_id[d].status != StepStatus.succeeded]
        if blocked:
            run.status = StepStatus.skipped
            run.error = ErrorBody(code="dependency_not_succeeded",
                                  message=f"Not run: step(s) {', '.join(blocked)} did not succeed",
                                  details={"blocked_by": blocked})
            on_change(steps)
            continue
        spec = operations[step.operation]
        run.status, run.started_at = StepStatus.running, utcnow()
        parent.report(i / n, f"Step {i + 1} of {n}: {run.title}")
        on_change(steps)
        try:
            resolved = resolve_params(step, params, states)
            run.resolved_params = resolved
            try:
                request = spec.params_model.model_validate(resolved)
            except ValidationError as exc:
                found = validation_issues(exc, step.id)
                raise WorkForgeError("The resolved request is not valid: " + "; ".join(
                    f"{x.field or '(request)'}: {x.message}" for x in found[:5]), code="invalid_params",
                    details=[x.model_dump() for x in found]) from None
            outcome = execute(spec, request, StepContext(parent, i / n, (i + 1) / n, f"Step {i + 1}"))
        except JobCancelled:
            run.status, run.finished_at = StepStatus.cancelled, utcnow()
            cancel_rest(i + 1)
            break
        except BindingError as exc:
            run.status, run.finished_at = StepStatus.failed, utcnow()
            run.error = ErrorBody(code=exc.code, message=exc.message, details={"target": exc.target})
        except WorkForgeError as exc:
            run.status, run.finished_at = StepStatus.failed, utcnow()
            run.error = ErrorBody(code=exc.code, message=exc.message, details=_json_safe(exc.details))
        except Exception as exc:  # noqa: BLE001 - one failing engine must not lose the other steps' results
            log.exception("Workflow step %s (%s) failed", step.id, step.operation, exc_info=exc)
            run.status, run.finished_at = StepStatus.failed, utcnow()
            run.error = ErrorBody(code="internal_error", message="The step failed with an unexpected error",
                                  details={"type": type(exc).__name__})
        else:
            run.status, run.finished_at = StepStatus.succeeded, utcnow()
            run.record, run.result_status = outcome.record, outcome.result_status
            run.summary = outcome.summary[:4000] if outcome.summary else None
            run.figures = dict(outcome.figures)
            run.outputs = {**outcome.outputs}
            states[step.id] = {"outputs": outcome.outputs, "metrics": outcome.metrics}
            outcomes[step.id] = outcome
        on_change(steps)
    status, explanation = aggregate_status(steps)
    return RunOutcome(steps=steps, status=status, explanation=explanation, outcomes=outcomes)


def _json_safe(value: Any) -> Any:
    import json
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)
