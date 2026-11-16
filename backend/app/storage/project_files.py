"""Project files: granted files attached to a project, and their inspection records.

Both live in the project's own database (``project.sqlite``), so a project
folder stays self-contained. The original files are only ever *read* (by the
File Intelligence engine, through :meth:`GrantService.resolve_grant`); nothing
in this module writes to, moves or deletes them.

Status semantics
----------------
``attached``, ``inspected`` and ``failed`` are persisted. ``missing`` is
**never persisted**: it is computed live on every read, whenever
``resolve_grant`` reports that the granted file no longer exists. The file can
reappear (e.g. a network drive reconnects), so a stored ``missing`` would go
stale; the persisted status underneath is kept and shows again once it does.

Inspection records are stored whole (``InspectionRecord.model_dump_json``),
including preview rows. Known limitation: with large ``preview_rows`` a record
can be several MB.
"""

from __future__ import annotations

import logging
import re
import secrets
import sqlite3
from collections import Counter
from typing import Any

from app.core.errors import ConflictError, NotFoundError
from app.engines.file_intelligence import inspect_file
from app.jobs.context import JobCancelled, JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.files import FileInspection, InspectionRecord, ProjectFile, ProjectFileStatus
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.projects import ProjectService
from app.storage.settings_store import SettingsService
from app.storage.timeutil import from_db, to_db, utcnow

log = logging.getLogger("workforge.project_files")

INSPECT_JOB_KIND = "file.inspect"

PROJECT_FILE_ID_RE = re.compile(r"pfl_[0-9a-f]{16}")
INSPECTION_ID_RE = re.compile(r"ins_[0-9a-f]{16}")

_COLUMNS = ("id, grant_id, name, extension, size_bytes, sha256, status, attached_at,"
            " last_inspected_at, latest_inspection_id")


def new_project_file_id() -> str:
    return "pfl_" + secrets.token_hex(8)


def new_inspection_id() -> str:
    return "ins_" + secrets.token_hex(8)


def is_project_file_id(value: object) -> bool:
    return isinstance(value, str) and PROJECT_FILE_ID_RE.fullmatch(value) is not None


def _file_not_found() -> NotFoundError:
    return NotFoundError("Project file not found")


