"""Statistics Lab service: runs Engine 05 as jobs on tables of attached project files.

* The file is resolved through its grant (never a raw path from the client) and only read.
* The job hashes the file (SHA-256), loads the table, reads the table's latest Data Intelligence
  quality record (``QualityService.latest``) as context, runs the engine and stores the result in the
  shared results index (``ResultsService.record``) with full provenance. No module table is needed.
* A request that cannot be computed (for example a constant column) is still stored, with status
  ``not_computable`` and the reason, so the history shows every analysis that was asked for. Errors that
  stop the job before analysis (unreadable file, unknown table) fail the job instead.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.datasets import frame_column_type, load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.statistics import ENGINE_VERSION, analyze, quality_context, request_columns
from app.engines.statistics.common import float_series
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.results import (AnalysisResultCreate, EvidenceRef, Finding, InputRef, Metric, Provenance,
                                ResultStatus)
from app.models.statistics import StatColumn, StatisticsReport, StatisticsRequest, TableSchema
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.quality_store import QualityService
from app.storage.results_store import ResultsService, fingerprint_inputs

STATISTICS_JOB_KIND = "statistics.run"
MODULE = "statistics"


class StatisticsService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService,
                 audit: AuditService, jobs: JobRunner, quality: QualityService, results: ResultsService) -> None:
        self._dbs = databases
        self._projects = projects
        self._quality = quality
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._results = results

    def _file_row(self, project_id: str, file_id: str) -> sqlite3.Row:
        self._projects.get(project_id)
        if not is_project_file_id(file_id):
            raise NotFoundError("Project file not found")
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name FROM project_files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found")
        return row

    # ------------------------------------------------------------- queries
    def schema(self, project_id: str, file_id: str, table_id: str) -> TableSchema:
        """Columns of one table with types and usable-number counts. Loads the table in the request thread
        (like a preview); acceptable for the file sizes WorkForge targets."""
        row = self._file_row(project_id, file_id)
        table = load_table(self._grants.resolve_grant(str(row["grant_id"])), table_id)
        cols = []
        for name in table.df.columns:
            s = table.df.get_column(name)
            inferred = table.column_types.get(name) or frame_column_type(s)
            fs, _ = float_series(s, inferred)
            numeric_count = 0 if fs is None else int(fs.len() - fs.null_count() - fs.is_nan().sum())
            cols.append(StatColumn(name=name, inferred_type=inferred, null_count=s.null_count(),
                                   numeric_count=numeric_count, distinct_count=int(s.drop_nulls().n_unique())))
        return TableSchema(file_id=file_id, table_id=table.table_id, row_count=table.row_count, columns=cols,
                           diagnostics=table.diagnostics)

    # ------------------------------------------------------------- commands
    def start(self, project_id: str, request: StatisticsRequest) -> Job:
        row = self._file_row(project_id, request.file_id)
        grant_id, file_name = str(row["grant_id"]), str(row["name"])

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, grant_id, file_name, request)

        return self._jobs.submit(STATISTICS_JOB_KIND, run, project_id=project_id)

    # ------------------------------------------------------------- job body
    def _run(self, ctx: JobContext, project_id: str, grant_id: str, file_name: str,
             request: StatisticsRequest) -> dict[str, Any]:
        ctx.report(0.0, "Resolving file")
        path = self._grants.resolve_grant(grant_id)
        sha = sha256_file(path, cancel_check=ctx.check_cancelled)
        ctx.report(0.05, "Loading table")
        table = load_table(path, request.table_id, cancel_check=ctx.check_cancelled)
        missing = [c for c in request_columns(request) if c not in table.df.columns]
        if missing:
            raise ValidationFailed(f"Column(s) not in table '{request.table_id}': {', '.join(missing)}",
                                   code="column_not_found", details={"missing": missing, "available": table.df.columns[:200]})
        try:
            record = self._quality.latest(project_id, request.file_id, request.table_id)
        except NotFoundError as exc:
            if exc.code != "not_analyzed":
                raise
            record = None
        qc = quality_context(record, sha, request_columns(request))
        ctx.report(0.15, "Analysing")
        report = analyze(table, request, file_name=file_name, sha256=sha, quality=qc, cancel_check=ctx.check_cancelled,
                         progress=lambda p, m: ctx.report(0.15 + 0.8 * (p or 0.0), m))
        ctx.check_cancelled()
        result = self._results.record(project_id, self._envelope(request, report, file_name),
                                      report.model_dump(mode="json"))
        self._audit.record_audit(project_id, "user", STATISTICS_JOB_KIND, target=request.file_id,
                                 details={"result_id": result.id, "analysis": request.analysis.value,
                                          "table_id": request.table_id, "sha256": sha, "status": report.status})
        ctx.report(1.0, "Done")
        return {"result_id": result.id, "status": report.status}

    @staticmethod
    def _envelope(request: StatisticsRequest, report: StatisticsReport, file_name: str) -> AnalysisResultCreate:
        table_ref = f"{request.file_id}:{request.table_id}"
        inputs = [InputRef(kind="file", ref=request.file_id, fingerprint=report.sha256, label=file_name),
                  InputRef(kind="table", ref=table_ref[:500], fingerprint=report.sha256,
                           label=f"{request.table_id} ({report.row_count} rows)"[:300])]
        parameters = request.model_dump(mode="json")
        prov = Provenance(inputs=inputs, parameters=parameters, seed=None, engine=MODULE, engine_version=ENGINE_VERSION,
                          deterministic=True,
                          input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], parameters, None))
        evidence_base = [EvidenceRef(kind="file", ref=request.file_id, detail=file_name),
                         EvidenceRef(kind="table", ref=table_ref[:500])]
        findings = [Finding(id=f.id, finding_class=f.finding_class, severity=f.severity, statement=f.statement,
                            evidence=evidence_base + [EvidenceRef(kind="column", ref=c[:500]) for c in f.columns[:20]])
                    for f in report.findings]
        metrics = [Metric(key=m.key, label=m.label, value=m.value, unit=m.unit, basis=m.basis, group=m.group, note=m.note)
                   for m in report.metrics]
        return AnalysisResultCreate(module=MODULE, kind=request.analysis.value, title=report.title[:300],
                                    status=ResultStatus(report.status), status_explanation=report.status_explanation,
                                    quality="deterministic", summary=report.summary, provenance=prov, metrics=metrics,
                                    findings=findings)
