"""Workbook X-Ray records: Engine 03 run as jobs on attached project files.

X-Ray records live in the project's own database (``workbook_xrays``), next to
the project files they describe. Each row references ``project_files(id)``
with ``ON DELETE CASCADE``, so detaching a file removes its X-Ray records in
the same statement (every connection runs with ``PRAGMA foreign_keys = ON``).

The original workbooks are only ever *read* (through
:meth:`GrantService.resolve_grant`). The engine opens them read-only, never
saves them and never executes macros. Formula diffs are computed on demand and
returned as the job result; they are not persisted.

Records are stored whole (``XRayRecord.model_dump_json``). Known limitation: a
workbook with very many formulas yields a record of several MB (bounded by
``max_formulas``).
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.workbook_xray import (SUPPORTED_EXTENSIONS, analyze_workbook, compare_formula_pattern,
                                       diff_workbook_formulas)
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.xray import FormulaPatternComparison, WorkbookXRay, XRayRecord, XRayRequest
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.timeutil import to_db, utcnow

XRAY_JOB_KIND = "workbook.xray"
DIFF_JOB_KIND = "workbook.diff"

XRAY_ID_RE = re.compile(r"xry_[0-9a-f]{16}")
A1_CELL_RE = r"^[A-Za-z]{1,3}[0-9]{1,7}$"

_SUPPORTED = frozenset(ext.lstrip(".") for ext in SUPPORTED_EXTENSIONS)  # {'xlsx', 'xlsm'}


def new_xray_id() -> str:
    return "xry_" + secrets.token_hex(8)


def _file_not_found() -> NotFoundError:
    return NotFoundError("Project file not found")


class XRayService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs

    # ------------------------------------------------------------- helpers
    def _file_row(self, project_id: str, file_id: str) -> sqlite3.Row:
        self._projects.get(project_id)
        if not is_project_file_id(file_id):
            raise _file_not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name, extension FROM project_files WHERE id = ?",
                               (file_id,)).fetchone()
        if row is None:
            raise _file_not_found()
        return row

    def _workbook_row(self, project_id: str, file_id: str) -> sqlite3.Row:
        """The project file row, checked to be an X-Ray-able workbook (.xlsx / .xlsm)."""
        row = self._file_row(project_id, file_id)
        ext = str(row["extension"]).lstrip(".").lower()
        if ext not in _SUPPORTED:
            raise ValidationFailed(
                f"Workbook X-Ray supports .xlsx and .xlsm files, not '.{ext}'",
                code="unsupported_format", details={"file_id": file_id, "extension": ext})
        return row

    def _latest_record(self, project_id: str, file_id: str) -> XRayRecord:
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM workbook_xrays WHERE file_id = ?"
                               " ORDER BY seq DESC LIMIT 1", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("This workbook has not been analysed with X-Ray yet",
                                code="not_analyzed")
        return XRayRecord.model_validate_json(row["record"])

    # ------------------------------------------------------------- queries
    def latest(self, project_id: str, file_id: str) -> XRayRecord:
        self._file_row(project_id, file_id)
        return self._latest_record(project_id, file_id)

    def pattern(self, project_id: str, file_id: str, sheet: str, cell: str) -> FormulaPatternComparison:
        """Compare ``sheet!cell`` with its neighbours, using the latest stored X-Ray (no re-analysis)."""
        self._file_row(project_id, file_id)
        record = self._latest_record(project_id, file_id)
        return compare_formula_pattern(record.xray, sheet, cell,
                                       min_neighbors=record.parameters.min_neighbors)

    # ------------------------------------------------------------- commands
    def start_xray(self, project_id: str, file_id: str, request: XRayRequest | None) -> Job:
        row = self._workbook_row(project_id, file_id)
        params = request if request is not None else XRayRequest()
        grant_id = str(row["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_xray(ctx, project_id, file_id, grant_id, params)

        return self._jobs.submit(XRAY_JOB_KIND, run, project_id=project_id)

    def start_diff(self, project_id: str, left_file_id: str, right_file_id: str) -> Job:
        left = self._workbook_row(project_id, left_file_id)
        right = self._workbook_row(project_id, right_file_id)
        left_grant, right_grant = str(left["grant_id"]), str(right["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_diff(ctx, project_id, left_file_id, right_file_id, left_grant, right_grant)

        return self._jobs.submit(DIFF_JOB_KIND, run, project_id=project_id)

    # ------------------------------------------------------------- job bodies
    def _run_xray(self, ctx: JobContext, project_id: str, file_id: str, grant_id: str,
                  params: XRayRequest) -> dict[str, Any]:
        ctx.report(0.0, "Resolving file")
        path = self._grants.resolve_grant(grant_id)
        xray = analyze_workbook(path, max_formulas=params.max_formulas,
                                min_neighbors=params.min_neighbors,
                                cancel_check=ctx.check_cancelled, progress=ctx.report)
        ctx.check_cancelled()
        record = self._store(project_id, file_id, params, xray)
        self._audit.record_audit(
            project_id, "user", XRAY_JOB_KIND, target=file_id,
            details={"xray_id": record.xray_id, "sha256": xray.sha256,
                     "formula_count": xray.formula_count,
                     "inconsistency_count": len(xray.inconsistencies),
                     "cycle_count": len(xray.cycles),
                     "broken_reference_count": len(xray.broken_references)})
        return {"xray_id": record.xray_id, "file_id": file_id}

    def _store(self, project_id: str, file_id: str, params: XRayRequest, xray: WorkbookXRay) -> XRayRecord:
        now = utcnow()
        record = XRayRecord(xray_id=new_xray_id(), file_id=file_id, project_id=project_id,
                            created_at=now, sha256=xray.sha256, parameters=params, xray=xray)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                exists = conn.execute("SELECT 1 FROM project_files WHERE id = ?", (file_id,)).fetchone()
                if exists is None:  # detached while the job ran
                    raise NotFoundError("Project file was detached during the X-Ray analysis",
                                        code="file_detached")
                conn.execute(
                    "INSERT INTO workbook_xrays (id, file_id, created_at, sha256, record)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (record.xray_id, file_id, to_db(now), record.sha256, record.model_dump_json()))
        return record

    def _run_diff(self, ctx: JobContext, project_id: str, left_file_id: str, right_file_id: str,
                  left_grant: str, right_grant: str) -> dict[str, Any]:
        ctx.report(0.0, "Resolving files")
        left_path = self._grants.resolve_grant(left_grant)
        right_path = self._grants.resolve_grant(right_grant)
        ctx.report(0.1, "Comparing formulas")
        diff = diff_workbook_formulas(left_path, right_path, cancel_check=ctx.check_cancelled)
        ctx.check_cancelled()
        self._audit.record_audit(
            project_id, "user", DIFF_JOB_KIND, target=left_file_id,
            details={"left_file_id": left_file_id, "right_file_id": right_file_id,
                     "left_sha256": diff.left_sha256, "right_sha256": diff.right_sha256,
                     "formulas_added": diff.formulas_added, "formulas_removed": diff.formulas_removed,
                     "formulas_changed": diff.formulas_changed})
        ctx.report(1.0, "Done")
        return diff.model_dump(mode="json")