class ProjectFileService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, settings: SettingsService, jobs: JobRunner) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._settings = settings
        self._jobs = jobs

    # ------------------------------------------------------------- helpers
    def _to_model(self, project_id: str, row: sqlite3.Row) -> ProjectFile:
        status = ProjectFileStatus(row["status"])
        try:
            self._grants.resolve_grant(row["grant_id"])
        except NotFoundError:
            # grant_file_missing (or a vanished grant row): computed live, never stored.
            status = ProjectFileStatus.missing
        return ProjectFile(
            id=row["id"], project_id=project_id, grant_id=row["grant_id"], name=row["name"],
            extension=row["extension"], size_bytes=row["size_bytes"], sha256=row["sha256"],
            status=status, attached_at=from_db(row["attached_at"]),
            last_inspected_at=from_db(row["last_inspected_at"]) if row["last_inspected_at"] else None,
            latest_inspection_id=row["latest_inspection_id"])

    def _row(self, project_id: str, file_id: str) -> sqlite3.Row:
        self._projects.get(project_id)
        if not is_project_file_id(file_id):
            raise _file_not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM project_files WHERE id = ?",
                               (file_id,)).fetchone()
        if row is None:
            raise _file_not_found()
        return row

    # ------------------------------------------------------------- queries
    def list(self, project_id: str) -> list[ProjectFile]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            # seq breaks ties: the Windows clock can repeat timestamps.
            rows = conn.execute(f"SELECT {_COLUMNS} FROM project_files"
                                " ORDER BY attached_at DESC, seq DESC").fetchall()
        return [self._to_model(project_id, r) for r in rows]

    def get(self, project_id: str, file_id: str) -> ProjectFile:
        return self._to_model(project_id, self._row(project_id, file_id))

    def latest_inspection(self, project_id: str, file_id: str) -> InspectionRecord:
        self._row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM file_inspections WHERE file_id = ?"
                               " ORDER BY seq DESC LIMIT 1", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("This file has not been inspected yet", code="not_inspected")
        return InspectionRecord.model_validate_json(row["record"])

    # ------------------------------------------------------------- commands
    def attach(self, project_id: str, grant_id: str) -> ProjectFile:
        project = self._projects.get(project_id)
        if project.archived:
            raise ConflictError("Files cannot be attached to an archived project",
                                code="project_archived")
        grant = self._grants.get(grant_id)
        file_id = new_project_file_id()
        with self._dbs.connect(project_id) as conn:
            try:
                with transaction(conn):
                    conn.execute(
                        "INSERT INTO project_files (id, grant_id, name, extension, size_bytes,"
                        " status, attached_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (file_id, grant.grant_id, grant.name, grant.extension, grant.size_bytes,
                         ProjectFileStatus.attached.value, to_db(utcnow())))
            except sqlite3.IntegrityError as exc:
                raise ConflictError("This file is already attached to the project",
                                    code="already_attached",
                                    details={"grant_id": grant.grant_id}) from exc
        self._audit.record_audit(project_id, "user", "file.attached", target=file_id,
                                 details={"name": grant.name, "extension": grant.extension,
                                          "size_bytes": grant.size_bytes})
        return self.get(project_id, file_id)

    def detach(self, project_id: str, file_id: str) -> None:
        """Remove the attachment and its inspection records. Never touches the original file."""
        row = self._row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("DELETE FROM file_inspections WHERE file_id = ?", (file_id,))
                cur = conn.execute("DELETE FROM project_files WHERE id = ?", (file_id,))
                if cur.rowcount == 0:
                    raise _file_not_found()
        self._audit.record_audit(project_id, "user", "file.detached", target=file_id,
                                 details={"name": row["name"], "extension": row["extension"]})

    def start_inspection(self, project_id: str, file_id: str, preview_rows: int | None) -> Job:
        row = self._row(project_id, file_id)
        app_settings = self._settings.get()
        rows = app_settings.default_preview_rows if preview_rows is None else preview_rows
        max_bytes = app_settings.max_import_mb * 1024 * 1024
        grant_id = str(row["grant_id"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_inspection(ctx, project_id, file_id, grant_id, rows, max_bytes)

        return self._jobs.submit(INSPECT_JOB_KIND, run, project_id=project_id)

    # ------------------------------------------------------------- job body
    def _run_inspection(self, ctx: JobContext, project_id: str, file_id: str, grant_id: str,
                        preview_rows: int, max_bytes: int) -> dict[str, Any]:
        try:
            ctx.report(0.0, "Resolving file")
            path = self._grants.resolve_grant(grant_id)
            inspection = inspect_file(path, preview_rows=preview_rows, max_bytes=max_bytes,
                                      cancel_check=ctx.check_cancelled, progress=ctx.report)
            ctx.check_cancelled()
            record = self._store_inspection(project_id, file_id, inspection)
        except JobCancelled:
            raise  # cancelled: the previous status stays unchanged
        except Exception:
            self._mark_failed(project_id, file_id)
            raise
        levels = Counter(d.level.value for d in inspection.diagnostics)
        self._audit.record_audit(
            project_id, "user", "file.inspected", target=file_id,
            details={"inspection_id": record.inspection_id, "sha256": inspection.sha256,
                     "table_count": len(inspection.tables),
                     "diagnostics": {lvl: levels.get(lvl, 0) for lvl in ("info", "warning", "error")},
                     "changed_since_previous": record.changed_since_previous})
        return {"inspection_id": record.inspection_id, "file_id": file_id}

    def _store_inspection(self, project_id: str, file_id: str, inspection: FileInspection) -> InspectionRecord:
        now = utcnow()
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                exists = conn.execute("SELECT 1 FROM project_files WHERE id = ?",
                                      (file_id,)).fetchone()
                if exists is None:  # detached while the job ran
                    raise NotFoundError("Project file was detached during inspection",
                                        code="file_detached")
                prev = conn.execute("SELECT sha256 FROM file_inspections WHERE file_id = ?"
                                    " ORDER BY seq DESC LIMIT 1", (file_id,)).fetchone()
                record = InspectionRecord(
                    inspection_id=new_inspection_id(), file_id=file_id, project_id=project_id,
                    created_at=now, sha256=inspection.sha256,
                    engine_version=inspection.engine_version,
                    changed_since_previous=None if prev is None else prev["sha256"] != inspection.sha256,
                    inspection=inspection)
                conn.execute(
                    "INSERT INTO file_inspections (id, file_id, created_at, sha256, record)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (record.inspection_id, file_id, to_db(now), record.sha256,
                     record.model_dump_json()))
                conn.execute(
                    "UPDATE project_files SET sha256 = ?, status = ?, last_inspected_at = ?,"
                    " latest_inspection_id = ? WHERE id = ?",
                    (record.sha256, ProjectFileStatus.inspected.value, to_db(now),
                     record.inspection_id, file_id))
        return record

    def _mark_failed(self, project_id: str, file_id: str) -> None:
        """Best effort: must never mask the job's original error."""
        try:
            with self._dbs.connect(project_id) as conn:
                conn.execute("UPDATE project_files SET status = ? WHERE id = ?",
                             (ProjectFileStatus.failed.value, file_id))
        except Exception:  # noqa: BLE001 - e.g. project trashed mid-job
            log.warning("Could not mark project file %s as failed", file_id, exc_info=True)
