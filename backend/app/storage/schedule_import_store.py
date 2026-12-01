"""Schedule import records: propose (a job) and apply (creates a scheduling model).

The workbook is only read through :meth:`GrantService.resolve_grant`. It is never saved, its macros
are never loaded, and an apply re-reads it and refuses if its SHA-256 changed since the proposal.
"""

from __future__ import annotations

import secrets
from typing import Any

from app.core.errors import NotFoundError
from app.engines.schedule_import import ImportRefused, build_problem, propose
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.schedule_import import (AppliedImport, ScheduleImportRecord, ScheduleImportRequest,
                                        ScheduleImportResult)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.schedule_store import ScheduleModelBody, ScheduleService
from app.storage.timeutil import to_db, utcnow
from app.storage.xray_store import XRayService

SCHEDULE_IMPORT_JOB_KIND = "scheduling.import"


def new_import_id() -> str:
    return "sim_" + secrets.token_hex(8)


def _not_found() -> NotFoundError:
    return NotFoundError("Schedule import not found", code="schedule_import_not_found")


class ScheduleImportService:
    def __init__(self, databases: ProjectDatabases, grants: GrantService, audit: AuditService, jobs: JobRunner,
                 xray: XRayService, scheduling: ScheduleService) -> None:
        self._dbs = databases
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._xray = xray  # project-file and workbook-format checks
        self._scheduling = scheduling

    def start(self, project_id: str, file_id: str) -> Job:
        row = self._xray._workbook_row(project_id, file_id)
        grant_id, name = str(row["grant_id"]), str(row["name"])

        def run(ctx: JobContext) -> dict[str, Any]:
            ctx.report(0.0, "Resolving file")
            path = self._grants.resolve_grant(grant_id)
            proposal = propose(path, file_id, name, cancel_check=lambda: ctx.check_cancelled(),
                               progress=lambda f, m: ctx.report(0.95 * f, m))
            ctx.check_cancelled()
            record = ScheduleImportRecord(import_id=new_import_id(), project_id=project_id, file_id=file_id,
                                          created_at=utcnow(), proposal=proposal)
            with self._dbs.connect(project_id) as conn:
                with transaction(conn):
                    if conn.execute("SELECT 1 FROM project_files WHERE id = ?", (file_id,)).fetchone() is None:
                        raise NotFoundError("Project file was detached during the analysis", code="file_detached")
                    conn.execute("INSERT INTO schedule_imports (id, file_id, created_at, sha256, record)"
                                 " VALUES (?, ?, ?, ?, ?)",
                                 (record.import_id, file_id, to_db(record.created_at), proposal.sha256,
                                  record.model_dump_json()))
            self._audit.record_audit(project_id, "user", "schedule_import.proposed", target=file_id,
                                     details={"import_id": record.import_id, "sha256": proposal.sha256,
                                              "candidates": len(proposal.candidates)})
            ctx.report(1.0, "Done")
            return {"import_id": record.import_id, "file_id": file_id}

        return self._jobs.submit(SCHEDULE_IMPORT_JOB_KIND, run, project_id=project_id)

    def latest(self, project_id: str, file_id: str) -> ScheduleImportRecord:
        self._xray._file_row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_imports WHERE file_id = ? ORDER BY seq DESC LIMIT 1",
                               (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("This workbook has not been analysed for a schedule import yet",
                                code="not_analyzed")
        return ScheduleImportRecord.model_validate_json(row["record"])

    def get(self, project_id: str, import_id: str) -> ScheduleImportRecord:
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_imports WHERE id = ?", (import_id,)).fetchone()
        if row is None:
            raise _not_found()
        return ScheduleImportRecord.model_validate_json(row["record"])

    def apply(self, project_id: str, import_id: str, req: ScheduleImportRequest) -> ScheduleImportResult:
        record = self.get(project_id, import_id)
        cand = next((c for c in record.proposal.candidates if c.candidate_id == req.candidate_id), None)
        if cand is None:
            raise ImportRefused(f"Candidate '{req.candidate_id}' is not in this proposal", code="candidate_missing")
        if req.sha256 != record.proposal.sha256:
            raise ImportRefused("The hash does not match the proposal", code="file_changed")
        row = self._xray._workbook_row(project_id, record.file_id)
        path = self._grants.resolve_grant(str(row["grant_id"]))
        problem, report, provenance = build_problem(path, record.file_id, record.proposal.file_name, cand, req)
        model = self._scheduling.create_model(project_id, ScheduleModelBody(name=req.model_name, problem=problem),
                                              source=provenance)
        applied = AppliedImport(model_id=model.id, applied_at=utcnow(), candidate_id=cand.candidate_id,
                                report=report, provenance=provenance)
        record = record.model_copy(update={"applied": [*record.applied, applied]})
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("UPDATE schedule_imports SET record = ? WHERE id = ?",
                             (record.model_dump_json(), import_id))
        self._audit.record_audit(
            project_id, "user", "schedule_import.applied", target=model.id,
            details={"import_id": import_id, "file_id": record.file_id, "sha256": provenance.sha256,
                     "sheet": provenance.sheet, "range": provenance.range, "layout": provenance.layout,
                     "employees": report.employees, "assignments": report.assignments,
                     "unknown_cells": report.unknown_cells, "empty_means": provenance.empty_means,
                     "demand_derived": provenance.demand_derived, "original_unchanged": report.original_unchanged})
        return ScheduleImportResult(import_id=import_id, model_id=model.id, report=report, provenance=provenance)
