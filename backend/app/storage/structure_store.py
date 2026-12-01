"""Deep workbook structure records: the structure engine run as a job on an attached workbook.

Records live in the project database (``workbook_structures``) and cascade with their project
file. The workbook is only read through :meth:`GrantService.resolve_grant`; it is never saved and
its macros are never loaded or executed.
"""

from __future__ import annotations

import secrets
from typing import Any

from app.core.errors import NotFoundError
from app.engines.workbook_structure import analyze_structure
from app.engines.workbook_structure.preservation import check_preservation
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.workbook_structure import FeaturePreservation, WorkbookStructure, WorkbookStructureRecord
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.projects import ProjectService
from app.storage.timeutil import to_db, utcnow
from app.storage.xray_store import XRayService

STRUCTURE_JOB_KIND = "workbook.structure"


def new_structure_id() -> str:
    return "wst_" + secrets.token_hex(8)


class StructureService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner, xray: XRayService) -> None:
        self._dbs = databases
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._xray = xray  # reuses its project-file and workbook-format checks

    def latest(self, project_id: str, file_id: str) -> WorkbookStructureRecord:
        self._xray._file_row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM workbook_structures WHERE file_id = ?"
                               " ORDER BY seq DESC LIMIT 1", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("This workbook has not been analysed for structure yet", code="not_analyzed")
        return WorkbookStructureRecord.model_validate_json(row["record"])

    def start(self, project_id: str, file_id: str) -> Job:
        row = self._xray._workbook_row(project_id, file_id)
        grant_id = str(row["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, file_id, grant_id)

        return self._jobs.submit(STRUCTURE_JOB_KIND, run, project_id=project_id)

    def _run(self, ctx: JobContext, project_id: str, file_id: str, grant_id: str) -> dict[str, Any]:
        ctx.report(0.0, "Resolving file")
        path = self._grants.resolve_grant(grant_id)
        structure = analyze_structure(path, cancel_check=lambda: ctx.check_cancelled(),
                                      progress=lambda f, m: ctx.report(0.7 * f, m))
        ctx.check_cancelled()
        ctx.report(0.7, "Measuring what a library save would preserve (temporary copy)")
        preservation: FeaturePreservation | None = None
        error: str | None = None
        try:
            preservation = check_preservation(path)
        except Exception as exc:  # a failed check is reported, never hidden
            error = f"{type(exc).__name__}: {exc}"[:500]
        ctx.check_cancelled()
        record = self._store(project_id, file_id, structure, preservation, error)
        self._audit.record_audit(
            project_id, "user", STRUCTURE_JOB_KIND, target=file_id,
            details={"structure_id": record.structure_id, "sha256": structure.sha256,
                     "regions": len(structure.regions), "risks": len(structure.risks),
                     "missing_cache_cells": structure.missing_cache.missing_cache_cells,
                     "cell_level_cycles": structure.cell_level_cycles_verified})
        ctx.report(1.0, "Done")
        return {"structure_id": record.structure_id, "file_id": file_id}

    def _store(self, project_id: str, file_id: str, structure: WorkbookStructure,
               preservation: FeaturePreservation | None, error: str | None) -> WorkbookStructureRecord:
        now = utcnow()
        record = WorkbookStructureRecord(structure_id=new_structure_id(), file_id=file_id, project_id=project_id,
                                         created_at=now, sha256=structure.sha256, structure=structure,
                                         preservation=preservation, preservation_error=error)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                if conn.execute("SELECT 1 FROM project_files WHERE id = ?", (file_id,)).fetchone() is None:
                    raise NotFoundError("Project file was detached during the structure analysis",
                                        code="file_detached")
                conn.execute("INSERT INTO workbook_structures (id, file_id, created_at, sha256, record)"
                             " VALUES (?, ?, ?, ?, ?)",
                             (record.structure_id, file_id, to_db(now), record.sha256, record.model_dump_json()))
        return record
