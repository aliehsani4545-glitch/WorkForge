"""Simulation Lab storage and jobs.

* ``simulation_models`` hold saved, editable model definitions (parametric, staffing or queue). Updates
  replace the record and bump ``version`` (optimistic concurrency); delete is a hard delete.
* Every completed simulation is stored in the shared results index (module ``simulation``) with its
  provenance: the full definition, its fingerprint, the seed, the number of runs and the fingerprints of
  its inputs (attached tables for empirical distributions, the schedule run for staffing simulations).
  A cancelled run is not stored.

Inputs from other modules: tables through ``app.engines.datasets`` (files resolved through their grant)
and solved schedules through ``ScheduleService``. Source files are only read.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from typing import Any

import numpy as np
import polars as pl

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.engines.datasets import load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.scheduling import apply_scenario
from app.engines.simulation import (ENGINE_VERSION, empirical_variables, run_parametric, run_queue, run_staffing,
                                    validate_parametric, validate_queue, validate_staffing)
from app.engines.simulation.summary import parametric_envelope, queue_envelope, sanitize, staffing_envelope
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.results import AnalysisResultCreate, InputRef, Provenance
from app.models.scheduling import Assignment, Scenario, SchedulingProblem, SolveStatus
from app.models.simulation import (NumericColumn, ParametricModel, QueueModel, SimulationModel, SimulationModelBody,
                                   SimulationModelSummary, SimulationRunRequest, StaffingModel)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService, fingerprint_inputs
from app.storage.schedule_store import ScheduleService
from app.storage.schedule_store import fingerprint as problem_fingerprint
from app.storage.timeutil import to_db, utcnow

SIM_JOB_KIND = "simulation.run"
MODULE = "simulation"


def new_sim_model_id() -> str:
    return "sim_" + secrets.token_hex(8)


def definition_fingerprint(definition: Any) -> str:
    text = json.dumps(definition.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def numeric_values(series: pl.Series) -> np.ndarray:
    """Finite numeric values of a column (text that does not parse as a number is ignored, never 0)."""
    s = series
    if s.dtype == pl.Utf8 or s.dtype == pl.String:
        s = s.str.strip_chars().cast(pl.Float64, strict=False)
    else:
        try:
            s = s.cast(pl.Float64, strict=False)
        except Exception:  # noqa: BLE001 - non-numeric dtypes (dates, nested) have no numeric values
            return np.array([], dtype=float)
    arr = s.drop_nulls().to_numpy().astype(float)
    return arr[np.isfinite(arr)]


def _model_not_found() -> NotFoundError:
    return NotFoundError("Simulation model not found", code="simulation_model_not_found")


class SimulationService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner, scheduling: ScheduleService, results: ResultsService) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._scheduling = scheduling
        self._results = results

    # ------------------------------------------------------------- saved models
    def list_models(self, project_id: str) -> list[SimulationModelSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM simulation_models ORDER BY updated_at DESC, id").fetchall()
        out = []
        for r in rows:
            m = SimulationModel.model_validate_json(r["record"])
            out.append(SimulationModelSummary(id=m.id, name=m.name, kind=m.definition.kind, version=m.version,
                                              updated_at=m.updated_at))
        return out

    def get_model(self, project_id: str, model_id: str) -> SimulationModel:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM simulation_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            raise _model_not_found()
        return SimulationModel.model_validate_json(row["record"])

    def _check_definition(self, project_id: str, definition: Any) -> None:
        if isinstance(definition, ParametricModel):
            validate_parametric(definition)
            for _name, dist in empirical_variables(definition):
                self._file_row(project_id, dist.file_id)
        elif isinstance(definition, QueueModel):
            validate_queue(definition)

    def create_model(self, project_id: str, body: SimulationModelBody) -> SimulationModel:
        self._projects.get(project_id)
        self._check_definition(project_id, body.definition)
        now = utcnow()
        model = SimulationModel(**body.model_dump(), id=new_sim_model_id(), project_id=project_id, version=1,
                                created_at=now, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO simulation_models (id, name, kind, version, created_at, updated_at, record)"
                             " VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (model.id, model.name, model.definition.kind, 1, to_db(now), to_db(now),
                              model.model_dump_json()))
        self._audit.record_audit(project_id, "user", "simulation_model.created", target=model.id,
                                 details={"name": model.name, "kind": model.definition.kind})
        return model

    def update_model(self, project_id: str, model_id: str, body: SimulationModelBody,
                     expected_version: int | None = None) -> SimulationModel:
        current = self.get_model(project_id, model_id)
        if expected_version is not None and expected_version != current.version:
            raise ConflictError("The model was changed elsewhere", code="simulation_model_conflict",
                                details={"current_version": current.version})
        self._check_definition(project_id, body.definition)
        now = utcnow()
        model = SimulationModel(**body.model_dump(), id=model_id, project_id=project_id,
                                version=current.version + 1, created_at=current.created_at, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                cur = conn.execute("UPDATE simulation_models SET name = ?, kind = ?, version = ?, updated_at = ?,"
                                   " record = ? WHERE id = ? AND version = ?",
                                   (model.name, model.definition.kind, model.version, to_db(now),
                                    model.model_dump_json(), model_id, current.version))
                if cur.rowcount != 1:
                    raise ConflictError("The model was changed elsewhere", code="simulation_model_conflict")
        self._audit.record_audit(project_id, "user", "simulation_model.updated", target=model_id,
                                 details={"version": model.version})
        return model

    def delete_model(self, project_id: str, model_id: str) -> None:
        self.get_model(project_id, model_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("DELETE FROM simulation_models WHERE id = ?", (model_id,))
        self._audit.record_audit(project_id, "user", "simulation_model.deleted", target=model_id)

    # ------------------------------------------------------------- inputs
    def _file_row(self, project_id: str, file_id: str):
        self._projects.get(project_id)
        if not is_project_file_id(file_id):
            raise NotFoundError("Project file not found", details={"file_id": file_id})
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name FROM project_files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found", details={"file_id": file_id})
        return row

    def numeric_columns(self, project_id: str, file_id: str, table_id: str) -> list[NumericColumn]:
        row = self._file_row(project_id, file_id)
        table = load_table(self._grants.resolve_grant(str(row["grant_id"])), table_id)
        out = []
        for name in table.df.columns:
            vals = numeric_values(table.df.get_column(name))
            if vals.size == 0:
                continue
            out.append(NumericColumn(name=name, numeric_values=int(vals.size), total_rows=table.row_count,
                                     mean=float(vals.mean()), minimum=float(vals.min()), maximum=float(vals.max())))
        return out

    def _schedule_source(self, project_id: str, model: StaffingModel
                         ) -> tuple[SchedulingProblem, list[Assignment], str, str]:
        run = self._scheduling.get_run(project_id, model.run_id)
        if model.schedule_scenario_id is None:
            problem, result, fp = run.request.problem, run.baseline, run.problem_fingerprint
        else:
            sc = next((s for s in run.scenarios if s.scenario_id == model.schedule_scenario_id), None)
            if sc is None:
                raise NotFoundError("The schedule run has no such scenario", code="schedule_scenario_not_found",
                                    details={"scenario_id": model.schedule_scenario_id})
            problem, _w = apply_scenario(run.request.problem, Scenario(id=sc.scenario_id, name=sc.name,
                                                                        changes=sc.changes))
            result, fp = sc.result, problem_fingerprint(problem)
        if result.status not in (SolveStatus.optimal, SolveStatus.feasible) or not result.assignments:
            raise ValidationFailed(f"The selected schedule has no assignments (status {result.status.value}); "
                                   "solve it in Scheduling Lab first", code="schedule_not_solved")
        return problem, list(result.assignments), fp, run.problem_name

    # ------------------------------------------------------------- runs
    def start_run(self, project_id: str, request: SimulationRunRequest) -> Job:
        self._projects.get(project_id)
        d = request.definition
        source: tuple | None = None
        if isinstance(d, StaffingModel):
            source = self._schedule_source(project_id, d)
            validate_staffing(d, source[0])
        else:
            self._check_definition(project_id, d)

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, request, source)

        return self._jobs.submit(SIM_JOB_KIND, run, project_id=project_id)

    def _load_empirical(self, ctx: JobContext, project_id: str, model: ParametricModel
                        ) -> tuple[dict[str, np.ndarray], list[InputRef]]:
        values: dict[str, np.ndarray] = {}
        refs: list[InputRef] = []
        hashed: dict[str, str] = {}
        tables: dict[tuple[str, str], Any] = {}
        for name, dist in empirical_variables(model):
            row = self._file_row(project_id, dist.file_id)
            path = self._grants.resolve_grant(str(row["grant_id"]))
            if dist.file_id not in hashed:
                hashed[dist.file_id] = sha256_file(path, cancel_check=ctx.check_cancelled)
            key = (dist.file_id, dist.table_id)
            if key not in tables:
                tables[key] = load_table(path, dist.table_id, cancel_check=ctx.check_cancelled)
            table = tables[key]
            if dist.column not in table.df.columns:
                raise ValidationFailed(f"Column '{dist.column}' is not in table '{dist.table_id}'",
                                       code="column_not_found", details={"variable": name, "column": dist.column})
            vals = numeric_values(table.df.get_column(dist.column))
            if vals.size == 0:
                raise ValidationFailed(f"Column '{dist.column}' has no numeric values", code="empirical_column_empty",
                                       details={"variable": name, "column": dist.column})
            values[name] = vals
            refs.append(InputRef(kind="column", ref=f"{dist.file_id}:{dist.table_id}:{dist.column}"[:500],
                                 fingerprint=hashed[dist.file_id], label=f"{row['name']} / {dist.column}"[:300]))
        return values, refs

    def _run(self, ctx: JobContext, project_id: str, req: SimulationRunRequest, source: tuple | None
             ) -> dict[str, Any]:
        d = req.definition
        ctx.report(0.0, "Preparing")
        def_fp = definition_fingerprint(d)
        inputs = [InputRef(kind="model", ref=req.model_id or "inline", fingerprint=def_fp,
                           label=f"{req.name} (v{req.model_version})" if req.model_version else req.name)]
        progress = lambda p, m: ctx.report(0.05 + 0.9 * (p or 0.0), m)  # noqa: E731
        if isinstance(d, ParametricModel):
            empirical, refs = self._load_empirical(ctx, project_id, d)
            inputs += refs
            res = run_parametric(d, empirical, cancel_check=ctx.check_cancelled, progress=progress)
            status, summary, metrics, findings = parametric_envelope(d, res)
            seed, runs = d.settings.seed, res.runs
        elif isinstance(d, StaffingModel):
            problem, assignments, fp, _name = source
            inputs.append(InputRef(kind="run", ref=d.run_id, fingerprint=fp, label=problem.name[:300]))
            res = run_staffing(d, problem, assignments, run_id=d.run_id, problem_fingerprint=fp,
                               cancel_check=ctx.check_cancelled, progress=progress)
            status, summary, metrics, findings = staffing_envelope(res)
            seed, runs = d.seed, d.runs
        else:
            res = run_queue(d, cancel_check=ctx.check_cancelled, progress=progress)
            status, summary, metrics, findings = queue_envelope(d, res)
            seed, runs = d.seed, d.replications
        ctx.check_cancelled()
        parameters = {"definition": d.model_dump(mode="json"), "definition_fingerprint": def_fp, "runs": runs,
                      "model_id": req.model_id, "model_version": req.model_version}
        input_dump = [i.model_dump(mode="json") for i in inputs]
        create = AnalysisResultCreate(
            module=MODULE, kind=d.kind, title=req.name, status=status, summary=summary,
            quality="simulated" if not (isinstance(d, ParametricModel) and d.settings.mode == "deterministic")
            else "deterministic",
            provenance=Provenance(inputs=inputs, parameters=parameters, seed=seed, engine=MODULE,
                                  engine_version=ENGINE_VERSION, deterministic=True,
                                  input_fingerprint=fingerprint_inputs(input_dump, parameters, seed)),
            metrics=metrics, findings=findings)
        stored = self._results.record(project_id, create, sanitize(res.model_dump(mode="json")))
        self._audit.record_audit(project_id, "user", SIM_JOB_KIND, target=stored.id, details={
            "kind": d.kind, "seed": seed, "runs": runs, "definition_fingerprint": def_fp, "model_id": req.model_id})
        ctx.report(1.0, "Done")
        return {"result_id": stored.id, "kind": d.kind}
