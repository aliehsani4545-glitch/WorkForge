"""Model Studio storage and jobs.

* ``workflows`` hold saved, editable workflow definitions. Every save is validated (422 with per-step issues when
  invalid); an update replaces the record and bumps ``version`` (optimistic concurrency with
  ``expected_version``); delete is a hard delete (refused while a run is in progress) and removes the workflow's
  run records. Results already stored in the results index are kept (they are immutable).
* ``workflow_runs`` hold one record per run with per-step status, updated while the run executes, plus a snapshot
  of the workflow version that ran.
* A run is a job (``model_studio.run``). Steps call the engines in process (``model_studio_ops``). When the run
  ends (completed, partial, failed or cancelled) it is stored in the results index as module ``model_studio``,
  kind ``workflow_run``: provenance lists every step's stored output, the workflow id and version, the snapshot
  and the bound parameters. Its ``input_fingerprint`` hashes the definition, the bound parameters and the
  fingerprints of the data the steps read (not the step result ids), so re-running the same workflow on the same
  data with the same seeds gives the same fingerprint.

Failure policy: a failed step skips every step that depends on it (through a binding or ``after``); independent
later steps still run. A cancelled run records what finished and marks the rest cancelled.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from app.core.errors import ConflictError, NotFoundError, ValidationFailed, WorkForgeError
from app.engines.model_studio import (ENGINE_VERSION, OPERATIONS, TEMPLATES, RunOutcome, bind_parameters,
                                      initial_steps, run_workflow, validate_workflow)
from app.jobs.context import JobCancelled, JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job, JobStatus
from app.models.model_studio import (OperationInfo, OperationOutput, RunStatus, StepRun, StepStatus, TemplateInfo,
                                     Workflow, WorkflowBody, WorkflowRun, WorkflowRunRequest, WorkflowRunSummary,
                                     WorkflowSummary, WorkflowValidation)
from app.models.results import (AnalysisResultCreate, Direction, EvidenceRef, Finding, FindingClass, InputRef,
                                Metric, MetricBasis, Provenance, ResultStatus, Severity)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.model_studio_ops import StepExecutor
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService, fingerprint_inputs
from app.storage.timeutil import to_db, utcnow

if TYPE_CHECKING:
    from app.core.services import Services

RUN_JOB_KIND = "model_studio.run"
MODULE = "model_studio"


def new_workflow_id() -> str:
    return "wfl_" + secrets.token_hex(8)


def new_run_id() -> str:
    return "wrn_" + secrets.token_hex(8)


def _workflow_not_found() -> NotFoundError:
    return NotFoundError("Workflow not found", code="workflow_not_found")


def _run_not_found() -> NotFoundError:
    return NotFoundError("Workflow run not found", code="workflow_run_not_found")


def _invalid(validation: WorkflowValidation) -> ValidationFailed:
    first = validation.issues[0]
    where = f"step '{first.step_id}'" if first.step_id else "workflow"
    return ValidationFailed(f"The workflow is not valid ({len(validation.issues)} issue(s); first, {where}: "
                            f"{first.message})", code="workflow_invalid",
                            details={"issues": [i.model_dump() for i in validation.issues]})


class ModelStudioService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, audit: AuditService, jobs: JobRunner,
                 results: ResultsService, engines: Callable[[], Services]) -> None:
        self._dbs = databases
        self._projects = projects
        self._audit = audit
        self._jobs = jobs
        self._results = results
        self._engines = engines

    # ------------------------------------------------------------- catalogue
    @staticmethod
    def operations() -> list[OperationInfo]:
        return [OperationInfo(id=s.id, module=s.module, label=s.label, description=s.description,
                              record_kind=s.record_kind,  # type: ignore[arg-type]
                              outputs=[OperationOutput(name=o.name, kind=o.kind, description=o.description)  # type: ignore[arg-type]
                                       for o in s.outputs],
                              params_schema=s.params_model.model_json_schema(), default_params=s.default_params)
                for s in OPERATIONS.values()]

    @staticmethod
    def templates() -> list[TemplateInfo]:
        return list(TEMPLATES.values())

    @staticmethod
    def validate(body: WorkflowBody) -> WorkflowValidation:
        return validate_workflow(body)

    # ------------------------------------------------------------- workflows
    def list(self, project_id: str) -> list[WorkflowSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM workflows ORDER BY updated_at DESC, id").fetchall()
            last = {r["workflow_id"]: r for r in conn.execute(
                "SELECT workflow_id, status, created_at, record FROM workflow_runs WHERE seq IN "
                "(SELECT MAX(seq) FROM workflow_runs GROUP BY workflow_id)").fetchall()}
        out = []
        for r in rows:
            w = Workflow.model_validate_json(r["record"])
            lr = last.get(w.id)
            run = WorkflowRun.model_validate_json(lr["record"]) if lr else None
            out.append(WorkflowSummary(id=w.id, name=w.name, description=w.description, version=w.version,
                                       step_count=len(w.steps), template_id=w.template_id, updated_at=w.updated_at,
                                       last_run_status=run.status.value if run else None,
                                       last_run_at=run.created_at if run else None))
        return out

    def get(self, project_id: str, workflow_id: str) -> Workflow:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        if row is None:
            raise _workflow_not_found()
        return Workflow.model_validate_json(row["record"])

    def create(self, project_id: str, body: WorkflowBody, template_id: str | None = None) -> Workflow:
        self._projects.get(project_id)
        v = validate_workflow(body)
        if not v.valid:
            raise _invalid(v)
        now = utcnow()
        w = Workflow(**body.model_dump(), id=new_workflow_id(), project_id=project_id, version=1,
                     template_id=template_id, created_at=now, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO workflows (id, name, version, created_at, updated_at, record)"
                             " VALUES (?, ?, ?, ?, ?, ?)",
                             (w.id, w.name, 1, to_db(now), to_db(now), w.model_dump_json()))
        self._audit.record_audit(project_id, "user", "workflow.created", target=w.id,
                                 details={"name": w.name, "steps": len(w.steps), "template_id": template_id})
        return w

    def create_from_template(self, project_id: str, template_id: str, name: str | None) -> Workflow:
        t = TEMPLATES.get(template_id)
        if t is None:
            raise NotFoundError("Workflow template not found", code="workflow_template_not_found")
        body = t.workflow.model_copy(deep=True)
        if name:
            body.name = name
        return self.create(project_id, body, template_id=template_id)

    def update(self, project_id: str, workflow_id: str, body: WorkflowBody,
               expected_version: int | None = None) -> Workflow:
        current = self.get(project_id, workflow_id)
        if expected_version is not None and expected_version != current.version:
            raise ConflictError("The workflow was changed elsewhere", code="workflow_conflict",
                                details={"current_version": current.version})
        v = validate_workflow(body)
        if not v.valid:
            raise _invalid(v)
        now = utcnow()
        w = Workflow(**body.model_dump(), id=workflow_id, project_id=project_id, version=current.version + 1,
                     template_id=current.template_id, created_at=current.created_at, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                cur = conn.execute("UPDATE workflows SET name = ?, version = ?, updated_at = ?, record = ?"
                                   " WHERE id = ? AND version = ?",
                                   (w.name, w.version, to_db(now), w.model_dump_json(), workflow_id, current.version))
                if cur.rowcount != 1:
                    raise ConflictError("The workflow was changed elsewhere", code="workflow_conflict")
        self._audit.record_audit(project_id, "user", "workflow.updated", target=workflow_id,
                                 details={"version": w.version, "steps": len(w.steps)})
        return w

    def delete(self, project_id: str, workflow_id: str) -> None:
        self.get(project_id, workflow_id)
        if any(r.status == RunStatus.running for r in self.list_runs(project_id, workflow_id)):
            raise ConflictError("The workflow has a run in progress; cancel it first", code="workflow_running")
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        self._audit.record_audit(project_id, "user", "workflow.deleted", target=workflow_id)

    # ------------------------------------------------------------- runs (queries)
    def _load_run(self, row: Any) -> WorkflowRun:
        run = WorkflowRun.model_validate_json(row["record"])
        run.job_id = row["job_id"]
        return self._reconcile(run.project_id, run)

    def _reconcile(self, project_id: str, run: WorkflowRun) -> WorkflowRun:
        """A run still marked running whose job no longer exists was interrupted (the application stopped)."""
        if run.status != RunStatus.running:
            return run
        alive = False
        if run.job_id:
            try:
                alive = self._jobs.get(run.job_id).status in (JobStatus.queued, JobStatus.running)
            except NotFoundError:
                alive = False
        else:
            alive = True  # between insert and job submission
        if alive:
            return run
        for s in run.steps:
            if s.status in (StepStatus.pending, StepStatus.running):
                s.status = StepStatus.cancelled
        run.status = RunStatus.failed
        run.status_explanation = "The run was interrupted before it finished (its job no longer exists)."
        run.finished_at = run.finished_at or utcnow()
        self._persist(project_id, run)
        return run

    def list_runs(self, project_id: str, workflow_id: str, limit: int = 100) -> list[WorkflowRunSummary]:
        self.get(project_id, workflow_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT job_id, record FROM workflow_runs WHERE workflow_id = ? ORDER BY seq DESC"
                                " LIMIT ?", (workflow_id, max(1, min(limit, 500)))).fetchall()
        out = []
        for r in rows:
            run = self._load_run(r)
            out.append(WorkflowRunSummary(id=run.id, workflow_id=run.workflow_id, workflow_version=run.workflow_version,
                                          status=run.status, result_id=run.result_id, step_count=len(run.steps),
                                          steps_succeeded=sum(s.status == StepStatus.succeeded for s in run.steps),
                                          created_at=run.created_at, finished_at=run.finished_at))
        return out

    def get_run(self, project_id: str, workflow_id: str, run_id: str) -> WorkflowRun:
        self.get(project_id, workflow_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT job_id, record FROM workflow_runs WHERE id = ? AND workflow_id = ?",
                               (run_id, workflow_id)).fetchone()
        if row is None:
            raise _run_not_found()
        return self._load_run(row)

    # ------------------------------------------------------------- runs (commands)
    def start_run(self, project_id: str, workflow_id: str, request: WorkflowRunRequest) -> Job:
        w = self.get(project_id, workflow_id)
        if request.expected_version is not None and request.expected_version != w.version:
            raise ConflictError("The workflow was changed since it was loaded", code="workflow_conflict",
                                details={"current_version": w.version})
        body = WorkflowBody.model_validate(w.model_dump(include=set(WorkflowBody.model_fields)))
        v = validate_workflow(body)
        if not v.valid:
            raise _invalid(v)
        bound, errors = bind_parameters(body.parameters, request.parameters)
        if errors:
            raise ValidationFailed("; ".join(errors), code="invalid_parameters", details={"errors": errors})
        now = utcnow()
        run = WorkflowRun(id=new_run_id(), project_id=project_id, workflow_id=w.id, workflow_version=w.version,
                          workflow_name=w.name, job_id=None, status=RunStatus.running, parameters=bound,
                          definition=body, steps=initial_steps(body), created_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO workflow_runs (id, workflow_id, job_id, status, created_at, record)"
                             " VALUES (?, ?, NULL, ?, ?, ?)",
                             (run.id, w.id, run.status.value, to_db(now), run.model_dump_json()))

        def job(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, run)

        try:
            submitted = self._jobs.submit(RUN_JOB_KIND, job, project_id=project_id)
        except WorkForgeError:
            with self._dbs.connect(project_id) as conn:
                with transaction(conn):
                    conn.execute("DELETE FROM workflow_runs WHERE id = ?", (run.id,))
            raise
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("UPDATE workflow_runs SET job_id = ? WHERE id = ?", (submitted.id, run.id))
        self._audit.record_audit(project_id, "user", "workflow.run_started", target=run.id,
                                 details={"workflow_id": w.id, "version": w.version, "parameters": bound,
                                          "job_id": submitted.id})
        return submitted

    def _persist(self, project_id: str, run: WorkflowRun) -> None:
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("UPDATE workflow_runs SET status = ?, record = ? WHERE id = ?",
                             (run.status.value, run.model_dump_json(), run.id))

    def _run(self, ctx: JobContext, project_id: str, run: WorkflowRun) -> dict[str, Any]:
        run.job_id = ctx.job_id

        def on_change(steps: list[StepRun]) -> None:
            run.steps = steps
            self._persist(project_id, run)

        outcome = run_workflow(run.definition, run.parameters, StepExecutor(self._engines, project_id), ctx,
                               on_change=on_change)
        run.steps, run.status, run.status_explanation = outcome.steps, outcome.status, outcome.explanation
        run.finished_at = utcnow()
        # Payload: the run record (per-step status, records, outputs, resolved requests); its own id is the result.
        stored = self._results.record(project_id, self._envelope(run, outcome), run.model_dump(mode="json"))
        run.result_id = stored.id
        self._persist(project_id, run)
        self._audit.record_audit(project_id, "user", RUN_JOB_KIND, target=run.id, details={
            "workflow_id": run.workflow_id, "version": run.workflow_version, "status": run.status.value,
            "result_id": stored.id, "steps": {s.step_id: s.status.value for s in run.steps}})
        if run.status == RunStatus.cancelled:
            raise JobCancelled()
        ctx.report(1.0, "Done")
        return {"run_id": run.id, "result_id": stored.id, "status": run.status.value}

    # ------------------------------------------------------------- results index envelope
    @staticmethod
    def _envelope(run: WorkflowRun, outcome: RunOutcome) -> AnalysisResultCreate:
        step_refs: list[InputRef] = []
        data_refs: dict[tuple[str, str], InputRef] = {}
        deterministic = True
        for s in run.steps:
            if s.record is None:
                continue
            o = outcome.outcomes[s.step_id]
            primary = o.inputs[0] if o.inputs and o.inputs[0].kind == "result" else None
            step_refs.append(InputRef(kind=s.record.kind, ref=s.record.ref,
                                      fingerprint=primary.fingerprint if primary else None,
                                      label=f"step {s.step_id}: {s.title}"[:300]))
            for i in o.inputs:
                if i.kind == "result":
                    continue
                data_refs.setdefault((i.kind, i.ref), i)
            if s.operation == "scheduling.solve" and (s.resolved_params or {}).get("solver", {}).get("workers", 1) != 1:
                deterministic = False
        data = sorted(data_refs.values(), key=lambda i: (i.kind, i.ref))
        definition = run.definition.model_dump(mode="json")
        parameters = {"workflow_id": run.workflow_id, "workflow_version": run.workflow_version,
                      "workflow_name": run.workflow_name, "run_id": run.id, "parameters": run.parameters,
                      "definition": definition,
                      "steps": [{"step_id": s.step_id, "operation": s.operation, "status": s.status.value,
                                 "record": s.record.model_dump() if s.record else None,
                                 "result_status": s.result_status,
                                 "error": s.error.code if s.error else None} for s in run.steps]}
        fp = fingerprint_inputs([i.model_dump(mode="json", exclude={"label"}) for i in data],
                                {"definition": definition, "parameters": run.parameters}, None)
        counts = {st: sum(1 for s in run.steps if s.status == st) for st in StepStatus}
        metrics = [
            Metric(key="workflow.steps_total", label="Steps", value=len(run.steps), basis=MetricBasis.measured),
            Metric(key="workflow.steps_succeeded", label="Steps that produced a result",
                   value=counts[StepStatus.succeeded], basis=MetricBasis.measured,
                   direction=Direction.higher_is_better),
            Metric(key="workflow.steps_failed", label="Steps that failed", value=counts[StepStatus.failed],
                   basis=MetricBasis.measured, direction=Direction.lower_is_better),
            Metric(key="workflow.steps_skipped", label="Steps skipped (a dependency did not succeed)",
                   value=counts[StepStatus.skipped], basis=MetricBasis.measured, direction=Direction.lower_is_better),
            Metric(key="workflow.steps_cancelled", label="Steps cancelled", value=counts[StepStatus.cancelled],
                   basis=MetricBasis.measured)]
        findings: list[Finding] = []
        for s in run.steps:
            fid = f"WF-{s.step_id}"
            if s.status == StepStatus.succeeded and s.record:
                findings.append(Finding(
                    id=fid, finding_class=FindingClass.fact, severity=Severity.info,
                    statement=(f"Step '{s.step_id}' ({s.title}) stored its result {s.record.ref} "
                               f"(status {s.result_status}). {s.summary or ''}").strip()[:4000],
                    evidence=[EvidenceRef(kind=s.record.kind, ref=s.record.ref)]))
            elif s.status in (StepStatus.failed, StepStatus.skipped):
                findings.append(Finding(
                    id=fid, finding_class=FindingClass.limitation,
                    severity=Severity.high if s.status == StepStatus.failed else Severity.medium,
                    statement=(f"Step '{s.step_id}' ({s.title}) {s.status.value}: "
                               f"{s.error.message if s.error else 'no detail'}")[:4000],
                    evidence=[EvidenceRef(kind="step", ref=s.step_id, detail=s.error.code if s.error else None)]))
            elif s.status == StepStatus.cancelled:
                findings.append(Finding(id=fid, finding_class=FindingClass.limitation, severity=Severity.low,
                                        statement=f"Step '{s.step_id}' ({s.title}) was cancelled before it finished.",
                                        evidence=[EvidenceRef(kind="step", ref=s.step_id)]))
        succeeded = counts[StepStatus.succeeded]
        return AnalysisResultCreate(
            module=MODULE, kind="workflow_run", title=f"{run.workflow_name} (v{run.workflow_version})"[:300],
            status=ResultStatus(run.status.value), status_explanation=run.status_explanation,
            quality="deterministic" if deterministic else "not_reproducible",
            summary=f"{succeeded} of {len(run.steps)} steps produced a result; run {run.id}",
            provenance=Provenance(inputs=(step_refs + data)[:100], parameters=parameters, seed=None, engine=MODULE,
                                  engine_version=ENGINE_VERSION, deterministic=deterministic, input_fingerprint=fp),
            metrics=metrics, findings=findings)
