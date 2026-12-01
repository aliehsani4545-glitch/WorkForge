"""Schedule exports: Excel files written into the project's export folder, never over an original.

The bytes are served only to the desktop main process (a main-only route), which saves them through
a native Save dialog. Records are kept per project; a blocked write-back keeps its measured losses.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import tempfile
from pathlib import Path
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_export import (build_standalone, plan_writeback, validate_standalone, validate_writeback,
                                         write_copy)
from app.engines.schedule_export.reimport import reimport_standalone, reimport_writeback
from app.engines.scheduling import apply_scenario
from app.engines.workbook_structure.preservation import check_preservation
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.schedule_export import ScheduleExportRecord, ScheduleExportRequest
from app.models.scheduling import ScheduleResult, ScheduleRun, SchedulingProblem
from app.models.workbook_structure import FeaturePreservation, WorkbookStructureRecord
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.grants import GrantService
from app.storage.layout import DataLayout
from app.storage.schedule_store import ScheduleService, fingerprint
from app.storage.timeutil import to_db, utcnow
from app.storage.xray_store import XRayService

SCHEDULE_EXPORT_JOB_KIND = "scheduling.export"
EXPORTS_SUBDIR = "exports"
EXPORT_ID_RE = re.compile(r"SCX-[0-9]{8}-[0-9a-f]{8}")
EXPORT_FILE_RE = re.compile(r"SCX-[0-9]{8}-[0-9a-f]{8}\.(?:xlsx|xlsm)")
MEDIA = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12"}


def _not_found() -> NotFoundError:
    return NotFoundError("Schedule export not found", code="schedule_export_not_found")


def select_result(run: ScheduleRun, key: str) -> tuple[SchedulingProblem, ScheduleResult, str]:
    if key == "baseline":
        return run.request.problem, run.baseline, "Baseline"
    for sc in run.scenarios:
        if sc.scenario_id == key:
            spec = next((s for s in run.request.scenarios if s.id == key), None)
            if spec is None:
                break
            problem, _w = apply_scenario(run.request.problem, spec)
            return problem, sc.result, f"Scenario: {sc.name}"
    raise ValidationFailed(f"The run has no result '{key}'", code="unknown_result")


class ScheduleExportService:
    def __init__(self, layout: DataLayout, databases: ProjectDatabases, grants: GrantService, audit: AuditService,
                 jobs: JobRunner, xray: XRayService, scheduling: ScheduleService) -> None:
        self._layout = layout
        self._dbs = databases
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._xray = xray
        self._scheduling = scheduling

    # ------------------------------------------------------------- start
    def start(self, project_id: str, req: ScheduleExportRequest) -> Job:
        run = self._scheduling.get_run(project_id, req.run_id)
        problem, result, label = select_result(run, req.result)
        if not result.assignments:
            raise ValidationFailed("This result has no schedule to export", code="nothing_to_export")
        if req.mode == "write_back":
            if not req.model_id:
                raise ValidationFailed("Write-back needs the imported model", code="model_required")
            model = self._scheduling.get_model(project_id, req.model_id)
            if model.source is None:
                raise ValidationFailed("This model was not imported from a workbook", code="writeback_unavailable")
            row = self._xray._workbook_row(project_id, model.source.file_id)  # raises if the file was detached
            grant_id = str(row["grant_id"])
            if req.accept_losses:
                blocked = self.get(project_id, req.blocked_export_id) if req.blocked_export_id else None
                if (blocked is None or blocked.status != "blocked" or blocked.model_id != model.id
                        or blocked.run_id != run.id or blocked.result != req.result
                        or blocked.source_sha256 != model.source.sha256):
                    raise ValidationFailed("Accepting losses needs the blocked export of the same run, result, model "
                                           "and workbook, so that the accepted losses are the ones that were shown",
                                           code="losses_not_shown")
        else:
            model, grant_id = None, ""

        def job(ctx: JobContext) -> dict[str, Any]:
            if req.mode == "new_workbook":
                rec = self._standalone(ctx, project_id, run, req, problem, result, label)
            else:
                assert model is not None
                rec = self._writeback(ctx, project_id, run, req, problem, result, model, grant_id)
            ctx.report(1.0, "Done")
            return {"export_id": rec.export_id, "status": rec.status}

        return self._jobs.submit(SCHEDULE_EXPORT_JOB_KIND, job, project_id=project_id)

    # ------------------------------------------------------------- modes
    def _standalone(self, ctx: JobContext, project_id: str, run: ScheduleRun, req: ScheduleExportRequest,
                    problem: SchedulingProblem, result: ScheduleResult, label: str) -> ScheduleExportRecord:
        ctx.report(0.1, "Building the workbook")
        opt = result.optimisation
        about: list[tuple[str, Any]] = [
            ("Generated by", "WorkForge (offline; no AI)"), ("Contents", "Values only: no formulas, no macros"),
            ("Run", run.id), ("Run created", run.created_at.isoformat(timespec="seconds")),
            ("Problem", run.problem_name), ("Problem fingerprint (SHA-256)", run.problem_fingerprint),
            ("Result", label), ("Status", result.status.value), ("Status explanation", result.status_explanation),
            ("Optimisation quality", opt.quality.value if opt else "not reported"),
            ("Optimisation explanation", opt.explanation if opt else ""),
            ("Objective", opt.objective if opt else result.objective),
            ("Proven lower bound", (opt.lower_bound if opt else result.best_bound)),
            ("Gap %", opt.gap_percent if opt else None),
            ("Hard-rule violations (independent check)", len(result.hard_violations)),
            ("Coverage shortfalls", len(result.coverage_shortfalls)),
            ("Start date", problem.start_date), ("Days", problem.days), ("Employees", len(problem.employees)),
        ]
        with tempfile.TemporaryDirectory(prefix="wf-export-") as tmp:
            out = Path(tmp) / "export.xlsx"
            build_standalone(out, problem, result, about, label)
            ctx.check_cancelled()
            ctx.report(0.7, "Reopening the written file to validate it")
            validation = validate_standalone(out, problem, result)
            ctx.report(0.85, "Reading the file back with the importer (independent check)")
            validation = _with_independent(validation, *reimport_standalone(out, problem, result))
            data = out.read_bytes()
        if not validation.ok:
            raise ValidationFailed("The written workbook did not validate; nothing was stored",
                                   code="export_validation_failed", details=validation.model_dump())
        summary = (f"Standalone workbook: {len(problem.employees)} employees x {problem.days} days, "
                   f"{len(result.assignments)} shifts. Reopened and every grid cell checked "
                   f"({validation.cells_checked} cells, 0 mismatches); read back independently by the importer "
                   f"({validation.independent_cells_checked} cells, 0 mismatches). Values only.")
        return self._store(project_id, run, req, ".xlsx", data, validation=validation, summary=summary,
                           warnings=[])

    def _writeback(self, ctx: JobContext, project_id: str, run: ScheduleRun, req: ScheduleExportRequest,
                   problem: SchedulingProblem, result: ScheduleResult, model: Any, grant_id: str
                   ) -> ScheduleExportRecord:
        source = model.source
        ctx.report(0.02, "Resolving the imported workbook")
        path = self._grants.resolve_grant(grant_id)
        warnings_: list[str] = []
        if fingerprint(model.problem) != run.problem_fingerprint:
            warnings_.append("The run was solved from a problem that differs from the current model; employees are "
                             "matched by id")
        ctx.report(0.05, "Planning which cells change")
        plan = plan_writeback(path, source, model.problem.start_date, problem, result)
        ctx.check_cancelled()
        ext = path.suffix.lower()
        if not req.accept_losses:
            ctx.report(0.15, "Measuring what a save would lose (temporary copy)")
            pres = self._stored_preservation(project_id, source.file_id, source.sha256) or check_preservation(path)
            ctx.check_cancelled()
            if not pres.safe_to_save_with_library:
                summary = ("Not written: a save would lose or change features of this workbook (listed below). "
                           "Review the losses, then export again and accept them, or export a new workbook.")
                return self._store(project_id, run, req, None, None, source=(source.file_id, source.sha256),
                                   plan=plan.model, preservation=pres, summary=summary, warnings=warnings_)
        ctx.report(0.4, "Writing a copy")
        with tempfile.TemporaryDirectory(prefix="wf-export-") as tmp:
            out = Path(tmp) / ("export" + ext)
            skipped = write_copy(path, out, plan)
            if skipped:
                warnings_.append(f"{len(skipped)} cell(s) are merged and were not written")
            ctx.check_cancelled()
            ctx.report(0.6, "Reopening the copy and comparing it with the original")
            validation, pres, recalc = validate_writeback(path, out, plan)
            ctx.check_cancelled()
            ctx.report(0.85, "Reading the copy back with the importer (independent check)")
            validation = _with_independent(validation, *reimport_writeback(path, out, source, model.problem.start_date,
                                                                           problem, result))
            data = out.read_bytes()
        unchanged = sha256_file(path) == source.sha256
        if not validation.ok or not unchanged:
            raise ValidationFailed("The written copy did not validate; nothing was stored",
                                   code="export_validation_failed",
                                   details={"validation": validation.model_dump(), "original_unchanged": unchanged})
        if not recalc:
            warnings_.append("The copy does not ask Excel to recalculate on open; formula results may be stale")
        warnings_.append("Cached formula results are not kept by the library save; Excel recalculates them when the "
                         "copy is opened. Other programs may show empty formula results")
        if plan.model.sheet_state != "visible":
            warnings_.append(f"The schedule was written into a {plan.model.sheet_state} sheet; macros in the workbook "
                             "may overwrite it when they run")
        state = "kept every counted feature" if pres.safe_to_save_with_library else "LOST OR CHANGED features"
        summary = (f"Copy written: {plan.model.cells_to_change} cell(s) changed and read back "
                   f"({validation.mismatches} mismatches); the importer decoded "
                   f"{validation.independent_cells_checked} cell(s) of the copy independently "
                   f"({validation.independent_mismatches} mismatches); {plan.model.formula_cells_skipped} formula cell(s) never "
                   f"overwritten; {plan.model.unwritable_cells} assignment(s) could not be expressed. Compared with the "
                   f"original outside the changed cells, the copy {state}. The original is unchanged.")
        return self._store(project_id, run, req, ext, data, source=(source.file_id, source.sha256), plan=plan.model,
                           preservation=pres, validation=validation, original_unchanged=True, recalc=recalc,
                           summary=summary, warnings=warnings_)

    def _stored_preservation(self, project_id: str, file_id: str, sha: str) -> FeaturePreservation | None:
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM workbook_structures WHERE file_id = ? AND sha256 = ?"
                               " ORDER BY seq DESC LIMIT 1", (file_id, sha)).fetchone()
        if row is None:
            return None
        return WorkbookStructureRecord.model_validate_json(row["record"]).preservation

    # ------------------------------------------------------------- storage
    def _store(self, project_id: str, run: ScheduleRun, req: ScheduleExportRequest, ext: str | None,
               data: bytes | None, *, summary: str, warnings: list[str], source: tuple[str, str] | None = None,
               plan: Any = None, preservation: FeaturePreservation | None = None, validation: Any = None,
               original_unchanged: bool | None = None, recalc: bool | None = None) -> ScheduleExportRecord:
        now = utcnow()
        export_id = f"SCX-{now:%Y%m%d}-{secrets.token_hex(4)}"
        file_name = sha = size = None
        exports_dir = self._layout.project_dir(project_id) / EXPORTS_SUBDIR
        if data is not None and ext is not None:
            file_name = export_id + ext
            sha = hashlib.sha256(data).hexdigest()
            size = len(data)
            _write_atomic(exports_dir, file_name, data)
        record = ScheduleExportRecord(
            export_id=export_id, project_id=project_id, run_id=run.id, result=req.result, mode=req.mode,
            created_at=now, status="written" if file_name else "blocked", file_name=file_name, sha256=sha,
            size_bytes=size, model_id=req.model_id if req.mode == "write_back" else None,
            accepted_losses_of=req.blocked_export_id if req.accept_losses else None,
            source_file_id=source[0] if source else None,
            source_sha256=source[1] if source else None, plan=plan, preservation=preservation, validation=validation,
            original_unchanged=original_unchanged, recalculate_on_open=recalc, warnings=warnings, summary=summary)
        try:
            with self._dbs.connect(project_id) as conn:
                with transaction(conn):
                    conn.execute("INSERT INTO schedule_exports (id, run_id, created_at, status, file_name, sha256,"
                                 " record) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (export_id, run.id, to_db(now), record.status, file_name, sha,
                                  record.model_dump_json()))
        except BaseException:
            if file_name:
                (exports_dir / file_name).unlink(missing_ok=True)
            raise
        self._audit.record_audit(project_id, "user", "schedule.exported" if file_name else "schedule.export_blocked",
                                 target=export_id,
                                 details={"run_id": run.id, "result": req.result, "mode": req.mode,
                                          "accept_losses": req.accept_losses, "sha256": sha, "size_bytes": size,
                                          "source_file_id": record.source_file_id,
                                          "source_sha256": record.source_sha256,
                                          "cells_changed": plan.cells_to_change if plan else None,
                                          "safe_save": preservation.safe_to_save_with_library if preservation
                                          else None})
        return record

    def list(self, project_id: str, run_id: str | None = None) -> list[ScheduleExportRecord]:
        with self._dbs.connect(project_id) as conn:
            if run_id:
                rows = conn.execute("SELECT record FROM schedule_exports WHERE run_id = ? ORDER BY seq DESC",
                                    (run_id,)).fetchall()
            else:
                rows = conn.execute("SELECT record FROM schedule_exports ORDER BY seq DESC LIMIT 200").fetchall()
        return [ScheduleExportRecord.model_validate_json(r["record"]) for r in rows]

    def get(self, project_id: str, export_id: str) -> ScheduleExportRecord:
        if not EXPORT_ID_RE.fullmatch(export_id):
            raise _not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM schedule_exports WHERE id = ?", (export_id,)).fetchone()
        if row is None:
            raise _not_found()
        return ScheduleExportRecord.model_validate_json(row["record"])

    def content(self, project_id: str, export_id: str) -> tuple[bytes, str, str]:
        rec = self.get(project_id, export_id)
        name = rec.file_name
        if name is None or not EXPORT_FILE_RE.fullmatch(name):
            raise NotFoundError("This export has no file (it was blocked)", code="schedule_export_not_written")
        exports_dir = (self._layout.project_dir(project_id) / EXPORTS_SUBDIR).resolve()
        path = (exports_dir / name).resolve()
        if path.parent != exports_dir or not path.is_file():
            raise _not_found()
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != rec.sha256:
            raise ValidationFailed("The stored export file was modified", code="export_tampered")
        return data, MEDIA[path.suffix.lower()], name


def _with_independent(v: Any, checked: int, problems: list[str]) -> Any:
    return v.model_copy(update={"independent_cells_checked": checked, "independent_mismatches": len(problems),
                                "independent_examples": problems[:10],
                                "ok": v.ok and not problems and checked > 0})


def _write_atomic(directory: Path, file_name: str, data: bytes) -> None:
    if not EXPORT_FILE_RE.fullmatch(file_name):  # pragma: no cover - names are generated
        raise ValueError("invalid export file name")
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / file_name
    tmp = directory / (file_name + ".partial")
    try:
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

