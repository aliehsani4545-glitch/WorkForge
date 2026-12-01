"""Scheduling storage: editable scheduling models and append-only schedule runs.

* ``schedule_models`` hold the user's problem definitions (employees, shifts,
  demand, rules, fairness policy, scenarios). They are configuration: updates
  replace the record and bump ``version``; delete is a hard delete. Runs keep
  their own snapshot of the problem, so deleting a model never alters history.
* ``schedule_runs`` are results and are append-only (triggers). Each run stores
  the full request, the SHA-256 fingerprint of the canonical problem JSON, the
  baseline result, every scenario result and optional resilience results.

Solves execute as jobs. Cancellation stops the CP-SAT search; a cancelled run
is not stored.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.engines.cross_validation.methods.schedule import fit_problems
from app.engines.scheduling import apply_scenario, build_index, feasible_without, solve
from app.engines.scheduling.precheck import build_risks, precheck
from app.jobs.context import JobCancelled, JobContext
from app.jobs.manager import JobRunner
from app.models.common import ApiModel, Job
from app.models.reviews import Finding
from app.models.schedule_import import ImportProvenance
from app.models.scheduling import (ResilienceEntry, Scenario, ScenarioChange, ScenarioResult, ScheduleRun,
                                   ScheduleRunRequest, ScheduleRunSummary, SchedulingProblem, SolverOptions, SolveStatus)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.projects import ProjectService
from app.storage.timeutil import from_db, to_db, utcnow

SCHEDULE_JOB_KIND = "scheduling.solve"
RESILIENCE_TIME_LIMIT = 3.0


class ScheduleModelBody(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    problem: SchedulingProblem
    scenarios: list[Scenario] = Field(default_factory=list, max_length=20)


class ScheduleModel(ScheduleModelBody):
    id: str
    project_id: str
    version: int
    created_at: datetime
    updated_at: datetime
    source: ImportProvenance | None = Field(None, description="Set when the model was imported from a workbook; "
                                                              "kept on every update, never set by a client")


class ScheduleModelSummary(ApiModel):
    id: str
    name: str
    version: int
    updated_at: datetime
    employees: int
    shifts: int
    days: int


class ScheduleFileLink(ApiModel):
    """A scheduling model imported from a project file, and whether the file has changed since."""
    model_id: str
    model_name: str
    model_version: int
    sheet: str
    range: str
    layout: str
    imported_sha256: str
    latest_inspection_sha256: str | None
    latest_inspection_at: datetime | None
    status: Literal["unchanged", "changed", "not_inspected"] = Field(
        description="Compared with the file's latest File Intelligence inspection (impact analysis and write-back "
                    "re-hash the file itself)")


def new_model_id() -> str:
    return "scm_" + secrets.token_hex(8)


def new_schedule_run_id() -> str:
    return "srn_" + secrets.token_hex(8)


def fingerprint(problem: SchedulingProblem) -> str:
    canonical = json.dumps(problem.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _model_not_found() -> NotFoundError:
    return NotFoundError("Scheduling model not found", code="schedule_model_not_found")


class ScheduleService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, audit: AuditService,
                 jobs: JobRunner) -> None:
        self._dbs = databases
        self._projects = projects
        self._audit = audit
        self._jobs = jobs

    # ------------------------------------------------------------- models
    def list_models(self, project_id: str) -> list[ScheduleModelSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM schedule_models ORDER BY updated_at DESC, id").fetchall()
        out = []
        for r in rows:
            m = ScheduleModel.model_validate_json(r["record"])
            out.append(ScheduleModelSummary(id=m.id, name=m.name, version=m.version, updated_at=m.updated_at,
                                            employees=len(m.problem.employees), shifts=len(m.problem.shifts),
                                            days=m.problem.days))
        return out

    def get_model(self, project_id: str, model_id: str) -> ScheduleModel:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            raise _model_not_found()
        return ScheduleModel.model_validate_json(row["record"])

    def create_model(self, project_id: str, body: ScheduleModelBody,
                     source: ImportProvenance | None = None) -> ScheduleModel:
        self._projects.get(project_id)
        now = utcnow()
        model = ScheduleModel(**body.model_dump(), id=new_model_id(), project_id=project_id, version=1,
                              created_at=now, updated_at=now, source=source)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO schedule_models (id, name, version, created_at, updated_at, record)"
                             " VALUES (?, ?, ?, ?, ?, ?)",
                             (model.id, model.name, 1, to_db(now), to_db(now), model.model_dump_json()))
        self._audit.record_audit(project_id, "user", "schedule_model.created", target=model.id,
                                 details={"name": model.name, "employees": len(model.problem.employees)})
        return model

    def update_model(self, project_id: str, model_id: str, body: ScheduleModelBody,
                     expected_version: int | None = None) -> ScheduleModel:
        current = self.get_model(project_id, model_id)
        if expected_version is not None and expected_version != current.version:
            raise ConflictError("The model was changed elsewhere", code="schedule_model_conflict",
                                details={"current_version": current.version})
        now = utcnow()
        model = ScheduleModel(**body.model_dump(), id=model_id, project_id=project_id, version=current.version + 1,
                              created_at=current.created_at, updated_at=now, source=current.source)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                cur = conn.execute("UPDATE schedule_models SET name = ?, version = ?, updated_at = ?, record = ?"
                                   " WHERE id = ? AND version = ?",
                                   (model.name, model.version, to_db(now), model.model_dump_json(), model_id,
                                    current.version))
                if cur.rowcount != 1:
                    raise ConflictError("The model was changed elsewhere", code="schedule_model_conflict")
        self._audit.record_audit(project_id, "user", "schedule_model.updated", target=model_id,
                                 details={"version": model.version})
        return model

    def add_review_scenario(self, project_id: str, finding: Finding,
                            expected_version: int | None = None) -> ScheduleModel:
        """Append a reviewer's ``schedule_scenario`` proposal to its model as a saved scenario.

        An explicit user action (the Review Center button), never automatic. The proposal is validated
        exactly as the verification method validates it; the model must still have the fingerprint the
        proposal names. The baseline problem is not changed; the user solves the scenario in the Lab.
        """
        if finding.suggested_method != "schedule_scenario":
            raise ValidationFailed("The finding does not propose a scheduling scenario",
                                   code="not_a_schedule_proposal")
        params = finding.suggested_parameters or {}
        model_id = params.get("model_id")
        if not isinstance(model_id, str):
            raise ValidationFailed("The proposal names no model_id", code="not_a_schedule_proposal")
        model = self.get_model(project_id, model_id)
        fp = params.get("problem_fingerprint")
        if isinstance(fp, str) and fp and fp.lower() != fingerprint(model.problem):
            raise ConflictError("The model changed after the review package was exported",
                                code="schedule_model_changed", details={"model_id": model_id})
        try:
            changes = TypeAdapter(list[ScenarioChange]).validate_python(params.get("changes"))
        except ValidationError as exc:
            raise ValidationFailed("The proposed changes are not valid scenario changes",
                                   code="invalid_proposal",
                                   details={"errors": [e["msg"] for e in exc.errors()[:20]]}) from None
        unfit = fit_problems(model.problem, changes)
        if not changes or unfit:
            raise ValidationFailed("The proposed changes do not fit the model", code="invalid_proposal",
                                   details={"problems": unfit[:20] or ["no changes"]})
        scenario_id = ("rev_" + re.sub(r"[^A-Za-z0-9_.\-]", "_", finding.finding_id))[:64]
        if any(sc.id == scenario_id for sc in model.scenarios):
            raise ConflictError("This proposal was already added to the model", code="scenario_exists",
                                details={"scenario_id": scenario_id})
        if len(model.scenarios) >= 20:
            raise ConflictError("The model already has 20 scenarios", code="too_many_scenarios")
        name = f"Review {finding.round} {finding.reviewer_provider or 'reviewer'}: {finding.finding_id}"[:200]
        scenario = Scenario(id=scenario_id, name=name, changes=changes)
        body = ScheduleModelBody(name=model.name, problem=model.problem, scenarios=[*model.scenarios, scenario])
        updated = self.update_model(project_id, model_id, body,
                                    expected_version if expected_version is not None else model.version)
        self._audit.record_audit(project_id, "user", "schedule_model.scenario_from_review", target=model_id,
                                 details={"scenario_id": scenario_id, "finding_key": finding.id,
                                          "finding_id": finding.finding_id, "import_id": finding.import_id,
                                          "version": updated.version})
        return updated

    def delete_model(self, project_id: str, model_id: str) -> None:
        self.get_model(project_id, model_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("DELETE FROM schedule_models WHERE id = ?", (model_id,))
        self._audit.record_audit(project_id, "user", "schedule_model.deleted", target=model_id)

    def file_links(self, project_id: str, file_id: str) -> list[ScheduleFileLink]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            ins = conn.execute("SELECT sha256, created_at FROM file_inspections WHERE file_id = ? ORDER BY seq DESC"
                               " LIMIT 1", (file_id,)).fetchone()
            rows = conn.execute("SELECT record FROM schedule_models ORDER BY created_at, id").fetchall()
        out: list[ScheduleFileLink] = []
        for r in rows:
            m = ScheduleModel.model_validate_json(r["record"])
            src = m.source
            if src is None or src.file_id != file_id:
                continue
            sha = ins["sha256"] if ins is not None else None
            out.append(ScheduleFileLink(
                model_id=m.id, model_name=m.name, model_version=m.version, sheet=src.sheet, range=src.range,
                layout=src.layout, imported_sha256=src.sha256, latest_inspection_sha256=sha,
                latest_inspection_at=from_db(ins["created_at"]) if ins is not None else None,
                status="not_inspected" if sha is None else "unchanged" if sha == src.sha256 else "changed"))
        return out

    # ------------------------------------------------------------- runs
    def list_runs(self, project_id: str, limit: int = 100) -> list[ScheduleRunSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(
                "SELECT id, created_at, problem_name, problem_fingerprint, status, scenario_count,"
                " max_abs_deviation FROM schedule_runs ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [ScheduleRunSummary.model_validate(dict(r)) for r in rows]

    def get_run(self, project_id: str, run_id: str) -> ScheduleRun:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFoundError("Schedule run not found", code="schedule_run_not_found")
        return ScheduleRun.model_validate_json(row["record"])

    def start_run(self, project_id: str, request: ScheduleRunRequest) -> Job:
        self._projects.get(project_id)

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, request)

        return self._jobs.submit(SCHEDULE_JOB_KIND, run, project_id=project_id)

    def _run(self, ctx: JobContext, project_id: str, req: ScheduleRunRequest) -> dict[str, Any]:
        def stop() -> bool:
            return ctx.cancelled

        steps = 1 + len(req.scenarios) + (len(req.problem.employees) if req.analyze_resilience else 0)
        done = 0

        def step(message: str) -> None:
            ctx.check_cancelled()
            ctx.report(done / steps, message)

        step("Solving the baseline schedule")
        baseline = solve(req.problem, req.solver, should_stop=stop)
        if baseline.status == SolveStatus.cancelled:
            raise JobCancelled()
        done += 1
        scenarios: list[ScenarioResult] = []
        for sc in req.scenarios:
            step(f"Scenario: {sc.name}")
            problem, warnings = apply_scenario(req.problem, sc)
            result = solve(problem, req.solver, should_stop=stop)
            if result.status == SolveStatus.cancelled:
                raise JobCancelled()
            scenarios.append(ScenarioResult(scenario_id=sc.id, name=sc.name, changes=sc.changes, warnings=warnings,
                                            result=result))
            done += 1
        resilience: list[ResilienceEntry] | None = None
        if req.analyze_resilience:
            resilience = []
            opts = SolverOptions(time_limit_seconds=min(req.solver.time_limit_seconds, RESILIENCE_TIME_LIMIT),
                                 random_seed=req.solver.random_seed, workers=req.solver.workers)
            for emp in req.problem.employees:
                step(f"Resilience: without {emp.name}")
                entry = feasible_without(req.problem, emp.id, opts, should_stop=stop)
                if entry.status == SolveStatus.cancelled:
                    raise JobCancelled()
                resilience.append(entry)
                done += 1
            if baseline.status in (SolveStatus.optimal, SolveStatus.feasible):
                idx = build_index(req.problem)
                _conflicts, tight = precheck(idx)
                baseline = baseline.model_copy(update={"risks": build_risks(
                    idx, [], tight, baseline.fairness, baseline.coverage_shortfalls, resilience)})
        ctx.check_cancelled()
        now = utcnow()
        fp = fingerprint(req.problem)
        record = ScheduleRun(id=new_schedule_run_id(), project_id=project_id, created_at=now,
                             problem_name=req.problem.name, problem_fingerprint=fp, request=req, baseline=baseline,
                             scenarios=scenarios, resilience=resilience)
        max_dev = baseline.fairness.max_abs_deviation if baseline.fairness else None
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO schedule_runs (id, created_at, problem_name, problem_fingerprint, status,"
                    " scenario_count, max_abs_deviation, record) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (record.id, to_db(now), record.problem_name, fp, baseline.status.value, len(scenarios), max_dev,
                     record.model_dump_json()))
        self._audit.record_audit(project_id, "user", SCHEDULE_JOB_KIND, target=record.id, details={
            "problem_fingerprint": fp, "status": baseline.status.value, "scenarios": len(scenarios),
            "resilience": req.analyze_resilience, "employees": len(req.problem.employees),
            "days": req.problem.days, "seed": req.solver.random_seed, "workers": req.solver.workers})
        ctx.report(1.0, "Done")
        return {"run_id": record.id, "status": baseline.status.value}
