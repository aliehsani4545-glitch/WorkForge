"""Optimization Lab service: saved models, templates from WorkForge data, and solves as jobs.

* ``optimization_models`` hold editable model definitions. Updates replace the record and bump
  ``version`` (optimistic ``expected_version`` check, like scheduling models); delete is a hard delete.
* Solves run as jobs and are stored in the shared results index (module ``optimization``, kind
  ``solve``) with provenance and quality labels. A cancelled solve is not stored.
* Templates read attached files only through their grants and never modify them.
"""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

import polars as pl
from pydantic import TypeAdapter, ValidationError

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.engines.datasets import LoadedTable, load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.optimization import OptimizationCancelled, compile_model, examples, optimize
from app.engines.optimization import templates as tpl
from app.engines.optimization.backends import available_linear_backends
from app.engines.optimization.engine import BACKEND_NAMES, _summary
from app.engines.optimization.model import fingerprint_model
from app.engines.optimization.scenario import apply_changes
from app.engines.optimization.results import build_envelope
from app.engines.optimization.solve import choose_backend
from app.jobs.context import JobCancelled, JobContext
from app.jobs.manager import JobRunner
from app.models.common import ApiModel, Job
from app.models.optimization import (AllocationTemplate, AssignmentTemplate, ExampleModel, ModelSummary,
                                     OptimizationChange,
                                     OptimizationModel, OptimizationModelBody, OptimizeRequest,
                                     SavedOptimizationModel, SavedOptimizationModelSummary, ScheduleCapacityTemplate,
                                     SelectionTemplate, SolverSettings, TemplateResult, WorkloadTemplate)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService
from app.storage.rules_store import RuleService
from app.storage.schedule_store import ScheduleService
from app.storage.schedule_store import fingerprint as schedule_fingerprint
from app.storage.grants import GrantService
from app.storage.timeutil import to_db, utcnow

SOLVE_JOB_KIND = "optimization.solve"


class ValidateResponse(ApiModel):
    summary: ModelSummary
    backend: str
    backend_name: str
    reason: str


class Capabilities(ApiModel):
    linear_backends: list[str]
    backends: list[str]


def new_model_id() -> str:
    return "opm_" + secrets.token_hex(8)


def _model_not_found() -> NotFoundError:
    return NotFoundError("Optimization model not found", code="optimization_model_not_found")


