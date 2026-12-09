"""Analysis exports for every module: one document model, seven formats, a local history.

An export is a background job: it reads the stored result (never re-runs an analysis), builds an
:class:`ExportDocument` through the module's adapter, applies the current view when asked, renders the
format and writes the file into the project's export folder. The bytes are served only to the desktop
main process (a main-only route), which saves them through a native Save dialog. The history lives in the
project database (module, time, source file, format, settings); nothing leaves the machine.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.export import adapters as ad
from app.engines.export.document import ExportDocument, Tick
from app.engines.export.render_data import render_charts, render_csv, render_html, render_json, render_xlsx, slug
from app.engines.export.render_pdf import render_pdf
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.exports import (AnalysisExportRecord, AnalysisExportRequest, ExportCapabilities, ExportFormatInfo)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.layout import DataLayout
from app.storage.timeutil import to_db, utcnow

ANALYSIS_EXPORT_JOB_KIND = "analysis.export"
EXPORTS_SUBDIR = "exports"
EXPORT_ID_RE = re.compile(r"EXP-[0-9]{8}-[0-9a-f]{8}")
EXPORT_FILE_RE = re.compile(r"EXP-[0-9]{8}-[0-9a-f]{8}\.(?:pdf|xlsx|csv|zip|json|html|png|svg)")
MEDIA = {".pdf": "application/pdf",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".csv": "text/csv; charset=utf-8", ".zip": "application/zip", ".json": "application/json",
         ".html": "text/html; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml"}
FORMATS = [
    ExportFormatInfo(format="pdf", label="PDF report", description="Headings, contents, page numbers, charts and "
                     "warnings; very long tables are capped (the other formats hold every row)", needs_chart=False),
    ExportFormatInfo(format="xlsx", label="Excel workbook", description="One sheet per table with typed columns, a "
                     "report sheet, a column dictionary and chart data", needs_chart=False),
    ExportFormatInfo(format="csv", label="CSV (ZIP)", description="UTF-8 CSV files in a ZIP with metadata.json and "
                     "README.txt (status, warnings and, for a current view, the filters)", needs_chart=False),
    ExportFormatInfo(format="json", label="JSON", description="The complete engine payload plus the document",
                     needs_chart=False),
    ExportFormatInfo(format="html", label="HTML", description="A self-contained page with inline SVG charts",
                     needs_chart=False),
    ExportFormatInfo(format="png", label="PNG chart", description="Charts as images (several charts are zipped)",
                     needs_chart=True),
    ExportFormatInfo(format="svg", label="SVG chart", description="Charts as vector images (several are zipped)",
                     needs_chart=True),
]
MODES = {"full": "Full report: everything the engine produced",
         "view": "Current view: the table as filtered, sorted and selected on screen (labelled as filtered)"}
# Which stored sources each module may export.
MODULE_SOURCES: dict[str, set[str]] = {
    "workbook_xray": {"xray"}, "data_studio": {"quality", "result"}, "rule_builder": {"rule_run", "result"},
    "statistics_lab": {"result"}, "simulation_lab": {"result"}, "optimization_lab": {"result"},
    "graph_studio": {"result"}, "scheduling_lab": {"schedule_run", "result"}, "comparison_studio": {"result"},
    "report_studio": {"report", "result"}, "model_studio": {"result"}, "review_center": {"review_findings"},
}


def _not_found() -> NotFoundError:
    return NotFoundError("Analysis export not found", code="analysis_export_not_found")


class AnalysisExportService:
    def __init__(self, layout: DataLayout, databases: ProjectDatabases, audit: AuditService, jobs: JobRunner,
                 services: Any, app_version: str) -> None:
        self._layout = layout
        self._dbs = databases
        self._audit = audit
        self._jobs = jobs
        self._services = services  # late-bound container (callable)
        self._version = app_version

    @staticmethod
    def capabilities() -> ExportCapabilities:
        return ExportCapabilities(modules=dict(ad.MODULE_LABELS), formats=FORMATS, modes=MODES)

    # ------------------------------------------------------------- build
    def _require(self, value: str | None, field: str) -> str:
        if not value:
            raise ValidationFailed(f"The export source needs '{field}'", code="source_incomplete")
        return value

    def build_document(self, project_id: str, req: AnalysisExportRequest, now: datetime | None = None
                       ) -> ExportDocument:
        """Read the stored source and build the full document (no view applied)."""
        svc = self._services()
        project = svc.projects.get(project_id)
        ctx = ad.Ctx(project.name, self._version, now or utcnow())
        src = req.source
        if src.kind not in MODULE_SOURCES[req.module]:
            raise ValidationFailed(f"{ad.MODULE_LABELS[req.module]} cannot export a '{src.kind}' source",
                                   code="source_not_supported")
        if src.kind == "xray":
            file_id = self._require(src.file_id, "file_id")
            record = svc.xray.latest(project_id, file_id)
            name = svc.project_files.get(project_id, file_id).name
            return ad.xray_document(record, svc.xray.list_exceptions(project_id, file_id), ctx, name,
                                    index=svc.xray.index_for(project_id, file_id, record.xray_id),
                                    focus=[f for f in svc.xray.list_focus(project_id, file_id) if not f.stale])
        if src.kind == "result":
            item = svc.results.get(project_id, self._require(src.result_id, "result_id"))
            owner = ad.RESULT_MODULES.get(item.result.module)
            if owner is not None and owner != req.module:
                raise ValidationFailed(f"Result {item.result.id} belongs to {ad.MODULE_LABELS[owner]}, not "
                                       f"{ad.MODULE_LABELS[req.module]}", code="result_module_mismatch")
            return ad.result_document(item, ctx, req.module)
        if src.kind == "quality":
            file_id = self._require(src.file_id, "file_id")
            rec = svc.quality.latest(project_id, file_id, self._require(src.table_id, "table_id"))
            return ad.quality_document(rec, ctx, svc.project_files.get(project_id, file_id).name, None)
        if src.kind == "rule_run":
            return ad.rule_run_document(svc.rules.get_run(project_id, self._require(src.run_id, "run_id")), ctx)
        if src.kind == "schedule_run":
            return ad.schedule_run_document(svc.scheduling.get_run(project_id, self._require(src.run_id, "run_id")),
                                            ctx)
        if src.kind == "review_findings":
            return ad.review_findings_document(svc.review_loop.list_findings(project_id),
                                               svc.review_loop.internal_findings(project_id), ctx)
        if src.kind == "report":
            resolved = svc.reports.resolve(project_id, self._require(src.report_id, "report_id"), ctx.now)
            return ad.report_document(resolved, ctx)
        raise ValidationFailed("Unknown export source", code="source_not_supported")  # pragma: no cover

    def render(self, doc: ExportDocument, req: AnalysisExportRequest, tick: Tick | None = None
               ) -> tuple[bytes, list[str], str]:
        fmt = req.format
        if fmt == "pdf":
            data, notes = render_pdf(doc, tick)
            return data, notes, "pdf"
        if fmt == "xlsx":
            data, notes = render_xlsx(doc, tick)
            return data, notes, "xlsx"
        if fmt == "csv":
            return render_csv(doc)
        if fmt == "json":
            data, notes = render_json(doc, tick)
            return data, notes, "json"
        if fmt == "html":
            data, notes = render_html(doc, tick)
            return data, notes, "html"
        try:
            return render_charts(doc, fmt, req.chart_id)
        except LookupError as exc:
            if exc.args and exc.args[0] == "no_charts":
                raise ValidationFailed("This export has no chart to render as an image", code="no_charts") from exc
            raise ValidationFailed(f"Unknown chart '{req.chart_id}'", code="unknown_chart") from exc

    def _apply_mode(self, doc: ExportDocument, req: AnalysisExportRequest) -> tuple[ExportDocument, int | None,
                                                                                    int | None]:
        if req.mode != "view":
            return doc, None, None
        if req.view is None:
            raise ValidationFailed("A current-view export needs the view (table, filters, sort, selection)",
                                   code="view_required")
        table = next((t for t in doc.tables() if t.id == req.view.table), None)
        if table is None:
            raise ValidationFailed(f"The export has no table '{req.view.table}'", code="unknown_view_table")
        try:
            doc = ad.apply_mode(doc, "view", req.view)
        except KeyError as exc:
            raise ValidationFailed(f"Unknown column in the view: {exc.args[0]}", code="unknown_view_column") from exc
        shown = doc.tables()[0]
        return doc, len(shown.rows), len(table.rows)

    # ------------------------------------------------------------- start (job)
    def start(self, project_id: str, req: AnalysisExportRequest) -> Job:
        self._services().projects.get(project_id)
        if req.module not in MODULE_SOURCES or req.source.kind not in MODULE_SOURCES[req.module]:
            raise ValidationFailed(f"{ad.MODULE_LABELS.get(req.module, req.module)} cannot export a "
                                   f"'{req.source.kind}' source", code="source_not_supported")
        if req.mode == "view" and req.view is None:
            raise ValidationFailed("A current-view export needs the view", code="view_required")
        if req.mode == "view" and req.format in ("png", "svg"):
            raise ValidationFailed("Charts are part of the full report; a current-view export holds one table "
                                   "(choose PDF, XLSX, CSV, JSON or HTML)", code="charts_not_in_view")

        def job(ctx: JobContext) -> dict[str, Any]:
            ctx.report(0.05, "Reading the stored result")
            doc = self.build_document(project_id, req)
            ctx.check_cancelled()
            ctx.report(0.3, "Applying the view" if req.mode == "view" else "Preparing the full report")
            doc, shown, total = self._apply_mode(doc, req)
            ctx.check_cancelled()
            ctx.report(0.45, f"Rendering {req.format.upper()}")

            def tick(message: str) -> None:
                ctx.check_cancelled()
                ctx.report(None, message)

            data, notes, ext = self.render(doc, req, tick)
            ctx.check_cancelled()
            ctx.report(0.9, "Saving the export")
            rec = self._store(project_id, req, doc, data, notes, ext, shown, total)
            ctx.report(1.0, "Done")
            return {"export_id": rec.id, "file_name": rec.suggested_file_name, "size_bytes": rec.size_bytes}

        return self._jobs.submit(ANALYSIS_EXPORT_JOB_KIND, job, project_id=project_id)

    # ------------------------------------------------------------- storage
    def _store(self, project_id: str, req: AnalysisExportRequest, doc: ExportDocument, data: bytes, notes: list[str],
               ext: str, shown: int | None, total: int | None) -> AnalysisExportRecord:
        now = utcnow()
        export_id = f"EXP-{now:%Y%m%d}-{secrets.token_hex(4)}"
        file_name = f"{export_id}.{ext}"
        base = slug(doc.source_file_name or doc.title, 50)
        suggested = (f"WorkForge-{slug(doc.module_label, 30)}-{base}-{now:%Y%m%d-%H%M}"
                     f"{'-view' if req.mode == 'view' else ''}.{ext}")
        exports_dir = self._layout.project_dir(project_id) / EXPORTS_SUBDIR
        _write_atomic(exports_dir, file_name, data)
        settings = {"export": {"format": req.format, "mode": req.mode, "chart_id": req.chart_id,
                               "view": req.view.model_dump(mode="json") if req.view else None},
                    "analysis": doc.parameters, "engine": doc.engine, "engine_version": doc.engine_version,
                    "workforge_version": doc.workforge_version}
        record = AnalysisExportRecord(
            id=export_id, project_id=project_id, module=req.module, module_label=doc.module_label, source=req.source,
            source_label=doc.source_label, source_file_name=doc.source_file_name,
            source_file_sha256=doc.source_file_sha256, source_sha256=doc.source_sha256 or "", format=req.format,
            mode=req.mode, view=req.view, settings=settings, created_at=now, status="completed", file_name=file_name,
            suggested_file_name=suggested, media_type=MEDIA["." + ext], size_bytes=len(data),
            output_sha256=hashlib.sha256(data).hexdigest(), analysis_complete=doc.complete, rows_exported=shown,
            rows_total=total, warnings=len(doc.warnings), notes=notes)
        try:
            with self._dbs.connect(project_id) as conn:
                with transaction(conn):
                    conn.execute("INSERT INTO analysis_exports (id, module, created_at, status, record)"
                                 " VALUES (?, ?, ?, ?, ?)",
                                 (export_id, req.module, to_db(now), record.status, record.model_dump_json()))
        except BaseException:
            (exports_dir / file_name).unlink(missing_ok=True)
            raise
        self._audit.record_audit(project_id, "user", "analysis.exported", target=export_id,
                                 details={"module": req.module, "source": req.source.model_dump(mode="json"),
                                          "format": req.format, "mode": req.mode, "size_bytes": len(data),
                                          "sha256": record.output_sha256, "analysis_complete": doc.complete,
                                          "rows_exported": shown, "rows_total": total})
        return record

    def list(self, project_id: str, module: str | None = None, limit: int = 200) -> list[AnalysisExportRecord]:
        self._services().projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            if module:
                rows = conn.execute("SELECT record FROM analysis_exports WHERE module = ? ORDER BY seq DESC LIMIT ?",
                                    (module, limit)).fetchall()
            else:
                rows = conn.execute("SELECT record FROM analysis_exports ORDER BY seq DESC LIMIT ?",
                                    (limit,)).fetchall()
        return [AnalysisExportRecord.model_validate_json(r["record"]) for r in rows]

    def get(self, project_id: str, export_id: str) -> AnalysisExportRecord:
        self._services().projects.get(project_id)
        if not EXPORT_ID_RE.fullmatch(export_id):
            raise _not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT record FROM analysis_exports WHERE id = ?", (export_id,)).fetchone()
        if row is None:
            raise _not_found()
        return AnalysisExportRecord.model_validate_json(row["record"])

    def content(self, project_id: str, export_id: str) -> tuple[bytes, str, str]:
        rec = self.get(project_id, export_id)
        if not EXPORT_FILE_RE.fullmatch(rec.file_name):
            raise _not_found()
        exports_dir = (self._layout.project_dir(project_id) / EXPORTS_SUBDIR).resolve()
        path = (exports_dir / rec.file_name).resolve()
        if path.parent != exports_dir or not path.is_file():
            raise NotFoundError("The export file is no longer in the project folder", code="export_file_missing")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != rec.output_sha256:
            raise ValidationFailed("The stored export file was modified", code="export_tampered")
        return data, rec.media_type, rec.suggested_file_name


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
