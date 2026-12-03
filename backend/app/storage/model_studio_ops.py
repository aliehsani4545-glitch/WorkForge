"""Executors: how a workflow step calls an engine, in process, inside the workflow's own job.

Each engine service exposes ``start*`` methods that run prechecks synchronously and then submit the job body to
the job manager. A workflow step must not submit a child job (a workflow waiting for a child would hold one of
the job pool's workers, and cancelling the workflow would not cancel the child). So each call uses a shallow
copy of the service whose job runner executes the body immediately, in the workflow's thread, with the step's
context (shared cancellation, progress mapped into the step's slice). The engine's prechecks, job body, storage
and audit are exactly those of a direct run; the engine stores its own result:

* Statistics, Simulation, Optimization and Graph store an ``AnalysisResult`` in the results index;
* Data Intelligence, Rules, Scheduling and Workbook X-Ray store records in their own tables. Model Studio never
  writes a results-index row on their behalf; the run links to their records and copies a few key figures.

Note for maintainers: this relies on every service keeping its job runner in ``self._jobs`` (true for all
services today). The quality record is read back by id from ``data_quality_records`` (read only), because
``QualityService`` has no get-by-id.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from app.core.errors import NotFoundError
from app.engines.model_studio import OperationSpec, StepContext, StepOutcome
from app.engines.model_studio.catalogue import (QualityStepParams, ScheduleSolveParams, TemplateSolveParams,
                                                XRayStepParams)
from app.models.common import Job, JobStatus
from app.models.data_quality import DataQualityRecord, DataQualityRequest
from app.models.graph import GraphAnalysisRequest, GraphBuildRequest
from app.models.model_studio import StepOutputRef
from app.models.optimization import OptimizeRequest
from app.models.results import InputRef
from app.models.rules import RuleRunRequest
from app.models.scheduling import ScheduleRunRequest, SolveStatus
from app.models.simulation import SimulationRunRequest
from app.models.statistics import StatisticsRequest
from app.models.xray import XRayRequest
from app.storage.timeutil import utcnow

if TYPE_CHECKING:
    from app.core.services import Services

SEVERE = ("medium", "high", "critical")
NUMERIC_TYPES = ("integer", "float")


class _InlineJobs:
    """A job runner that runs the submitted body at once, in the calling thread, with the given context."""

    def __init__(self, ctx: StepContext) -> None:
        self._ctx = ctx

    def submit(self, kind: str, fn: Callable[[Any], Any], project_id: str | None = None) -> Job:
        result = fn(self._ctx)
        return Job(id="inline", kind=kind, project_id=project_id, status=JobStatus.succeeded, created_at=utcnow(),
                   result=result)


def _inline(service: Any, ctx: StepContext) -> Any:
    clone = copy.copy(service)
    clone._jobs = _InlineJobs(ctx)
    return clone


class StepExecutor:
    """Calls the engine of one operation for one project (``__call__`` is the runner's ``Executor``)."""

    def __init__(self, engines: Callable[[], Services], project_id: str) -> None:
        self._engines = engines
        self._pid = project_id

    def __call__(self, spec: OperationSpec, request: BaseModel, ctx: StepContext) -> StepOutcome:
        handler = getattr(self, "_" + spec.id.replace(".", "_"))
        return handler(request, ctx)

    # ------------------------------------------------------------- results-index engines
    def _from_result(self, result_id: str, extra_outputs: dict[str, Any] | None = None) -> StepOutcome:
        res = self._engines().results.get_result(self._pid, result_id)
        return StepOutcome(
            record=StepOutputRef(kind="result", ref=res.id), result_status=res.status.value, summary=res.summary,
            outputs={"result_id": res.id, **(extra_outputs or {})},
            metrics={m.key: m.value for m in res.metrics},
            inputs=[InputRef(kind="result", ref=res.id, fingerprint=res.provenance.input_fingerprint,
                             label=res.title[:300])] + list(res.provenance.inputs))

    def _statistics_analyze(self, req: StatisticsRequest, ctx: StepContext) -> StepOutcome:
        job = _inline(self._engines().statistics, ctx).start(self._pid, req)
        return self._from_result(job.result["result_id"])

    def _simulation_run(self, req: SimulationRunRequest, ctx: StepContext) -> StepOutcome:
        job = _inline(self._engines().simulation, ctx).start_run(self._pid, req)
        return self._from_result(job.result["result_id"])

    def _optimization_solve(self, req: OptimizeRequest, ctx: StepContext) -> StepOutcome:
        job = _inline(self._engines().optimization, ctx).start_solve(self._pid, req)
        return self._from_result(job.result["result_id"])

    def _optimization_solve_template(self, p: TemplateSolveParams, ctx: StepContext) -> StepOutcome:
        e = self._engines()
        ctx.report(0.0, "Building the template model")
        built = e.optimization.build_template(self._pid, p.template)
        ctx.check_cancelled()
        req = OptimizeRequest(model=built.model, solver=p.solver, analysis=p.analysis)
        job = _inline(e.optimization, ctx).start_solve(self._pid, req)
        return self._from_result(job.result["result_id"])

    def _graph_build(self, req: GraphBuildRequest, ctx: StepContext) -> StepOutcome:
        job = _inline(self._engines().graph, ctx).start_build(self._pid, req)
        return self._from_result(job.result["result_id"])

    def _graph_analyze(self, req: GraphAnalysisRequest, ctx: StepContext) -> StepOutcome:
        job = _inline(self._engines().graph, ctx).start_analysis(self._pid, req)
        return self._from_result(job.result["result_id"])

    # ------------------------------------------------------------- engines with their own records
    def _quality_record(self, quality_id: str) -> DataQualityRecord:
        with self._engines().project_dbs.connect(self._pid) as conn:
            row = conn.execute("SELECT record FROM data_quality_records WHERE id = ?", (quality_id,)).fetchone()
        if row is None:  # pragma: no cover - the record was written by the call just before
            raise NotFoundError("Quality record not found", code="quality_record_not_found")
        return DataQualityRecord.model_validate_json(row["record"])

    def _data_quality_profile(self, p: QualityStepParams, ctx: StepContext) -> StepOutcome:
        req = DataQualityRequest(**p.model_dump(exclude={"file_id"}))
        job = _inline(self._engines().quality, ctx).start_quality(self._pid, p.file_id, req)
        rec = self._quality_record(job.result["quality_id"])
        rep = rec.report
        numeric = [c.name for c in rep.columns if c.inferred_type.value in NUMERIC_TYPES]
        flagged: set[str] = set()
        for f in rep.findings:
            if f.severity in SEVERE or f.category == "constant_column":
                flagged.update(f.columns)
        clean = [c for c in numeric if c not in flagged]
        counts = {s: sum(1 for f in rep.findings if f.severity == s) for s in ("critical", "high", "medium", "low",
                                                                                   "info")}
        figures: dict[str, Any] = {"rows": rep.row_count, "columns": rep.column_count,
                                   "complete_rows": rep.complete_row_count,
                                   "duplicate_rows": rep.duplicates.duplicate_row_count,
                                   **{f"findings_{k}": v for k, v in counts.items()},
                                   "numeric_columns": len(numeric), "clean_numeric_columns": len(clean)}
        summary = (f"{rep.row_count} rows, {rep.column_count} columns, {len(rep.findings)} findings; "
                   f"{len(clean)} of {len(numeric)} numeric columns not flagged")
        return StepOutcome(
            record=StepOutputRef(kind="quality_record", ref=rec.quality_id), result_status="completed",
            summary=summary, figures=figures,
            outputs={"quality_id": rec.quality_id, "columns": [c.name for c in rep.columns],
                     "numeric_columns": numeric, "clean_numeric_columns": clean},
            inputs=[InputRef(kind="file", ref=p.file_id, fingerprint=rec.sha256, label=f"table {p.table_id}"[:300])])

    def _rules_run(self, req: RuleRunRequest, ctx: StepContext) -> StepOutcome:
        e = self._engines()
        job = _inline(e.rules, ctx).start_run(self._pid, req)
        run = e.rules.get_run(self._pid, job.result["run_id"])
        figures = {"rules": len(run.results), "rules_passed": run.rules_passed, "rules_violated": run.rules_violated,
                   "rules_errored": run.rules_errored, "hard_violations": run.hard_violations,
                   "soft_penalty": run.soft_penalty}
        return StepOutcome(
            record=StepOutputRef(kind="rule_run", ref=run.run_id),
            result_status="partial" if run.rules_errored else "completed",
            summary=(f"{len(run.results)} rules: {run.rules_passed} passed, {run.rules_violated} violated, "
                     f"{run.rules_errored} could not be evaluated; {run.hard_violations} hard violations"),
            figures=figures, outputs={"run_id": run.run_id},
            inputs=[InputRef(kind="file", ref=f, fingerprint=h) for f, h in sorted(run.data_fingerprints.items())])

    def _scheduling_solve(self, p: ScheduleSolveParams, ctx: StepContext) -> StepOutcome:
        e = self._engines()
        model = e.scheduling.get_model(self._pid, p.model_id)
        req = ScheduleRunRequest(problem=model.problem, scenarios=model.scenarios if p.include_scenarios else [],
                                 solver=p.solver, analyze_resilience=p.analyze_resilience)
        job = _inline(e.scheduling, ctx).start_run(self._pid, req)
        run = e.scheduling.get_run(self._pid, job.result["run_id"])
        b = run.baseline
        status = {SolveStatus.optimal: "completed", SolveStatus.feasible: "completed",
                  SolveStatus.infeasible: "infeasible"}.get(b.status, "not_computable")
        figures = {"solve_status": b.status.value, "assignments": len(b.assignments),
                   "coverage_shortfall_cells": len(b.coverage_shortfalls),
                   "max_abs_deviation": b.fairness.max_abs_deviation if b.fairness else None,
                   "scenarios": len(run.scenarios), "model_version": model.version}
        return StepOutcome(
            record=StepOutputRef(kind="schedule_run", ref=run.id), result_status=status,
            summary=f"{model.name} v{model.version}: {b.status.value}, {len(b.assignments)} assignments",
            figures=figures, outputs={"run_id": run.id},
            inputs=[InputRef(kind="model", ref=model.id, fingerprint=run.problem_fingerprint,
                             label=f"{model.name} (version {model.version})"[:300])])

    def _workbook_xray(self, p: XRayStepParams, ctx: StepContext) -> StepOutcome:
        e = self._engines()
        req = XRayRequest(**p.model_dump(exclude={"file_id"}))
        job = _inline(e.xray, ctx).start_xray(self._pid, p.file_id, req)
        xray_id = job.result["xray_id"]
        rec = e.xray.latest(self._pid, p.file_id)
        if rec.xray_id != xray_id:  # another X-Ray of the same file finished in between
            raise NotFoundError("The X-Ray record of this step was superseded before it could be read",
                                code="xray_record_superseded")
        x = rec.xray
        figures = {"formulas": x.formula_count, "formulas_truncated": x.formulas_truncated,
                   "inconsistencies": len(x.inconsistencies), "cycles": len(x.cycles),
                   "broken_references": len(x.broken_references)}
        return StepOutcome(
            record=StepOutputRef(kind="xray_record", ref=xray_id),
            result_status="partial" if x.formulas_truncated else "completed",
            summary=(f"{x.formula_count} formulas, {len(x.inconsistencies)} inconsistencies, {len(x.cycles)} cycles, "
                     f"{len(x.broken_references)} broken references"),
            figures=figures, outputs={"xray_id": xray_id},
            inputs=[InputRef(kind="file", ref=p.file_id, fingerprint=rec.sha256)])
