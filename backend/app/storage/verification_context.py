"""Project-backed :class:`~app.engines.cross_validation.VerificationContext`.

One instance serves one verification job (one finding, or every finding of an
import). It is read-only: project files are only ever read through their
grants, never written, and nothing in the project database is changed.

Per-job caches: the live SHA-256 of each file (streamed once), loaded tables,
the latest X-Ray record per file and openpyxl workbooks opened for cached cell
values. Call :meth:`close` when the job ends (Windows keeps read-only
workbooks open otherwise).

File resolution (``resolve_file``): ``file_id`` (project file id, ``pfl_...``),
else ``source_id`` (a review package's ``source_id`` *is* the project file id),
else the exact file name among the project's files (``Ambiguous`` when several
match). A given ``sha256`` must equal the file's **current** content hash,
otherwise the reference resolves to ``NotFound`` with the reason.

X-Ray freshness: :meth:`get_xray` returns the latest stored X-Ray only when it
was made from the file's current content (its sha256 equals the live hash).
Otherwise it returns ``None`` (so the formula method reports "Run Workbook
X-Ray") and records the staleness in :attr:`stale_xrays`; the review service
adds it to the verification record as a limitation.

Usage tracking: every file the engine touches (resolution, tables, X-Ray, cell
values, rule tables) is recorded in :attr:`used_files` with its current hash;
the service resets it per finding with :meth:`begin_finding`.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
import polars as pl
from openpyxl.utils import coordinate_to_tuple

from app.core.errors import NotFoundError, ValidationFailed, WorkForgeError
from app.engines.cross_validation.providers import (Ambiguous, FileRef, FileResolution, NotFound,
                                                   OptimizationModelRef, ResultRef, ScheduleModelRef)
from app.engines.datasets import LoadedTable, list_tables, load_table
from app.engines.file_intelligence.cached_values import empty_text_formula_cells
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.optimization.model import fingerprint_model
from app.models.optimization import SavedOptimizationModel
from app.models.results import RESULT_ID_PATTERN, AnalysisResult
from app.models.rules import ReferenceRule, Rule
from app.models.xray import WorkbookXRay, XRayRecord
from app.storage.audit import ProjectDatabases
from app.storage.fingerprints import current_file_hashes
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.schedule_store import ScheduleModel, fingerprint

WORKBOOK_EXTENSIONS = frozenset({"xlsx", "xlsm"})
MAX_CACHED_TABLES = 32


class ProjectVerificationContext:
    def __init__(self, databases: ProjectDatabases, grants: GrantService, project_id: str, *,
                 cancel_check: Callable[[], None] | None = None) -> None:
        self._dbs = databases
        self._grants = grants
        self._project_id = project_id
        self._cancel = cancel_check
        self._files: list[dict[str, str]] | None = None
        self._hashes: dict[str, str | None] = {}
        self._tables: dict[tuple[str, str], LoadedTable] = {}
        self._xrays: dict[str, XRayRecord | None] = {}
        self._workbooks: dict[str, Any] = {}
        self._empty_text: dict[str, dict[str, set[tuple[int, int]]]] = {}
        self.used_files: dict[str, str | None] = {}
        self.stale_xrays: dict[str, dict[str, str]] = {}

    # ------------------------------------------------------------- lifecycle
    def check_cancelled(self) -> None:
        if self._cancel is not None:
            self._cancel()

    def begin_finding(self) -> None:
        self.used_files = {}
        self.stale_xrays = {}

    def close(self) -> None:
        for wb in self._workbooks.values():
            try:
                wb.close()
            except Exception:  # noqa: BLE001 - best effort
                pass
        self._workbooks.clear()
        self._tables.clear()

    def __enter__(self) -> ProjectVerificationContext:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------- helpers
    def _project_files(self) -> list[dict[str, str]]:
        if self._files is None:
            with self._dbs.connect(self._project_id) as conn:
                rows = conn.execute("SELECT id, grant_id, name, extension FROM project_files ORDER BY seq").fetchall()
            self._files = [{"id": str(r["id"]), "grant_id": str(r["grant_id"]), "name": str(r["name"]),
                            "extension": str(r["extension"]).lstrip(".").lower()} for r in rows]
        return self._files

    def _file(self, file_id: str) -> dict[str, str]:
        if is_project_file_id(file_id):
            for f in self._project_files():
                if f["id"] == file_id:
                    return f
        raise NotFoundError(f"Project file {file_id!r} not found", code="not_found", details={"file_id": file_id})

    def _path(self, file_id: str) -> Path:
        return self._grants.resolve_grant(self._file(file_id)["grant_id"])

    def file_hash(self, file_id: str) -> str | None:
        """Current SHA-256 of the file (streamed once per job), ``None`` when it cannot be read."""
        if file_id not in self._hashes:
            try:
                self._hashes[file_id] = sha256_file(self._path(file_id), cancel_check=self._cancel)
            except (WorkForgeError, OSError):
                self._hashes[file_id] = None
        return self._hashes[file_id]

    def _use(self, file_id: str) -> None:
        self.used_files[file_id] = self.file_hash(file_id)

    def _ref(self, f: dict[str, str]) -> FileRef:
        return FileRef(file_id=f["id"], name=f["name"], sha256=self.file_hash(f["id"]), source_id=f["id"])

    # ------------------------------------------------------------- protocol
    def resolve_file(self, ref: dict[str, Any]) -> FileResolution:
        files = self._project_files()
        key = None
        if isinstance(ref.get("file_id"), str) and ref["file_id"]:
            key, matches = "file_id", [f for f in files if f["id"] == ref["file_id"]]
        elif isinstance(ref.get("source_id"), str) and ref["source_id"]:
            key, matches = "source_id", [f for f in files if f["id"] == ref["source_id"]]
        elif isinstance(ref.get("file"), str) and ref["file"]:
            key, matches = "file", [f for f in files if f["name"] == ref["file"]]
        elif isinstance(ref.get("sha256"), str) and ref["sha256"]:
            key = "sha256"
            matches = [f for f in files if self.file_hash(f["id"]) == ref["sha256"].lower()]
        else:
            return NotFound("The reference names no file_id, source_id, file or sha256")
        if not matches:
            return NotFound(f"no project file matches {key}")
        if len(matches) > 1:
            return Ambiguous(candidates=[self._ref(f) for f in matches])
        f = matches[0]
        current = self.file_hash(f["id"])
        self._use(f["id"])
        if current is None:
            return NotFound(f"project file {f['name']} ({f['id']}) is missing or unreadable")
        wanted = ref.get("sha256")
        if isinstance(wanted, str) and wanted and wanted.lower() != current:
            return NotFound(f"sha256 mismatch: the reference names {wanted[:64]} but {f['name']} ({f['id']}) "
                            f"currently has sha256 {current}")
        return self._ref(f)

    def get_xray(self, file_id: str) -> WorkbookXRay | None:
        self._use(file_id)
        if file_id not in self._xrays:
            with self._dbs.connect(self._project_id) as conn:
                row = conn.execute("SELECT record FROM workbook_xrays WHERE file_id = ? ORDER BY seq DESC LIMIT 1",
                                   (file_id,)).fetchone()
            self._xrays[file_id] = XRayRecord.model_validate_json(row["record"]) if row is not None else None
        record = self._xrays[file_id]
        if record is None:
            return None
        current = self.file_hash(file_id)
        if current is None or record.sha256 != current:
            self.stale_xrays[file_id] = {"xray_id": record.xray_id, "xray_sha256": record.sha256,
                                         "current_sha256": current or "unavailable",
                                         "name": self._file(file_id)["name"]}
            return None
        return record.xray

    def load_table(self, file_id: str, table_id: str) -> LoadedTable:
        self._use(file_id)
        key = (file_id, table_id)
        if key not in self._tables:
            if len(self._tables) >= MAX_CACHED_TABLES:
                self._tables.pop(next(iter(self._tables)))
            self._tables[key] = load_table(self._path(file_id), table_id, cancel_check=self._cancel)
        return self._tables[key]

    def list_tables(self, file_id: str) -> list[str]:
        self._use(file_id)
        return list_tables(self._path(file_id))

    def get_rule(self, rule_id: str) -> Rule | None:
        if not isinstance(rule_id, str):
            return None
        with self._dbs.connect(self._project_id) as conn:
            try:
                row = conn.execute("SELECT record FROM rules WHERE id = ?", (rule_id,)).fetchone()
            except sqlite3.Error:
                return None
        return Rule.model_validate_json(row["record"]) if row is not None else None

    def load_rule_tables(self, rule: Rule) -> tuple[pl.DataFrame, pl.DataFrame | None]:
        df = self.load_table(rule.binding.file_id, rule.binding.table_id).df
        ref = None
        if isinstance(rule.body, ReferenceRule):
            ref = self.load_table(rule.body.reference.file_id, rule.body.reference.table_id).df
        return df, ref

    def read_cell_cached_value(self, file_id: str, sheet: str, cell: str) -> Any:
        self._use(file_id)
        f = self._file(file_id)
        if f["extension"] not in WORKBOOK_EXTENSIONS:
            raise ValidationFailed(f"{f['name']} is not an Excel workbook", code="unsupported_file")
        try:
            row, col = coordinate_to_tuple(str(cell).replace("$", "").upper())
        except (ValueError, TypeError) as exc:
            raise ValidationFailed(f"Invalid cell address {cell!r}", code="invalid_argument") from exc
        wb = self._workbooks.get(file_id)
        if wb is None:
            try:
                wb = openpyxl.load_workbook(self._path(file_id), data_only=True, read_only=True)
            except WorkForgeError:
                raise
            except Exception as exc:  # noqa: BLE001 - corrupt or unreadable workbook
                raise ValidationFailed(f"{f['name']} cannot be read as a workbook", code="unreadable_file") from exc
            self._workbooks[file_id] = wb
        titles = {n.lower(): n for n in wb.sheetnames}
        title = titles.get(str(sheet).lower())
        if title is None:
            raise NotFoundError(f"Sheet {sheet!r} not found in {f['name']}", code="sheet_not_found")
        ws = wb[title]
        value = None
        for r in ws.iter_rows(min_row=row, max_row=row, min_col=col, max_col=col, values_only=True):
            value = r[0] if r else None
            break
        if value is None:
            # openpyxl reads a formula's cached empty text as None too; that is a known value ("")
            if file_id not in self._empty_text:
                self._empty_text[file_id] = empty_text_formula_cells(self._path(file_id)) or {}
            if (row, col) in self._empty_text[file_id].get(title, set()):
                return ""
        return value

    def get_schedule_model(self, model_id: str) -> ScheduleModelRef | None:
        if not isinstance(model_id, str):
            return None
        with self._dbs.connect(self._project_id) as conn:
            try:
                row = conn.execute("SELECT record FROM schedule_models WHERE id = ?", (model_id,)).fetchone()
            except sqlite3.Error:
                return None
        if row is None:
            return None
        m = ScheduleModel.model_validate_json(row["record"])
        return ScheduleModelRef(model_id=m.id, name=m.name, version=m.version, problem=m.problem,
                                fingerprint=fingerprint(m.problem))

    def get_result(self, result_id: str) -> ResultRef | None:
        if not isinstance(result_id, str) or not re.fullmatch(RESULT_ID_PATTERN, result_id):
            return None
        with self._dbs.connect(self._project_id) as conn:
            row = conn.execute("SELECT envelope FROM analysis_results WHERE id = ?", (result_id,)).fetchone()
            hashes = current_file_hashes(conn)
        if row is None:
            return None
        r = AnalysisResult.model_validate_json(row["envelope"])
        changed, missing = [], []
        for i in r.provenance.inputs:
            if i.kind != "file" or not i.fingerprint:
                continue
            if i.ref not in hashes:
                missing.append(i.ref)
            elif hashes[i.ref] is not None and hashes[i.ref] != i.fingerprint:
                changed.append(i.ref)
        return ResultRef(result=r, changed_inputs=changed, missing_inputs=missing)

    def get_optimization_model(self, model_id: str) -> OptimizationModelRef | None:
        if not isinstance(model_id, str):
            return None
        with self._dbs.connect(self._project_id) as conn:
            row = conn.execute("SELECT record FROM optimization_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            return None
        m = SavedOptimizationModel.model_validate_json(row["record"])
        return OptimizationModelRef(model_id=m.id, name=m.name, version=m.version, model=m.model,
                                    fingerprint=fingerprint_model(m.model))
