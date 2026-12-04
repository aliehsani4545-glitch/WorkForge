"""WorkForge Review Protocol storage: review package exports (Phase 6, export side).

WorkForge never calls an AI service. The user exports a *review package* (a
file), hands it to a reviewer manually, and later imports the structured
response (import, findings and verification are built on the same schema; see
migration v5 in :mod:`app.storage.migrations`).

Exports
-------
* **One shared plan.** :meth:`ReviewService.preview` and the export job both go
  through :meth:`ReviewService._plan`: the same request validation, the same
  database snapshot of the selected files, and :func:`describe_export`, which
  derives ``included`` / ``excluded`` / the privacy notice. Preview and package
  therefore cannot diverge for the same project state. The plan reads the
  database only (never the source files).
* **Only selected files.** ``project_file_ids`` lists the sources; an empty list
  means *no* sources (never "all files"). Every selected file must belong to the
  project (404) and must have been inspected (422 ``not_inspected``): the
  package's ``sources[].sha256`` comes from the latest inspection.
* **What goes in, per selected file:** the latest inspection, the latest X-Ray,
  the latest data quality record per table, and the results of the newest rule
  run for rules whose current binding is on a selected file and whose version
  is still the one that produced the result (rule runs do not snapshot
  bindings, so an edited rule's result is left out until rules are re-run). ``source_id`` in
  the package is the project file id (``pfl_...``), so a reviewer's
  ``location.source_id`` maps straight back to the file.
* **Data extracts** (data modes only) are loaded by the job with the dataset
  loader (``max_rows_per_table`` rows per table, tables taken from the latest
  inspection and filtered by the selection). Before loading, the job hashes the
  live file; when it differs from the inspection's sha256 the job fails with
  409 ``source_changed`` (re-inspect first) instead of mixing file versions.
* **Files.** The package is written atomically (``<name>.partial`` then
  ``os.replace``) to ``projects/<pid>/exports/<review_id>.<ext>``. File names are
  chosen by the server only. The content route serves only a file whose name
  comes from the database row, after a name-pattern and containment check, and
  only when its sha256 still matches the row.

Review ids: ``REV-<YYYYMMDD>-<8 hex>`` (review packages) and
``VRS-<YYYYMMDD>-<8 hex>`` (verification responses, written by a later task).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.engines.cross_validation.catalogue import CATALOGUE
from app.engines.optimization.model import fingerprint_model
from app.engines.review_protocol.result_sections import ResultEvidence
from app.engines.review_protocol.scheduling_findings import ScheduleEvidence
from app.engines.datasets import load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.engines.review_protocol.package_builder import (DATA_MODES, RAW_VALUE_MODES, PackageContext,
                                                         build_review_package, privacy_notice)
from app.engines.review_protocol.renderers import build_package_zip, dump_json, render_package_markdown
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.data_quality import DataQualityRecord
from app.models.files import InspectionRecord, TableInspection
from app.models.reviews import ExportFormat, ExportMode, MethodDescriptor, ReviewExport, ReviewExportPreview, \
    ReviewExportRequest
from app.models.optimization import SavedOptimizationModel
from app.models.results import RESULT_ID_PATTERN, AnalysisResult
from app.models.rules import Rule, RuleRun
from app.models.xray import XRayRecord
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.fingerprints import current_file_hashes
from app.storage.grants import GrantService
from app.storage.layout import DataLayout
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.timeutil import from_db, to_db, utcnow

REVIEW_EXPORT_JOB_KIND = "review.export"
EXPORTS_SUBDIR = "exports"

REVIEW_ID_RE = re.compile(r"(?:REV|VRS)-[0-9]{8}-[0-9a-f]{8}")
EXPORT_FILE_RE = re.compile(r"(?:REV|VRS)-[0-9]{8}-[0-9a-f]{8}\.(?:json|md|zip)")
FILE_EXTENSIONS = {ExportFormat.json: ".json", ExportFormat.markdown: ".md", ExportFormat.zip: ".zip"}
MEDIA_TYPES = {".json": "application/json", ".md": "text/markdown; charset=utf-8", ".zip": "application/zip"}

# Lines in included/excluded are clipped by the package builder at 500 characters;
# describe_export keeps every line below that so preview and package stay identical.
MAX_LINE = 480
_LIST_NAMES = 20
_BASE_PACKAGE_BYTES = 40_000  # reviewer instructions, method catalogue, methodology, schemas
_BYTES_PER_CELL = 12

_COLUMNS = ("id, document_type, round, related_import_id, created_at, mode, format, file_name, sha256,"
            " size_bytes, source_file_ids, source_hashes, included, excluded")


class ReviewExportRecord(ReviewExport):
    """A stored export (review package or verification response) with its provenance."""

    document_type: Literal["review_package", "verification_response"]
    related_import_id: str | None = None
    source_file_ids: list[str]
    source_hashes: dict[str, str]
    included: list[str]
    excluded: list[str]


def new_review_id(prefix: Literal["REV", "VRS"], now: datetime) -> str:
    return f"{prefix}-{now.strftime('%Y%m%d')}-{secrets.token_hex(4)}"


def _export_not_found() -> NotFoundError:
    return NotFoundError("Review export not found", code="export_not_found")


# ---------------------------------------------------------------- plan
@dataclass
class SourceSnapshot:
    """Database state of one selected file at planning time (no file reads)."""

    file_id: str
    grant_id: str
    name: str
    extension: str
    inspection: InspectionRecord
    xray: XRayRecord | None = None
    quality: list[DataQualityRecord] = field(default_factory=list)
    rule_results: list[dict[str, Any]] = field(default_factory=list)
    extract_tables: list[TableInspection] = field(default_factory=list)

    @property
    def sha256(self) -> str:
        return self.inspection.sha256

    @property
    def is_workbook(self) -> bool:
        return self.inspection.inspection.workbook is not None


@dataclass
class ExportPlan:
    project_id: str
    project_name: str
    request: ReviewExportRequest
    sources: list[SourceSnapshot]
    rule_run_id: str | None
    included: list[str]
    excluded: list[str]
    privacy_notice: str
    estimated_size_bytes: int
    schedules: list[ScheduleEvidence] = field(default_factory=list)
    results: list[ResultEvidence] = field(default_factory=list)
    case: dict[str, Any] | None = None
    optimization_models: list[dict[str, Any]] = field(default_factory=list)
    name_pairs: list[tuple[str, str]] = field(default_factory=list)


MAX_SCRUB_VALUES = 50_000
NO_MODEL_MODES = frozenset({ExportMode.anonymized, ExportMode.findings_only})


def _source_grid_labels(conn: sqlite3.Connection, model: Any) -> list[str]:
    """Labels of every person line of the grid an imported model came from, including lines the user excluded.

    Those lines are not employees of the model, but their labels are usually names too, and File
    Intelligence metadata (e.g. table column names) can carry them; they are scrubbed like employee names.
    """
    src = model.source
    if src is None:
        return []
    names = {e.name.strip() for e in model.problem.employees}
    for row in conn.execute("SELECT record FROM schedule_imports WHERE file_id = ? AND sha256 = ? ORDER BY seq DESC",
                            (src.file_id, src.sha256)).fetchall():
        proposal = json.loads(row["record"]).get("proposal") or {}
        for cand in proposal.get("candidates", []):
            if cand.get("sheet") == src.sheet and cand.get("range") == src.range:
                labels = {str(p.get("label") or "").strip() for p in cand.get("people", [])}
                return sorted(lb for lb in labels if lb and lb not in names)
    return []


def reference_index(package: dict[str, Any], schedules: list[ScheduleEvidence],
                    plan: ExportPlan | None = None) -> dict[str, Any]:
    """Identifiers in a review package that a reviewer may cite back (checked on response import).

    Scheduling models come from the export plan, not the package's ``scheduling`` section, so a findings-only
    package (which omits that section) still records them.
    """
    models = {ev.model_id: {"fingerprint": ev.fingerprint, "employees": sorted(e.id for e in ev.problem.employees),
                            "shifts": sorted(sh.id for sh in ev.problem.shifts)} for ev in schedules}
    out: dict[str, Any] = {"finding_ids": sorted(f["finding_id"] for f in package.get("findings", [])),
                           "schedule_models": models}
    if plan is not None:
        out["result_ids"] = sorted(ev.result.id for ev in plan.results)
        out["optimization_models"] = {m["model_id"]: {"fingerprint": m["model_fingerprint"], "version": m["version"]}
                                      for m in plan.optimization_models}
        if plan.case is not None:
            out["case"] = {"case_id": plan.case["case_id"], "version": plan.case["version"],
                           "content_hash": plan.case["content_hash"]}
    return out


def _line(text: str) -> str:
    return text if len(text) <= MAX_LINE else text[: MAX_LINE - 1] + "…"


def _names(items: list[str]) -> str:
    shown = ", ".join(items[:_LIST_NAMES])
    return shown + (f" and {len(items) - _LIST_NAMES} more" if len(items) > _LIST_NAMES else "")


def describe_export(request: ReviewExportRequest, sources: list[SourceSnapshot],
                    schedules: list[ScheduleEvidence] | None = None) -> tuple[list[str], list[str], str]:
    """``(included, excluded, privacy_notice)`` for an export. Shared by preview and export job.

    Pure: depends only on the validated request and the planned snapshots.
    """
    mode = request.mode
    inc: list[str] = []
    exc: list[str] = []

    if not sources:
        inc.append("No source files selected")
    else:
        inc.append(f"Source file metadata (name, extension, size, SHA-256, sheet names) for {len(sources)} "
                   f"file(s): {_names([s.name for s in sources])}")
        xrays = [s for s in sources if s.xray is not None]
        quality = sum(len(s.quality) for s in sources)
        rules = sum(len(s.rule_results) for s in sources)
        parts = [f"File Intelligence diagnostics for {len(sources)} file(s)"]
        if xrays:
            parts.append(f"Workbook X-Ray for {len(xrays)} workbook(s)")
        if quality:
            parts.append(f"Data Intelligence for {quality} table(s)")
        if rules:
            parts.append(f"Rule Engine results for {rules} rule(s) from the latest rule run")
        inc.append("WorkForge findings: " + "; ".join(parts))
        no_xray = [s.name for s in sources if s.is_workbook and s.xray is None]
        if no_xray:
            exc.append(f"Workbook X-Ray results (not analysed yet): {_names(no_xray)}")

        if mode != ExportMode.findings_only:
            inc.append("Workbook structure and data schemas (column names, inferred types, null and distinct "
                       "counts)")
            if xrays:
                if mode == ExportMode.selected_worksheets:
                    inc.append("Formula inventory (formula text as written) for the worksheets: "
                               f"{_names(request.include_sheets)}")
                else:
                    inc.append("Formula inventory (formula text as written)")
            if rules:
                inc.append(f"Rule definitions and results ({rules} rule result(s))")
        if mode in RAW_VALUE_MODES:
            inc.append("Row-level values in finding evidence (data quality evidence, rule violation values)")
        if mode in (ExportMode.selected_worksheets, ExportMode.selected_tables):
            inc.append("Workbook structure, data schemas and data quality and rule findings are not filtered by "
                       "the selection and may describe other worksheets or tables")

    if mode == ExportMode.findings_only:
        exc.append("Workbook structure, data schemas, formula inventory and formula text, and the rules section "
                   "(violated rules still appear as findings that state the rule)")
    if mode not in RAW_VALUE_MODES:
        exc.append("Row-level values in finding evidence (only numeric aggregates are kept)")

    if mode in DATA_MODES:
        tables = [(s, t) for s in sources for t in s.extract_tables]
        if tables:
            inc.append(f"Data extracts: up to {request.max_rows_per_table} row(s) per table from {len(tables)} "
                       f"table(s): {_names([f'{t.table_id} ({s.name})' for s, t in tables])}")
            exc.append(f"Rows beyond the first {request.max_rows_per_table} of each table")
        elif sources:
            exc.append("Data extracts: no table of the selected files matches the selection")
        if mode == ExportMode.anonymized and request.anonymize_columns:
            inc.append("Pseudonymised columns (HMAC-SHA256 with a per-export key that is not exported): "
                       f"{_names(request.anonymize_columns)}")
            columns = {c.name for _, t in tables for c in t.columns}
            unmatched = [c for c in request.anonymize_columns if c not in columns]
            if unmatched and tables:
                exc.append(f"Anonymisation columns not present in any exported table: {_names(unmatched)}")
        if mode == ExportMode.selected_tables and sources:
            found = {t.table_id for s in sources for t in s.inspection.inspection.tables}
            missing = [t for t in request.include_tables if t not in found]
            if missing:
                exc.append(f"Selected tables not found in the selected files: {_names(missing)}")
        if mode == ExportMode.selected_worksheets and sources:
            found = {n for s in sources if s.is_workbook for n in s.inspection.inspection.workbook.sheet_names}
            missing = [n for n in request.include_sheets if n not in found]
            if missing:
                exc.append(f"Selected worksheets not found in the selected files: {_names(missing)}")
            flat = [s.name for s in sources if not s.is_workbook]
            if flat:
                exc.append(f"Data extracts of files without worksheets: {_names(flat)}")
    else:
        exc.append("Data extracts (row-level data)")

    for ev in schedules or []:
        parts = []
        if ev.run is not None:
            parts.append(f"findings of run {ev.run_id}")
        if ev.impact is not None:
            parts.append(f"risks of impact analysis {ev.impact.impact_id}")
        inc.append(f"Scheduling model '{ev.model_name}' ({len(ev.problem.employees)} employees identified by id, "
                   f"names withheld): " + ("; ".join(parts) if parts else "model only")
                   + ("" if mode == ExportMode.findings_only else "; the model's shifts, demand and rules"))
        if ev.run is None:
            exc.append(f"Scheduling model '{ev.model_name}': no run of its current version")
    if schedules:
        exc.append("Employee names of scheduling models (replaced by employee ids everywhere in the package)")
    if request.questions:
        inc.append(f"{len(request.questions)} question(s) for the reviewer")
    inc.append(f"Verification method catalogue ({len(CATALOGUE)} methods), reviewer instructions and the "
               "response format")
    exc.append("Original source files (never copied into the package)")
    exc.append("Inspection previews, sample values and Excel document properties (such as author)")
    anonymized = mode == ExportMode.anonymized
    return [_line(s) for s in inc], [_line(s) for s in exc], privacy_notice(mode, anonymized)


def _extra_contents(request: ReviewExportRequest, results: list[ResultEvidence], case: dict[str, Any] | None,
                    opt_models: list[dict[str, Any]]) -> list[str]:
    out = []
    if case is not None:
        moved = sum(1 for r in case["refs"] if r["status"] != "present")
        out.append(f"Case '{case['name']}' version {case['version']} (pinned references with their fingerprints and "
                   f"current status; {moved} changed or missing)")
    if results:
        raw = request.mode in RAW_VALUE_MODES
        out.append(f"{len(results)} stored result(s) with provenance and metrics"
                   + (", and their findings" if raw else "; text metric values and finding statements withheld")
                   + f": {_names([ev.result.title for ev in results])}")
    if opt_models:
        out.append(f"{len(opt_models)} saved optimization model(s) in full (variables, constraints, objectives, set "
                   f"members): {_names([m['name'] for m in opt_models])}")
    return [_line(x) for x in out]


def _estimate_size(request: ReviewExportRequest, sources: list[SourceSnapshot]) -> int:
    """Rough uncompressed size of the package JSON."""
    mode = request.mode
    total = _BASE_PACKAGE_BYTES
    for s in sources:
        total += 1_000 + 300 * len(s.inspection.inspection.diagnostics)
        if mode != ExportMode.findings_only:
            total += sum(200 + 150 * len(t.columns) for t in s.inspection.inspection.tables)
        if s.xray is not None:
            xr = s.xray.xray
            total += 1_500 * (len(xr.inconsistencies) + len(xr.broken_references) + len(xr.cycles))
            if mode != ExportMode.findings_only:
                total += 200 * len(xr.formulas) + 100 * xr.dependency_graph.node_count // 10
        total += sum(800 * len(q.report.findings) for q in s.quality)
        total += sum(1_500 for _ in s.rule_results)
        for t in s.extract_tables:
            total += min(t.row_count, request.max_rows_per_table) * max(t.column_count, 1) * _BYTES_PER_CELL
    return int(total)


def validate_request(request: ReviewExportRequest, *, require_confirmation: bool) -> None:
    """Structural request checks shared by preview (no confirmation needed) and export."""
    if require_confirmation and not request.user_confirmed_contents:
        raise ValidationFailed("Review the export contents (preview) and confirm them before exporting",
                               code="confirmation_required")
    mode = request.mode
    if request.anonymize_columns and mode != ExportMode.anonymized:
        raise ValidationFailed("anonymize_columns can only be used with the 'anonymized' mode",
                               code="anonymize_requires_anonymized_mode")
    if mode == ExportMode.selected_worksheets and not request.include_sheets:
        raise ValidationFailed("selected_worksheets mode requires include_sheets", code="selection_required")
    if mode == ExportMode.selected_tables and not request.include_tables:
        raise ValidationFailed("selected_tables mode requires include_tables", code="selection_required")
    if mode == ExportMode.anonymized and request.project_file_ids and not request.anonymize_columns:
        raise ValidationFailed("anonymized mode requires anonymize_columns", code="anonymize_columns_required")


# ---------------------------------------------------------------- service
class ReviewService:
    def __init__(self, layout: DataLayout, databases: ProjectDatabases, projects: ProjectService,
                 grants: GrantService, audit: AuditService, jobs: JobRunner, *, app_version: str,
                 cases: Any = None) -> None:
        self._layout = layout
        self._cases = cases  # CaseService; optional so older call sites keep working
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._app_version = app_version
        # Serialises round numbering, file writing and row insertion of exports.
        self._export_lock = threading.Lock()

    # ------------------------------------------------------------- catalogue
    @staticmethod
    def methods() -> list[MethodDescriptor]:
        return list(CATALOGUE)

    # ------------------------------------------------------------- planning
    def _snapshot(self, conn: sqlite3.Connection, file_id: str, request: ReviewExportRequest,
                  run: RuleRun | None, rules: dict[str, Rule]) -> SourceSnapshot:
        row = conn.execute("SELECT id, grant_id, name, extension FROM project_files WHERE id = ?",
                           (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found", details={"file_id": file_id})
        ins = conn.execute("SELECT record FROM file_inspections WHERE file_id = ? ORDER BY seq DESC LIMIT 1",
                           (file_id,)).fetchone()
        if ins is None:
            raise ValidationFailed(f"File '{row['name']}' has not been inspected yet; inspect it before exporting",
                                   code="not_inspected", details={"file_id": file_id})
        snap = SourceSnapshot(file_id=file_id, grant_id=str(row["grant_id"]), name=str(row["name"]),
                              extension=str(row["extension"]),
                              inspection=InspectionRecord.model_validate_json(ins["record"]))
        xr = conn.execute("SELECT record FROM workbook_xrays WHERE file_id = ? ORDER BY seq DESC LIMIT 1",
                          (file_id,)).fetchone()
        if xr is not None:
            snap.xray = XRayRecord.model_validate_json(xr["record"])
        snap.quality = [DataQualityRecord.model_validate_json(r["record"]) for r in conn.execute(
            "SELECT record FROM data_quality_records WHERE seq IN (SELECT MAX(seq) FROM data_quality_records"
            " WHERE file_id = ? GROUP BY table_id) ORDER BY table_id", (file_id,)).fetchall()]
        if run is not None:
            for result in run.results:
                rule = rules.get(result.rule_id)
                # The run does not snapshot bindings: a result is attributed to a file only while the
                # rule is still at the version that produced it (any later edit could have re-bound it).
                if rule is None or rule.version != result.rule_version or rule.binding.file_id != file_id:
                    continue
                snap.rule_results.append({**result.model_dump(mode="json"), "source_id": file_id,
                                          "table_id": rule.binding.table_id})
        if request.mode in DATA_MODES:
            tables = snap.inspection.inspection.tables
            if request.mode == ExportMode.selected_tables:
                wanted = set(request.include_tables)
                tables = [t for t in tables if t.table_id in wanted]
            elif request.mode == ExportMode.selected_worksheets:
                sheets = set(request.include_sheets)
                tables = [t for t in tables if t.sheet is not None and t.sheet in sheets]
            snap.extract_tables = list(tables)
        return snap

    @staticmethod
    def _schedule_evidence(conn: sqlite3.Connection, model_id: str) -> ScheduleEvidence:
        """The model's current version, its latest run solved from exactly that problem, and its latest impact
        analysis of that version (database state only)."""
        from app.models.schedule_impact import ScheduleImpactRecord
        from app.models.scheduling import ScheduleRun
        from app.storage.schedule_store import ScheduleModel, fingerprint
        row = conn.execute("SELECT record FROM schedule_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            raise NotFoundError("Schedule model not found", code="schedule_model_not_found",
                                details={"model_id": model_id})
        model = ScheduleModel.model_validate_json(row["record"])
        fp = fingerprint(model.problem)
        ev = ScheduleEvidence(model_id=model.id, model_name=model.name, fingerprint=fp, problem=model.problem,
                              source=model.source)
        run_row = conn.execute("SELECT record FROM schedule_runs WHERE problem_fingerprint = ? ORDER BY seq DESC"
                               " LIMIT 1", (fp,)).fetchone()
        if run_row is not None:
            run = ScheduleRun.model_validate_json(run_row["record"])
            ev.run_id, ev.run_created_at, ev.run = run.id, run.created_at, run.baseline
        ev.other_labels = _source_grid_labels(conn, model)
        for r in conn.execute("SELECT record FROM schedule_impacts WHERE model_id = ? ORDER BY seq DESC LIMIT 20",
                              (model_id,)).fetchall():
            rec = ScheduleImpactRecord.model_validate_json(r["record"])
            if rec.problem_fingerprint == fp:
                ev.impact = rec
                break
        return ev

    def _plan(self, project_id: str, request: ReviewExportRequest, *, require_confirmation: bool) -> ExportPlan:
        project = self._projects.get(project_id)
        validate_request(request, require_confirmation=require_confirmation)
        file_ids = list(dict.fromkeys(request.project_file_ids))
        for fid in file_ids:
            if not is_project_file_id(fid):
                raise NotFoundError("Project file not found", details={"file_id": fid})
        with self._dbs.connect(project_id) as conn:
            run_row = conn.execute("SELECT record FROM rule_runs ORDER BY seq DESC LIMIT 1").fetchone()
            run = RuleRun.model_validate_json(run_row["record"]) if run_row is not None else None
            rules = {}
            if run is not None and file_ids:
                rules = {r.id: r for r in (Rule.model_validate_json(x["record"])
                                           for x in conn.execute("SELECT record FROM rules").fetchall())}
            sources = [self._snapshot(conn, fid, request, run, rules) for fid in file_ids]
            schedules = [self._schedule_evidence(conn, mid) for mid in dict.fromkeys(request.schedule_model_ids)]
            case = self._case_section(project_id, request) if request.case_id else None
            result_ids = list(dict.fromkeys([*request.result_ids, *[r["ref"] for r in (case or {}).get("refs", [])
                                                                     if r["kind"] == "result"
                                                                     and r["status"] != "missing"]]))
            results = self._results(conn, result_ids)
            opt_models = self._optimization_models(conn, request)
            name_pairs = self._name_pairs(conn) if (results or case) else []
        if case is not None:
            self._check_case(case, file_ids, results, request, opt_models)
        if request.mode == ExportMode.anonymized and request.max_rows_per_table > 0:
            columns = {c.name for s in sources for t in s.extract_tables if t.row_count > 0 for c in t.columns}
            if columns and not columns & set(request.anonymize_columns):
                raise ValidationFailed("anonymized mode: none of anonymize_columns matches a column of the "
                                       "exported tables", code="anonymization_not_applied",
                                       details={"anonymize_columns": request.anonymize_columns,
                                                "available_columns": sorted(columns)[:200]})
        included, excluded, notice = describe_export(request, sources, schedules)
        included += _extra_contents(request, results, case, opt_models)
        return ExportPlan(project_id=project_id, project_name=project.name, request=request, sources=sources,
                          schedules=schedules, results=results, case=case, optimization_models=opt_models,
                          name_pairs=name_pairs,
                          rule_run_id=run.run_id if run is not None and any(s.rule_results for s in sources)
                          else None,
                          included=included, excluded=excluded, privacy_notice=notice,
                          estimated_size_bytes=_estimate_size(request, sources))

    # ------------------------------------------------------------- results, case, optimization models
    @staticmethod
    def _results(conn: sqlite3.Connection, result_ids: list[str]) -> list[ResultEvidence]:
        hashes = current_file_hashes(conn)
        out = []
        for rid in result_ids:
            row = (conn.execute("SELECT envelope FROM analysis_results WHERE id = ?", (rid,)).fetchone()
                   if re.fullmatch(RESULT_ID_PATTERN, rid) else None)
            if row is None:
                raise NotFoundError("Result not found", code="result_not_found", details={"result_id": rid})
            r = AnalysisResult.model_validate_json(row["envelope"])
            status = {}
            for i in r.provenance.inputs:
                if i.kind == "file" and i.fingerprint:
                    now = hashes.get(i.ref, "__missing__")
                    status[i.ref] = ("missing" if now == "__missing__" else
                                     "changed" if now is not None and now != i.fingerprint else "present")
            out.append(ResultEvidence(result=r, input_status=status))
        return out

    def _case_section(self, project_id: str, request: ReviewExportRequest) -> dict[str, Any]:
        if self._cases is None:  # pragma: no cover - wired in services
            raise ValidationFailed("Cases are not available here", code="cases_unavailable")
        d = self._cases.get(project_id, request.case_id, request.case_version)
        return {"case_id": d.case.id, "name": d.case.name[:200], "version": d.version.version,
                "case_version_id": d.version.id, "content_hash": d.version.content_hash,
                "refs": [{"kind": x.ref.kind, "ref": x.ref.ref, "table_id": x.ref.table_id, "role": x.ref.role,
                          "label": x.ref.label[:300], "pinned_fingerprint": x.ref.fingerprint, "status": x.status,
                          "included": False} for x in d.resolved]}

    @staticmethod
    def _check_case(case: dict[str, Any], file_ids: list[str], results: list[ResultEvidence],
                    request: ReviewExportRequest, opt_models: list[dict[str, Any]]) -> None:
        """Mark which pinned items the package contains; refuse when an included file differs from its pin."""
        included = {("file", f) for f in file_ids} | {("table", f) for f in file_ids}
        included |= {("result", ev.result.id) for ev in results}
        included |= {("schedule_model", m) for m in request.schedule_model_ids}
        included |= {("optimization_model", m["model_id"]) for m in opt_models}
        bad = []
        for r in case["refs"]:
            r["included"] = (r["kind"], r["ref"]) in included
            if r["included"] and r["kind"] in ("file", "table") and r["status"] != "present":
                bad.append(f"{r['label']} ({r['status']})")
        if bad:
            raise ConflictError("Files pinned in the case have changed or are missing since they were pinned; pin a "
                                "new case version or leave them out of the package", code="case_reference_changed",
                                details={"references": bad[:50], "case_id": case["case_id"],
                                         "version": case["version"]})

    @staticmethod
    def _optimization_models(conn: sqlite3.Connection, request: ReviewExportRequest) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(request.optimization_model_ids))
        if ids and request.mode in NO_MODEL_MODES:
            raise ValidationFailed(f"Optimization models cannot be included in {request.mode.value} mode: their set "
                                   "members and labels can hold names and are not pseudonymised",
                                   code="optimization_models_not_allowed")
        out = []
        for mid in ids:
            row = conn.execute("SELECT record FROM optimization_models WHERE id = ?", (mid,)).fetchone()
            if row is None:
                raise NotFoundError("Optimization model not found", code="optimization_model_not_found",
                                    details={"model_id": mid})
            m = SavedOptimizationModel.model_validate_json(row["record"])
            out.append({"model_id": m.id, "name": m.name[:200], "version": m.version,
                        "model_fingerprint": fingerprint_model(m.model), "model": m.model.model_dump(mode="json"),
                        "latest_result_id": None})
        return out

    @staticmethod
    def _name_pairs(conn: sqlite3.Connection) -> list[tuple[str, str]]:
        """Employee name -> id for every scheduling model of the project (result text never carries names)."""
        from app.storage.schedule_store import ScheduleModel
        pairs = []
        for row in conn.execute("SELECT record FROM schedule_models ORDER BY id").fetchall():
            m = ScheduleModel.model_validate_json(row["record"])
            pairs += [(e.name.strip(), e.id) for e in m.problem.employees if e.name.strip()]
            pairs += [(lb, f"{m.id}-excluded-line-{k}") for k, lb in enumerate(_source_grid_labels(conn, m), 1)]
        return pairs

    def _anonymize_values(self, ctx: JobContext, plan: ExportPlan) -> tuple[dict[str, list[Any]], bool]:
        """Distinct values of the anonymised columns over the selected files' full tables, used to scrub result and
        case text (the data extracts cover only the first rows)."""
        request = plan.request
        cols = set(request.anonymize_columns)
        if request.mode not in DATA_MODES or not cols or not (plan.results or plan.case):
            return {}, False
        values: dict[str, set[Any]] = {}
        truncated = False
        for s in plan.sources:
            tables = [t for t in s.inspection.inspection.tables if cols & {c.name for c in t.columns}]
            if not tables:
                continue
            path = self._grants.resolve_grant(s.grant_id)
            for t in tables:
                ctx.check_cancelled()
                loaded = load_table(path, t.table_id, max_rows=100_000, cancel_check=ctx.check_cancelled)
                truncated |= loaded.truncated
                for c in cols & set(loaded.df.columns):
                    bucket = values.setdefault(c, set())
                    for v in loaded.df.get_column(c).unique().to_list():
                        if len(bucket) >= MAX_SCRUB_VALUES:
                            truncated = True
                            break
                        if v is not None:
                            bucket.add(to_json_safe(v))
        return {c: sorted(v, key=str) for c, v in values.items()}, truncated

    def preview(self, project_id: str, request: ReviewExportRequest) -> ReviewExportPreview:
        plan = self._plan(project_id, request, require_confirmation=False)
        return ReviewExportPreview(mode=request.mode, included=plan.included, excluded=plan.excluded,
                                   privacy_notice=plan.privacy_notice,
                                   estimated_size_bytes=plan.estimated_size_bytes)

    # ------------------------------------------------------------- export job
    def start_export(self, project_id: str, request: ReviewExportRequest) -> Job:
        plan = self._plan(project_id, request, require_confirmation=True)

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_export(ctx, plan)

        return self._jobs.submit(REVIEW_EXPORT_JOB_KIND, run, project_id=project_id)

    def _load_extracts(self, ctx: JobContext, plan: ExportPlan) -> list[dict[str, Any]]:
        request = plan.request
        out: list[dict[str, Any]] = []
        work = [s for s in plan.sources if s.extract_tables]
        for i, s in enumerate(work):
            ctx.check_cancelled()
            ctx.report(0.05 + 0.6 * i / max(len(work), 1), f"Loading data from {s.name}")
            path = self._grants.resolve_grant(s.grant_id)
            current = sha256_file(path, cancel_check=ctx.check_cancelled)
            if current != s.sha256:
                raise ConflictError(f"'{s.name}' has changed since its last inspection; inspect it again before "
                                    "exporting data", code="source_changed",
                                    details={"file_id": s.file_id, "inspected_sha256": s.sha256,
                                             "current_sha256": current})
            for t in s.extract_tables:
                loaded = load_table(path, t.table_id, max_rows=request.max_rows_per_table,
                                    cancel_check=ctx.check_cancelled)
                total = loaded.df.height
                for d in loaded.diagnostics:
                    if d.code == "rows_truncated" and d.location and isinstance(d.location.get("total"), int):
                        total = d.location["total"]
                out.append({"source_id": s.file_id, "table_id": t.table_id, "sheet": t.sheet,
                            "columns": [str(c) for c in loaded.df.columns],
                            "rows": [[to_json_safe(v) for v in row] for row in loaded.df.rows()],
                            "row_count_total": total, "truncated": loaded.truncated})
        return out

    @staticmethod
    def _source_entry(s: SourceSnapshot) -> dict[str, Any]:
        ins = s.inspection.inspection
        entry: dict[str, Any] = {"source_id": s.file_id, "file_name": s.name, "extension": s.extension,
                                 "size_bytes": ins.size_bytes, "sha256": s.sha256}
        if s.xray is None and ins.workbook is not None:
            wb = ins.workbook
            entry["sheets"] = [{"name": n, "state": "veryHidden" if n in wb.very_hidden_sheets
                                else "hidden" if n in wb.hidden_sheets else "visible"} for n in wb.sheet_names]
        return entry

    def _run_export(self, ctx: JobContext, plan: ExportPlan) -> dict[str, Any]:
        request = plan.request
        ctx.report(0.0, "Collecting sources")
        extracts = self._load_extracts(ctx, plan) if request.mode in DATA_MODES else []
        anon_values, anon_truncated = self._anonymize_values(ctx, plan)
        ctx.check_cancelled()
        ctx.report(0.7, "Building review package")
        exports_dir = self._layout.project_dir(plan.project_id) / EXPORTS_SUBDIR
        with self._export_lock:
            now = utcnow()
            review_id = new_review_id("REV", now)
            with self._dbs.connect(plan.project_id) as conn:
                prior = conn.execute("SELECT COUNT(*) FROM review_exports WHERE document_type = 'review_package'"
                                     ).fetchone()[0]
            round_ = int(prior) + 1
            pctx = PackageContext(
                review_id=review_id, project_id=plan.project_id, project_name=plan.project_name, round=round_,
                created_at=now, workforge_version=self._app_version, mode=request.mode,
                sources=[self._source_entry(s) for s in plan.sources],
                inspections={s.file_id: s.inspection.inspection for s in plan.sources},
                xrays={s.file_id: s.xray.xray for s in plan.sources if s.xray is not None},
                quality_reports=[(s.file_id, q.report) for s in plan.sources for q in s.quality],
                rule_results=[r for s in plan.sources for r in s.rule_results],
                data_extracts=extracts, questions=list(request.questions), methods=list(CATALOGUE),
                included=list(plan.included), excluded=list(plan.excluded),
                include_sheets=list(request.include_sheets), include_tables=list(request.include_tables),
                anonymize_columns=list(request.anonymize_columns), schedules=list(plan.schedules),
                results=list(plan.results), case=plan.case, optimization_models=list(plan.optimization_models),
                name_pairs=list(plan.name_pairs), anonymize_values=anon_values,
                anonymize_values_truncated=anon_truncated)
            package = build_review_package(pctx)
            ctx.check_cancelled()
            markdown = render_package_markdown(package)
            if request.format == ExportFormat.json:
                data = dump_json(package)
            elif request.format == ExportFormat.markdown:
                data = markdown.encode("utf-8")
            else:
                data = build_package_zip(package, markdown)
            ctx.report(0.9, "Writing package")
            file_name = review_id + FILE_EXTENSIONS[request.format]
            sha = hashlib.sha256(data).hexdigest()
            self._write_atomic(exports_dir, file_name, data)
            record = ReviewExportRecord(
                review_id=review_id, project_id=plan.project_id, round=round_, created_at=now, mode=request.mode,
                format=request.format, file_name=file_name, sha256=sha, size_bytes=len(data),
                document_type="review_package", related_import_id=None,
                source_file_ids=[s.file_id for s in plan.sources],
                source_hashes={s.file_id: s.sha256 for s in plan.sources},
                included=plan.included, excluded=plan.excluded)
            try:
                self._insert(record, reference_index(package, list(plan.schedules), plan))
            except BaseException:
                (exports_dir / file_name).unlink(missing_ok=True)
                raise
        self._audit.record_audit(
            plan.project_id, "user", "review.exported", target=review_id,
            details={"review_id": review_id, "mode": request.mode.value, "format": request.format.value,
                     "file_count": len(plan.sources), "sha256": sha, "size_bytes": len(data),
                     "round": round_, "file_name": file_name, "source_hashes": record.source_hashes,
                     "rule_run_id": plan.rule_run_id, "finding_count": len(package["findings"]),
                     "result_ids": [ev.result.id for ev in plan.results],
                     "case": ({"case_id": plan.case["case_id"], "version": plan.case["version"],
                               "case_version_id": plan.case["case_version_id"]} if plan.case else None),
                     "optimization_model_ids": [m["model_id"] for m in plan.optimization_models]})
        ctx.report(1.0, "Done")
        return record.model_dump(mode="json")

    @staticmethod
    def _write_atomic(directory: Path, file_name: str, data: bytes) -> None:
        if not EXPORT_FILE_RE.fullmatch(file_name):  # pragma: no cover - names are generated above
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

    def _insert(self, record: ReviewExportRecord, references: dict[str, Any] | None = None) -> None:
        with self._dbs.connect(record.project_id) as conn:
            with transaction(conn):
                conn.execute(
                    f"INSERT INTO review_exports ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (record.review_id, record.document_type, record.round, record.related_import_id,
                     to_db(record.created_at), record.mode.value, record.format.value, record.file_name,
                     record.sha256, record.size_bytes, json.dumps(record.source_file_ids),
                     json.dumps(record.source_hashes, sort_keys=True), json.dumps(record.included),
                     json.dumps(record.excluded)))
                if references is not None:
                    conn.execute("UPDATE review_exports SET reference_index = ? WHERE id = ?",
                                 (json.dumps(references, sort_keys=True), record.review_id))

    # ------------------------------------------------------------- queries
    @staticmethod
    def _to_record(project_id: str, row: sqlite3.Row) -> ReviewExportRecord:
        return ReviewExportRecord(
            review_id=row["id"], project_id=project_id, round=row["round"], created_at=from_db(row["created_at"]),
            mode=row["mode"], format=row["format"], file_name=row["file_name"], sha256=row["sha256"],
            size_bytes=row["size_bytes"], document_type=row["document_type"],
            related_import_id=row["related_import_id"], source_file_ids=json.loads(row["source_file_ids"]),
            source_hashes=json.loads(row["source_hashes"]), included=json.loads(row["included"]),
            excluded=json.loads(row["excluded"]))

    def list_exports(self, project_id: str) -> list[ReviewExportRecord]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(f"SELECT {_COLUMNS} FROM review_exports ORDER BY seq DESC").fetchall()
        return [self._to_record(project_id, r) for r in rows]

    def get_export(self, project_id: str, export_id: str) -> ReviewExportRecord:
        self._projects.get(project_id)
        if not REVIEW_ID_RE.fullmatch(export_id):
            raise _export_not_found()
        with self._dbs.connect(project_id) as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM review_exports WHERE id = ?", (export_id,)).fetchone()
        if row is None:
            raise _export_not_found()
        return self._to_record(project_id, row)

    def export_content(self, project_id: str, export_id: str) -> tuple[bytes, str, str]:
        """``(bytes, media_type, file_name)`` of a stored export. The path comes from the DB row only."""
        record = self.get_export(project_id, export_id)
        name = record.file_name
        if not EXPORT_FILE_RE.fullmatch(name):
            raise _export_not_found()
        exports_dir = (self._layout.project_dir(project_id) / EXPORTS_SUBDIR).resolve()
        path = (exports_dir / name).resolve()
        if path.parent != exports_dir or path.name != name:
            raise _export_not_found()
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise NotFoundError("The export file is no longer in the project's exports folder",
                                code="export_file_missing", details={"file_name": name}) from None
        if hashlib.sha256(data).hexdigest() != record.sha256:
            raise ConflictError("The export file was modified after it was written",
                                code="export_file_modified", details={"file_name": name})
        return data, MEDIA_TYPES[Path(name).suffix], name
