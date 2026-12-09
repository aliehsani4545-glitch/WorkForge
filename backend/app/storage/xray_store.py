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
import threading
from collections import OrderedDict

from app.engines.workbook_xray import SUPPORTED_EXTENSIONS, compare_formula_pattern, diff_workbook_formulas
# Module-level name (patched in tests): returns (WorkbookXRay, index bytes).
from app.engines.workbook_xray.engine import analyze_workbook_with_index as analyze_workbook
from app.engines.workbook_xray.index import FORMAT as INDEX_FORMAT
from app.engines.workbook_xray.index import XRayIndex
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.xray import (FormulaInconsistency, FormulaPatternComparison, WorkbookXRay, XRayException,
                             XRayExceptionCreate, XRayGraphQuery, XRayIndexStatus, XRayNodeHit, XRayRangeDetail,
                             XRayRecord, XRayRequest)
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


INDEX_CACHE_SIZE = 2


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
        self._index_cache: OrderedDict[str, XRayIndex] = OrderedDict()
        self._index_lock = threading.Lock()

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

    def latest_record(self, project_id: str, file_id: str) -> XRayRecord:
        return self.latest(project_id, file_id)

    # ------------------------------------------------------------- dependency index
    def _index(self, project_id: str, file_id: str) -> tuple[XRayRecord, XRayIndex]:
        record = self.latest(project_id, file_id)
        with self._index_lock:
            hit = self._index_cache.get(record.xray_id)
            if hit is not None:
                self._index_cache.move_to_end(record.xray_id)
                return record, hit
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT data, format FROM xray_indexes WHERE xray_id = ?", (record.xray_id,)).fetchone()
        if row is None or row["format"] != INDEX_FORMAT:
            raise NotFoundError("No dependency index is stored for the latest X-Ray of this workbook; re-analyse it "
                                "to build one", code="index_not_available")
        index = XRayIndex(bytes(row["data"]))
        with self._index_lock:
            self._index_cache[record.xray_id] = index
            while len(self._index_cache) > INDEX_CACHE_SIZE:
                self._index_cache.popitem(last=False)
        return record, index

    def index_for(self, project_id: str, file_id: str, xray_id: str) -> XRayIndex | None:
        """The stored index of exactly this X-Ray record (an index is keyed by its record), or None if there is none
        (records made before indexes existed, or an index of another format)."""
        try:
            record, index = self._index(project_id, file_id)
        except NotFoundError:
            return None
        return index if record.xray_id == xray_id else None

    def index_status(self, project_id: str, file_id: str) -> XRayIndexStatus:
        record = self.latest(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT size_bytes, format, created_at FROM xray_indexes WHERE xray_id = ?",
                               (record.xray_id,)).fetchone()
        return XRayIndexStatus(xray_id=record.xray_id, available=row is not None and row["format"] == INDEX_FORMAT,
                               size_bytes=int(row["size_bytes"]) if row is not None else None)

    def graph(self, project_id: str, file_id: str, ref: str, direction: str, depth: int, limit: int) -> XRayGraphQuery:
        _record, index = self._index(project_id, file_id)
        try:
            return index.graph(ref, direction, depth, limit)
        except KeyError as exc:
            raise ValidationFailed(f"'{ref}' is not a cell or range of this workbook (use 'Sheet!A1' or "
                                   f"'Sheet!A1:B9')", code="invalid_reference") from exc

    def range_detail(self, project_id: str, file_id: str, ref: str, offset: int, limit: int) -> XRayRangeDetail:
        record, index = self._index(project_id, file_id)
        cov = record.xray.graph_coverage
        ranges = {r.node: {"reason": r.reason} for r in (cov.range_nodes if cov else [])}
        try:
            detail = index.range_detail(ref, offset, limit, ranges)
        except KeyError as exc:
            raise ValidationFailed(f"'{ref}' is not a range of this workbook (use 'Sheet!A1:B9')",
                                   code="invalid_reference") from exc
        if cov is not None and cov.range_nodes_truncated and detail.range not in ranges:
            detail.notes.append("The analysis kept more ranges as single nodes than it lists, so whether this range was "
                                "expanded in the analysis graph is not recorded; the counts above are exact.")
        return detail

    def search(self, project_id: str, file_id: str, q: str, limit: int) -> list[XRayNodeHit]:
        _record, index = self._index(project_id, file_id)
        return index.search(q, limit)

    # ------------------------------------------------------------- exceptions
    def _findings_by_key(self, record: XRayRecord) -> dict[str, FormulaInconsistency]:
        return {f.finding_key: f for f in record.xray.inconsistencies + record.xray.run_breaks if f.finding_key}

    def list_exceptions(self, project_id: str, file_id: str) -> list[XRayException]:
        self._file_row(project_id, file_id)
        try:
            keys = set(self._findings_by_key(self._latest_record(project_id, file_id)))
        except NotFoundError:
            keys = set()
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM xray_exceptions WHERE file_id = ? ORDER BY created_at, id",
                                (file_id,)).fetchall()
        out = []
        for r in rows:
            e = XRayException.model_validate_json(r["record"])
            out.append(e.model_copy(update={"status": "matched" if e.finding_key in keys else "stale"}))
        return out

    def add_exceptions(self, project_id: str, file_id: str, body: XRayExceptionCreate) -> list[XRayException]:
        self._file_row(project_id, file_id)
        record = self._latest_record(project_id, file_id)
        findings = self._findings_by_key(record)
        missing = [k for k in body.finding_keys if k not in findings]
        if missing:
            raise ValidationFailed(f"{len(missing)} finding key(s) are not in the latest X-Ray of this workbook",
                                   code="unknown_finding", details={"finding_keys": missing[:20]})
        now = utcnow()
        created = []
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                for k in dict.fromkeys(body.finding_keys):
                    f = findings[k]
                    e = XRayException(id="xex_" + secrets.token_hex(8), file_id=file_id, finding_key=k, sheet=f.sheet,
                                      cell=f.cell, direction=f.direction, kind=f.kind, normalized=f.normalized,
                                      expected_normalized=f.expected_normalized, anomaly_class=f.anomaly_class,
                                      note=body.note, created_at=now, status="matched")
                    cur = conn.execute("INSERT OR IGNORE INTO xray_exceptions (id, file_id, finding_key, created_at, "
                                       "record) VALUES (?, ?, ?, ?, ?)",
                                       (e.id, file_id, k, to_db(now), e.model_dump_json()))
                    if cur.rowcount:
                        created.append(e)
        self._audit.record_audit(project_id, "user", "workbook.xray.exceptions_added", target=file_id,
                                 details={"count": len(created), "xray_id": record.xray_id})
        return created

    def delete_exception(self, project_id: str, file_id: str, exception_id: str) -> None:
        self._file_row(project_id, file_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                cur = conn.execute("DELETE FROM xray_exceptions WHERE id = ? AND file_id = ?", (exception_id, file_id))
        if not cur.rowcount:
            raise NotFoundError("Exception not found", code="exception_not_found")
        self._audit.record_audit(project_id, "user", "workbook.xray.exception_removed", target=file_id,
                                 details={"exception_id": exception_id})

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
        xray, index = analyze_workbook(path, max_formulas=params.max_formulas,
                                       min_neighbors=params.min_neighbors, mode=params.mode,
                                       priority_ranges=params.priority_ranges,
                                       cancel_check=ctx.check_cancelled, progress=ctx.report)
        ctx.check_cancelled()
        record = self._store(project_id, file_id, params, xray, index)
        self._audit.record_audit(
            project_id, "user", XRAY_JOB_KIND, target=file_id,
            details={"xray_id": record.xray_id, "sha256": xray.sha256,
                     "formula_count": xray.formula_count,
                     "inconsistency_count": len(xray.inconsistencies),
                     "cycle_count": len(xray.cycles),
                     "broken_reference_count": len(xray.broken_references)})
        return {"xray_id": record.xray_id, "file_id": file_id}

    def _store(self, project_id: str, file_id: str, params: XRayRequest, xray: WorkbookXRay,
               index: bytes | None = None) -> XRayRecord:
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
                if index is not None:
                    # Only the latest index per file is kept (derived data; bounded database and backup size).
                    conn.execute("DELETE FROM xray_indexes WHERE file_id = ?", (file_id,))
                    conn.execute("INSERT INTO xray_indexes (xray_id, file_id, created_at, format, size_bytes, data)"
                                 " VALUES (?, ?, ?, ?, ?, ?)",
                                 (record.xray_id, file_id, to_db(now), INDEX_FORMAT, len(index), index))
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