class OptimizationService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner, results: ResultsService, rules: RuleService,
                 scheduling: ScheduleService) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._results = results
        self._rules = rules
        self._scheduling = scheduling

    # ------------------------------------------------------------- static
    @staticmethod
    def examples() -> list[ExampleModel]:
        return examples()

    @staticmethod
    def capabilities() -> Capabilities:
        linear = available_linear_backends()
        return Capabilities(linear_backends=linear, backends=["cp_sat", *linear])

    @staticmethod
    def validate(model: OptimizationModel, solver: SolverSettings) -> ValidateResponse:
        c = compile_model(model)
        route = choose_backend(c, solver)
        return ValidateResponse(summary=_summary(c), backend=route.backend,
                                backend_name=BACKEND_NAMES.get(route.backend, route.backend), reason=route.reason)

    # ------------------------------------------------------------- saved models
    def list_models(self, project_id: str) -> list[SavedOptimizationModelSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM optimization_models ORDER BY updated_at DESC, id").fetchall()
        out = []
        for r in rows:
            m = SavedOptimizationModel.model_validate_json(r["record"])
            out.append(SavedOptimizationModelSummary(
                id=m.id, name=m.name, version=m.version, updated_at=m.updated_at,
                variables=len(m.model.expanded_variable_names()), constraints=len(m.model.constraints),
                objectives=len(m.model.objectives)))
        return out

    def get_model(self, project_id: str, model_id: str) -> SavedOptimizationModel:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM optimization_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            raise _model_not_found()
        return SavedOptimizationModel.model_validate_json(row["record"])

    def create_model(self, project_id: str, body: OptimizationModelBody) -> SavedOptimizationModel:
        self._projects.get(project_id)
        now = utcnow()
        m = SavedOptimizationModel(**body.model_dump(), id=new_model_id(), project_id=project_id, version=1,
                                   created_at=now, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO optimization_models (id, name, version, created_at, updated_at, record)"
                             " VALUES (?, ?, ?, ?, ?, ?)",
                             (m.id, m.name, 1, to_db(now), to_db(now), m.model_dump_json()))
        self._audit.record_audit(project_id, "user", "optimization_model.created", target=m.id,
                                 details={"name": m.name})
        return m

    def update_model(self, project_id: str, model_id: str, body: OptimizationModelBody,
                     expected_version: int | None = None) -> SavedOptimizationModel:
        cur = self.get_model(project_id, model_id)
        if expected_version is not None and expected_version != cur.version:
            raise ConflictError("The model was changed elsewhere", code="optimization_model_conflict",
                                details={"current_version": cur.version})
        now = utcnow()
        m = SavedOptimizationModel(**body.model_dump(), id=model_id, project_id=project_id, version=cur.version + 1,
                                   created_at=cur.created_at, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                res = conn.execute("UPDATE optimization_models SET name = ?, version = ?, updated_at = ?, record = ?"
                                   " WHERE id = ? AND version = ?",
                                   (m.name, m.version, to_db(now), m.model_dump_json(), model_id, cur.version))
                if res.rowcount != 1:
                    raise ConflictError("The model was changed elsewhere", code="optimization_model_conflict")
        self._audit.record_audit(project_id, "user", "optimization_model.updated", target=model_id,
                                 details={"version": m.version})
        return m

    def add_review_scenario(self, project_id: str, finding: Any) -> SavedOptimizationModel:
        """Save a reviewer's ``optimization_scenario`` proposal as a NEW model (copy with the changes applied).

        An explicit user action (the Review Center button), never automatic. The original model is not changed
        (saved models keep no version history, so editing it in place would lose the earlier body); the copy names
        the finding in ``source``, and a models comparison shows exactly what the proposal changes.
        """
        if finding.suggested_method != "optimization_scenario":
            raise ValidationFailed("The finding does not propose an optimization scenario",
                                   code="not_an_optimization_proposal")
        params = finding.suggested_parameters or {}
        model_id = params.get("model_id")
        if not isinstance(model_id, str):
            raise ValidationFailed("The proposal names no model_id", code="not_an_optimization_proposal")
        model = self.get_model(project_id, model_id)
        fp = params.get("model_fingerprint")
        if isinstance(fp, str) and fp and fp.lower() != fingerprint_model(model.model):
            raise ConflictError("The model changed after the review package was exported",
                                code="optimization_model_changed", details={"model_id": model_id})
        try:
            changes = TypeAdapter(list[OptimizationChange]).validate_python(params.get("changes"))
        except ValidationError as exc:
            raise ValidationFailed("The proposed changes are not valid", code="invalid_proposal",
                                   details={"errors": [e["msg"] for e in exc.errors()[:20]]}) from None
        edited, notes = apply_changes(model.model, changes)
        marker = f"review finding {finding.id}"
        for other in self.list_models(project_id):
            src = self.get_model(project_id, other.id).source or ""
            if src.startswith(marker + ":"):
                raise ConflictError("This proposal was already saved as a model", code="scenario_exists",
                                    details={"model_id": other.id})
        name = f"{model.name} · review {finding.round} {finding.finding_id}"[:200]
        source = (f"{marker}: {finding.reviewer_provider or 'reviewer'} {finding.finding_id} (import "
                  f"{finding.import_id}) applied to {model.id} v{model.version}: " + "; ".join(notes))[:500]
        created = self.create_model(project_id, OptimizationModelBody(name=name, model=edited, source=source))
        self._audit.record_audit(project_id, "user", "optimization_model.created_from_review", target=created.id,
                                 details={"from_model_id": model.id, "from_version": model.version,
                                          "finding_key": finding.id, "finding_id": finding.finding_id,
                                          "import_id": finding.import_id, "changes": notes[:50]})
        return created

    def delete_model(self, project_id: str, model_id: str) -> None:
        self.get_model(project_id, model_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("DELETE FROM optimization_models WHERE id = ?", (model_id,))
        self._audit.record_audit(project_id, "user", "optimization_model.deleted", target=model_id)

    # ------------------------------------------------------------- templates
    def _file_row(self, project_id: str, file_id: str) -> sqlite3.Row:
        if not is_project_file_id(file_id):
            raise NotFoundError("Project file not found")
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name FROM project_files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found")
        return row

    def _load(self, project_id: str, file_id: str, table_id: str, inputs: list[dict[str, str]]) -> LoadedTable:
        row = self._file_row(project_id, file_id)
        path = self._grants.resolve_grant(str(row["grant_id"]))
        sha = sha256_file(path)
        table = load_table(path, table_id, max_rows=tpl.MAX_ROWS + 1)
        inputs.append({"kind": "table", "ref": f"{file_id}:{table_id}", "fingerprint": sha, "label": str(row["name"])})
        return table

    def build_template(self, project_id: str, req: Any) -> TemplateResult:
        self._projects.get(project_id)
        inputs: list[dict[str, str]] = []
        if isinstance(req, AssignmentTemplate):
            out = tpl.assignment(req, self._load(project_id, req.table.file_id, req.table.table_id, inputs))
        elif isinstance(req, AllocationTemplate):
            d = self._load(project_id, req.demand_table.file_id, req.demand_table.table_id, inputs)
            c = self._load(project_id, req.capacity_table.file_id, req.capacity_table.table_id, inputs)
            out = tpl.allocation(req, d, c)
        elif isinstance(req, WorkloadTemplate):
            out = tpl.workload(req, self._load(project_id, req.table.file_id, req.table.table_id, inputs))
        elif isinstance(req, ScheduleCapacityTemplate):
            sm = self._scheduling.get_model(project_id, req.schedule_model_id)
            inputs.append({"kind": "model", "ref": sm.id, "fingerprint": schedule_fingerprint(sm.problem),
                           "label": f"{sm.name} v{sm.version}"})
            out = tpl.schedule_capacity(req, sm.problem, sm.name)
        elif isinstance(req, SelectionTemplate):
            table = self._load(project_id, req.table.file_id, req.table.table_id, inputs)
            rules = self._rules.list(project_id) if req.use_rules else []

            def ref(file_id: str, table_id: str) -> pl.DataFrame | None:
                try:
                    return self._load(project_id, file_id, table_id, inputs).df
                except (NotFoundError, ValidationFailed):
                    return None

            out = tpl.selection(req, table, rules, ref)
        else:  # pragma: no cover - the discriminated union rejects other bodies
            raise ValidationFailed("Unknown template", code="unknown_template")
        out.inputs = inputs
        self._audit.record_audit(project_id, "user", "optimization.template", target=None,
                                 details={"template": req.template, "inputs": inputs,
                                          "variables": len(out.model.expanded_variable_names()),
                                          "constraints": len(out.model.constraints)})
        return out

    # ------------------------------------------------------------- solves
    def start_solve(self, project_id: str, request: OptimizeRequest) -> Job:
        self._projects.get(project_id)
        self.validate(request.model, request.solver)  # raises 422 before a job is created
        source = None
        if request.model_id is not None:
            source = self.get_model(project_id, request.model_id).source

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, request, source)

        return self._jobs.submit(SOLVE_JOB_KIND, run, project_id=project_id)

    def _run(self, ctx: JobContext, project_id: str, request: OptimizeRequest, source: str | None) -> dict[str, Any]:
        ctx.report(0.0, "Compiling the model")
        try:
            payload = optimize(request.model, request.solver, request.analysis,
                               should_stop=lambda: ctx.cancelled,
                               progress=lambda p, m: ctx.report(0.02 + 0.93 * p, m))
        except OptimizationCancelled:
            raise JobCancelled() from None
        ctx.check_cancelled()
        envelope = build_envelope(request, payload, source)
        result = self._results.record(project_id, envelope, payload.model_dump(mode="json"))
        self._audit.record_audit(project_id, "user", SOLVE_JOB_KIND, target=result.id, details={
            "model_fingerprint": payload.model_fingerprint, "status": payload.status, "quality": payload.quality.label,
            "backend": payload.backend, "seed": request.solver.random_seed, "deterministic": payload.deterministic})
        ctx.report(1.0, "Done")
        return {"result_id": result.id, "status": payload.status, "quality": payload.quality.label}
