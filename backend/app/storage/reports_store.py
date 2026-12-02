"""Report Studio storage: editable report definitions (table ``reports``), preview and rendering.

- Definitions are stored whole as JSON (``ReportDefinition``) with a ``version`` that increases on every update.
  An update may carry ``expected_version``; a mismatch is 409 ``report_conflict`` (nothing is overwritten).
- Sections reference stored analysis results by id only. Results are read from the results index at preview or
  render time; a result that is not there is rendered as an explicit "missing result" block.
- Rendering a format records the rendered report in the results index (module ``report``, kind
  ``rendered_report``) with provenance listing every included result and its input fingerprint. The same
  definition version rendered from the same results in the same format is recorded once (deduplicated by the
  input fingerprint), so repeated downloads do not flood the index.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime

from app.core.errors import ConflictError, NotFoundError
from app.engines.reporting import ENGINE_VERSION, Rendered, render, resolve_report
from app.models.reports import (REPORT_ID_PATTERN, ReportDefinition, ReportDefinitionCreate, ReportDefinitionUpdate,
                                ReportFormat, ReportSummary, ResolvedReport)
from app.models.results import (AnalysisResult, AnalysisResultCreate, EvidenceRef, Finding, FindingClass, InputRef,
                                Metric, MetricBasis, Provenance, ResultStatus, Severity)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.db import transaction
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService, fingerprint_inputs
from app.storage.timeutil import to_db, utcnow

REPORT_ID_RE = re.compile(REPORT_ID_PATTERN)
REPORT_MODULE = "report"
REPORT_KIND = "rendered_report"


def new_report_id() -> str:
    return "rpt_" + secrets.token_hex(8)


def _not_found() -> NotFoundError:
    return NotFoundError("Report not found", code="report_not_found")


def _with_section_ids(data: ReportDefinitionCreate) -> dict:
    """Assign stable ids to sections that have none (unique within the report)."""
    dumped = data.model_dump(exclude={"expected_version"} if isinstance(data, ReportDefinitionUpdate) else None)
    used = {s["id"] for s in dumped["sections"] if s.get("id")}
    for s in dumped["sections"]:
        if not s.get("id"):
            sid = "sec_" + secrets.token_hex(4)
            while sid in used:
                sid = "sec_" + secrets.token_hex(4)
            s["id"] = sid
            used.add(sid)
    seen: set[str] = set()
    for s in dumped["sections"]:  # duplicated ids sent by a client are made unique
        if s["id"] in seen:
            s["id"] = "sec_" + secrets.token_hex(4)
        seen.add(s["id"])
    return dumped


class ReportService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, audit: AuditService,
                 results: ResultsService) -> None:
        self._dbs = databases
        self._projects = projects
        self._audit = audit
        self._results = results

    # ------------------------------------------------------------- helpers
    def _row(self, conn: sqlite3.Connection, report_id: str) -> sqlite3.Row | None:
        if not REPORT_ID_RE.fullmatch(report_id):
            return None
        return conn.execute("SELECT record, version FROM reports WHERE id = ?", (report_id,)).fetchone()

    def _fetch(self, project_id: str):
        def fetch(result_id: str) -> AnalysisResult | None:
            try:
                return self._results.get_result(project_id, result_id)
            except NotFoundError:
                return None
        return fetch

    # ------------------------------------------------------------- CRUD
    def list(self, project_id: str) -> list[ReportSummary]:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute("SELECT record FROM reports ORDER BY updated_at DESC, seq DESC").fetchall()
        out = []
        for r in rows:
            d = ReportDefinition.model_validate_json(r["record"])
            out.append(ReportSummary(id=d.id, title=d.title, audience=d.audience, section_count=len(d.sections),
                                     version=d.version, created_at=d.created_at, updated_at=d.updated_at))
        return out

    def get(self, project_id: str, report_id: str) -> ReportDefinition:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            row = self._row(conn, report_id)
        if row is None:
            raise _not_found()
        return ReportDefinition.model_validate_json(row["record"])

    def _insert(self, project_id: str, data: dict, action: str, details: dict) -> ReportDefinition:
        now = utcnow()
        report = ReportDefinition(**data, id=new_report_id(), project_id=project_id, version=1, created_at=now,
                                  updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                conn.execute("INSERT INTO reports (id, title, version, created_at, updated_at, record)"
                             " VALUES (?, ?, ?, ?, ?, ?)",
                             (report.id, report.title, 1, to_db(now), to_db(now), report.model_dump_json()))
        self._audit.record_audit(project_id, "user", action, target=report.id,
                                 details={"title": report.title, "sections": len(report.sections), **details})
        return report

    def create(self, project_id: str, data: ReportDefinitionCreate) -> ReportDefinition:
        self._projects.get(project_id)
        return self._insert(project_id, _with_section_ids(data), "report.created", {})

    def duplicate(self, project_id: str, report_id: str) -> ReportDefinition:
        source = self.get(project_id, report_id)
        data = source.model_dump(include=set(ReportDefinitionCreate.model_fields))
        data["title"] = (f"Copy of {source.title}")[:200]
        return self._insert(project_id, data, "report.duplicated", {"source": source.id,
                                                                     "source_version": source.version})

    def update(self, project_id: str, report_id: str, patch: ReportDefinitionUpdate) -> ReportDefinition:
        current = self.get(project_id, report_id)
        if patch.expected_version is not None and patch.expected_version != current.version:
            raise ConflictError("The report was changed elsewhere; reload it and apply your changes again",
                                code="report_conflict",
                                details={"expected_version": patch.expected_version, "version": current.version})
        now = utcnow()
        report = ReportDefinition(**_with_section_ids(patch), id=current.id, project_id=project_id,
                                  version=current.version + 1, created_at=current.created_at, updated_at=now)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                row = self._row(conn, report_id)
                if row is None:
                    raise _not_found()
                if int(row["version"]) != current.version:
                    raise ConflictError("The report was changed concurrently; reload and retry",
                                        code="report_conflict")
                conn.execute("UPDATE reports SET title = ?, version = ?, updated_at = ?, record = ? WHERE id = ?",
                             (report.title, report.version, to_db(now), report.model_dump_json(), report_id))
        self._audit.record_audit(project_id, "user", "report.updated", target=report_id,
                                 details={"version": report.version, "sections": len(report.sections)})
        return report

    def delete(self, project_id: str, report_id: str) -> None:
        self._projects.get(project_id)
        with self._dbs.connect(project_id) as conn:
            with transaction(conn):
                row = self._row(conn, report_id)
                if row is None:
                    raise _not_found()
                title = ReportDefinition.model_validate_json(row["record"]).title
                conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        self._audit.record_audit(project_id, "user", "report.deleted", target=report_id,
                                 details={"title": title, "version": int(row["version"])})

    # ------------------------------------------------------------- preview and rendering
    def resolve(self, project_id: str, report_id: str, generated_at: datetime | None = None) -> ResolvedReport:
        project = self._projects.get(project_id)
        definition = self.get(project_id, report_id)
        return resolve_report(definition, project.name, self._fetch(project_id), generated_at or utcnow())

    def render(self, project_id: str, report_id: str, fmt: ReportFormat) -> Rendered:
        resolved = self.resolve(project_id, report_id)
        rendered = render(resolved, fmt)
        result_id = self._record(project_id, resolved, fmt, rendered)
        self._audit.record_audit(project_id, "user", "report.rendered", target=report_id,
                                 details={"format": fmt.value, "version": resolved.report.version,
                                          "bytes": len(rendered.content), "results": resolved.included_result_ids,
                                          "missing": resolved.missing_result_ids, "result_id": result_id,
                                          "notes": rendered.notes})
        return rendered

    def _record(self, project_id: str, resolved: ResolvedReport, fmt: ReportFormat, rendered: Rendered) -> str:
        fetch = self._fetch(project_id)
        inputs = []
        for rid in resolved.included_result_ids:
            r = fetch(rid)
            inputs.append({"kind": "result", "ref": rid,
                           "fingerprint": r.provenance.input_fingerprint if r else None})
        parameters = {"report_id": resolved.report.id, "report_version": resolved.report.version,
                      "format": fmt.value, "engine_version": ENGINE_VERSION}
        fp = fingerprint_inputs(inputs, parameters)
        for existing in self._results.list(project_id, module=REPORT_MODULE, kind=REPORT_KIND):
            if existing.input_fingerprint == fp:
                return existing.id
        missing = resolved.missing_result_ids
        findings = [Finding(id=f"missing-{i + 1}", finding_class=FindingClass.limitation, severity=Severity.medium,
                            statement=f"Result {rid} is not in the results index; the report shows it as missing.",
                            evidence=[EvidenceRef(kind="result", ref=rid)])
                    for i, rid in enumerate(missing)]
        findings.append(Finding(
            id="generated-at", finding_class=FindingClass.limitation,
            statement="Each rendering embeds the time it was generated, so two renderings of the same report version "
                      "and results have the same content but different bytes."))
        findings += [Finding(id=f"note-{i + 1}", finding_class=FindingClass.limitation, statement=n)
                     for i, n in enumerate(rendered.notes)]
        create = AnalysisResultCreate(
            module=REPORT_MODULE, kind=REPORT_KIND, title=f"Report: {resolved.report.title}"[:300],
            status=ResultStatus.partial if missing else ResultStatus.completed,
            status_explanation=(f"{len(missing)} included result(s) are missing." if missing else None),
            quality=fmt.value,
            summary=(f"{resolved.report.title} (version {resolved.report.version}) rendered as {fmt.value.upper()} "
                     f"from {len(inputs)} result(s)."),
            provenance=Provenance(inputs=[InputRef(kind=i["kind"], ref=i["ref"], fingerprint=i["fingerprint"])
                                          for i in inputs],
                                  parameters=parameters, seed=None, engine="reporting", engine_version=ENGINE_VERSION,
                                  deterministic=False, input_fingerprint=fp),
            metrics=[Metric(key="report.sections", label="Sections", value=len(resolved.sections),
                            basis=MetricBasis.measured),
                     Metric(key="report.results_included", label="Results included", value=len(inputs),
                            basis=MetricBasis.measured),
                     Metric(key="report.results_missing", label="Results missing", value=len(missing),
                            basis=MetricBasis.measured, direction="lower_is_better"),
                     Metric(key="report.size_bytes", label="Rendered size", value=len(rendered.content), unit="B",
                            basis=MetricBasis.measured)],
            findings=findings)
        return self._results.record(project_id, create, {"report_id": resolved.report.id,
                                                         "report_version": resolved.report.version,
                                                         "format": fmt.value, "file_name": rendered.file_name}).id
