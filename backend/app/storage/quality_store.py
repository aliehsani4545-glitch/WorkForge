"""Data Intelligence records: Engine 02 run as jobs on attached project files.

Quality records live in the project's own database (``data_quality_records``),
one row per analysis of one table of one file. Each row references
``project_files(id)`` with ``ON DELETE CASCADE``, so detaching a file removes
its quality records in the same statement.

The original files are only ever *read* (through
:meth:`GrantService.resolve_grant` and :func:`app.engines.datasets.load_table`).

Design choices:

* An unknown ``table_id`` is not validated synchronously (for Excel that would
  mean opening the workbook in the request thread). The job fails with the
  loader's ``table_not_found`` error instead (details list the available ids).
* ``DataQualityRecord.sha256`` is a streaming SHA-256 of the file computed in
  the job just before the table is loaded.
* Dataset comparisons are returned as the job result only; they are not
  persisted.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from typing import Any

from app.core.errors import NotFoundError
from app.engines.data_intelligence import analyze_quality, compare_datasets
from app.engines.datasets import list_tables, load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.data_quality import (DataQualityRecord, DataQualityReport, DataQualityRequest,
                                     DatasetCompareRequest)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.timeutil import to_db, utcnow

QUALITY_JOB_KIND = "data.quality"
COMPARE_JOB_KIND = "data.compare"

QUALITY_ID_RE = re.compile(r"dqr_[0-9a-f]{16}")
SEVERITIES = ("critical", "high", "medium", "low", "info")


def new_quality_id() -> str:
    return "dqr_" + secrets.token_hex(8)


def _file_not_found() -> NotFoundError:
    return NotFoundError("Project file not found")


def severity_counts(findings: list[Any]) -> dict[str, int]:
    counts = {s: 0 for s in SEVERITIES}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    return counts


class QualityService:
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

    # ------------------------------------------------------------- queries
    def tables(self, project_id: str, file_id: str) -> list[str]:
        row = self._file_row(project_id, file_id)
        return list_tables(self._grants.resolve_grant(str(row["grant_id"])))

    def latest(self, project_id: str, file_id: str, table_id: str) -> DataQualityRecord:
        self._file_row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM data_quality_records WHERE file_id = ? AND table_id = ?"
                               " ORDER BY seq DESC LIMIT 1", (file_id, table_id)).fetchone()
        if row is None:
            raise NotFoundError("This table has not been analysed for data quality yet",
                                code="not_analyzed", details={"file_id": file_id, "table_id": table_id})
        return DataQualityRecord.model_validate_json(row["record"])

    # ------------------------------------------------------------- commands
    def start_quality(self, project_id: str, file_id: str, request: DataQualityRequest) -> Job:
        row = self._file_row(project_id, file_id)
        grant_id = str(row["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_quality(ctx, project_id, file_id, grant_id, request)

        return self._jobs.submit(QUALITY_JOB_KIND, run, project_id=project_id)

    def start_compare(self, project_id: str, request: DatasetCompareRequest) -> Job:
        base = self._file_row(project_id, request.baseline.file_id)
        cur = self._file_row(project_id, request.current.file_id)
        base_grant, cur_grant = str(base["grant_id"]), str(cur["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_compare(ctx, project_id, request, base_grant, cur_grant)

        return self._jobs.submit(COMPARE_JOB_KIND, run, project_id=project_id)

    # ------------------------------------------------------------- job bodies
    def _run_quality(self, ctx: JobContext, project_id: str, file_id: str, grant_id: str,
                     request: DataQualityRequest) -> dict[str, Any]:
        ctx.report(0.0, "Resolving file")
        path = self._grants.resolve_grant(grant_id)
        sha = sha256_file(path, cancel_check=ctx.check_cancelled)
        ctx.report(0.05, "Loading table")
        table = load_table(path, request.table_id, cancel_check=ctx.check_cancelled)
        ctx.report(0.1, "Analysing data quality")
        report = analyze_quality(table, request, cancel_check=ctx.check_cancelled,
                                 progress=lambda p, m: ctx.report(0.1 + 0.85 * (p or 0.0), m))
        ctx.check_cancelled()
        record = self._store(project_id, file_id, sha, request, report)
        self._audit.record_audit(
            project_id, "user", QUALITY_JOB_KIND, target=file_id,
            details={"quality_id": record.quality_id, "table_id": request.table_id, "sha256": sha,
                     "row_count": report.row_count, "column_count": report.column_count,
                     "findings_by_severity": severity_counts(report.findings)})
        ctx.report(1.0, "Done")
        return {"quality_id": record.quality_id, "file_id": file_id, "table_id": request.table_id}

    def _store(self, project_id: str, file_id: str, sha: str, request: DataQualityRequest,
               report: DataQualityReport) -> DataQualityRecord:
        now = utcnow()
        record = DataQualityRecord(quality_id=new_quality_id(), project_id=project_id, file_id=file_id,
                                   table_id=request.table_id, created_at=now, sha256=sha,
                                   request=request, report=report)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                exists = conn.execute("SELECT 1 FROM project_files WHERE id = ?", (file_id,)).fetchone()
                if exists is None:  # detached while the job ran
                    raise NotFoundError("Project file was detached during the data quality analysis",
                                        code="file_detached")
                conn.execute(
                    "INSERT INTO data_quality_records (id, file_id, table_id, created_at, sha256, record)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (record.quality_id, file_id, record.table_id, to_db(now), sha,
                     record.model_dump_json()))
        return record

    def _run_compare(self, ctx: JobContext, project_id: str, request: DatasetCompareRequest,
                     base_grant: str, cur_grant: str) -> dict[str, Any]:
        ctx.report(0.0, "Resolving files")
        base_path = self._grants.resolve_grant(base_grant)
        cur_path = self._grants.resolve_grant(cur_grant)
        base_sha = sha256_file(base_path, cancel_check=ctx.check_cancelled)
        cur_sha = sha256_file(cur_path, cancel_check=ctx.check_cancelled)
        ctx.report(0.1, "Loading baseline table")
        baseline = load_table(base_path, request.baseline.table_id, cancel_check=ctx.check_cancelled)
        ctx.report(0.4, "Loading current table")
        current = load_table(cur_path, request.current.table_id, cancel_check=ctx.check_cancelled)
        ctx.report(0.7, "Comparing distributions")
        comparison = compare_datasets(baseline, current, alpha=request.alpha)
        ctx.check_cancelled()
        self._audit.record_audit(
            project_id, "user", COMPARE_JOB_KIND, target=request.baseline.file_id,
            details={"baseline": request.baseline.model_dump(), "current": request.current.model_dump(),
                     "baseline_sha256": base_sha, "current_sha256": cur_sha, "alpha": request.alpha,
                     "columns_added": len(comparison.columns_added),
                     "columns_removed": len(comparison.columns_removed),
                     "type_changes": len(comparison.type_changes),
                     "findings_by_severity": severity_counts(comparison.findings)})
        ctx.report(1.0, "Done")
        return comparison.model_dump(mode="json")
