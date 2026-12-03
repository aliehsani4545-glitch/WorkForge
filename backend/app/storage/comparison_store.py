"""Comparison Studio service: runs every comparison kind as a job and stores it in the results index.

Inputs are validated before the job is submitted (unknown project, result, file, run, scenario or review give
404/422 from the POST). The job body then calls the existing engines in-process, the same functions the
other modules' own job bodies call, rather than submitting nested jobs:

* ``results``: ``ResultsService.get_result`` for each id, then :func:`compare_sides`;
* ``datasets``: grant resolution + ``app.engines.datasets.load_table`` + Data Intelligence ``compare_datasets``
  (as ``QualityService.start_compare`` does), whose output is stored here (that endpoint keeps it in the
  job only);
* ``workbooks``: Workbook X-Ray ``diff_workbook_formulas`` (formula text) plus the cell-level comparison
  of cached values and formulas from this engine;
* ``schedules``: ``ScheduleService.get_run`` (stored runs; nothing is re-solved);
* ``reviews``: ``ReviewLoopService.compare_imports``.

Every comparison is stored with module ``comparison`` and kind ``<kind>_comparison``; the history is the
results index filtered to that module. Source files are only read.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.comparison import (ENGINE_VERSION, Side, compare_sides, compare_workbook_cells, dataset_sides,
                                    result_side, schedule_side, workbook_sides)
from app.engines.comparison.structure import date_metrics, findings_diff, graph_diff, model_diff
from app.engines.data_intelligence import compare_datasets
from app.engines.data_intelligence.drift import TEMPORAL
from app.engines.data_intelligence.quality import ENGINE_VERSION as DI_ENGINE_VERSION
from app.engines.datasets import load_table
from app.engines.statistics.common import col_key
from app.models.files import InferredType
from app.models.graph import GraphData
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.workbook_xray.diff import diff_workbook_formulas
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.comparison import (ComparisonReport, DatasetsComparisonRequest, GraphsComparisonRequest,
                                   MetricComparison, ModelRef, ModelsComparisonRequest,
                                   ResultsComparisonRequest, ReviewsComparisonRequest, ScheduleSideInfo,
                                   SchedulesComparisonRequest, WorkbookComparisonDetail, WorkbooksComparisonRequest)
from app.models.results import (AnalysisResultCreate, AnalysisResultSummary, AnalysisResultWithPayload, EvidenceRef,
                                Finding, FindingClass, InputRef, Metric, MetricBasis, Provenance, ResultStatus, Severity)
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService, fingerprint_inputs
from app.storage.review_loop import ReviewLoopService
from app.storage.schedule_store import ScheduleService

MODULE = "comparison"
JOB_KIND = "comparison.run"
WORKBOOK_SUFFIXES = {".xlsx", ".xlsm"}
_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_.:\-]")
_SEVERITY = {"critical": Severity.critical, "high": Severity.high, "medium": Severity.medium, "low": Severity.low,
             "info": Severity.info}

AnyRequest = (ResultsComparisonRequest | DatasetsComparisonRequest | WorkbooksComparisonRequest
              | SchedulesComparisonRequest | ReviewsComparisonRequest | GraphsComparisonRequest
              | ModelsComparisonRequest)
DATED = {InferredType.date, InferredType.datetime}


def _fid(prefix: str, raw: str) -> str:
    return f"{prefix}-{_ID_UNSAFE.sub('_', raw)}"[:120]


def _count(key: str, label: str, value: int | None, unit: str = "count") -> Metric:
    return Metric(key=key, label=label, value=value, unit=unit, basis=MetricBasis.calculated)


def _summary_metrics(c: MetricComparison) -> list[Metric]:
    k = c.counts
    return [_count("comparison.metrics", "Metrics compared", k["metrics"]),
            _count("comparison.better", "Deltas better than the baseline", k["better"]),
            _count("comparison.worse", "Deltas worse than the baseline", k["worse"]),
            _count("comparison.same", "Deltas equal to the baseline", k["same"]),
            _count("comparison.changed", "Deltas changed without a stated direction", k["changed"]),
            _count("comparison.not_comparable", "Deltas not comparable", k["not_comparable"]),
            _count("comparison.not_computable", "Deltas not computable", k["not_computable"])]


class ComparisonService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService, audit: AuditService,
                 jobs: JobRunner, results: ResultsService, scheduling: ScheduleService,
                 review_loop: ReviewLoopService, *, optimization: Any = None, simulation: Any = None) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._audit = audit
        self._jobs = jobs
        self._results = results
        self._scheduling = scheduling
        self._review_loop = review_loop
        self._optimization = optimization
        self._simulation = simulation

    def _model(self, project_id: str, ref: ModelRef) -> tuple[dict[str, Any], str, str]:
        """(model as JSON, label, fingerprint) of a saved model; raises NotFoundError."""
        if ref.family == "optimization":
            if self._optimization is None:
                raise NotFoundError("Optimization models are not available here")
            m = self._optimization.get_model(project_id, ref.model_id)
        elif ref.family == "simulation":
            if self._simulation is None:
                raise NotFoundError("Simulation models are not available here")
            m = self._simulation.get_model(project_id, ref.model_id)
        else:
            m = self._scheduling.get_model(project_id, ref.model_id)
        data = m.model_dump(mode="json")
        text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return data, f"{m.name} (version {m.version})"[:300], hashlib.sha256(text.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------- queries
    def history(self, project_id: str, limit: int = 200) -> list[AnalysisResultSummary]:
        self._projects.get(project_id)
        return self._results.list(project_id, module=MODULE, limit=limit)

    def get(self, project_id: str, result_id: str) -> AnalysisResultWithPayload:
        self._projects.get(project_id)
        r = self._results.get(project_id, result_id)
        if r.result.module != MODULE:
            raise NotFoundError("Comparison not found", code="comparison_not_found")
        return r

    def _file_row(self, project_id: str, file_id: str) -> sqlite3.Row:
        if not is_project_file_id(file_id):
            raise NotFoundError("Project file not found")
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name FROM project_files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found")
        return row

    # ------------------------------------------------------------- commands
    def start(self, project_id: str, request: AnyRequest) -> Job:
        self._projects.get(project_id)
        ctx_data: dict[str, Any] = {}
        if isinstance(request, ResultsComparisonRequest):
            if len(set(request.result_ids)) != len(request.result_ids):
                raise ValidationFailed("Each result can be compared only once", code="duplicate_input")
            for rid in request.result_ids:
                self._results.get_result(project_id, rid)
        elif isinstance(request, DatasetsComparisonRequest):
            for ref in (request.baseline, request.current):
                row = self._file_row(project_id, ref.file_id)
                ctx_data[ref.file_id] = (str(row["grant_id"]), str(row["name"]))
        elif isinstance(request, WorkbooksComparisonRequest):
            if request.left_file_id == request.right_file_id:
                raise ValidationFailed("Choose two different workbooks", code="duplicate_input")
            for fid in (request.left_file_id, request.right_file_id):
                row = self._file_row(project_id, fid)
                if Path(str(row["name"])).suffix.lower() not in WORKBOOK_SUFFIXES:
                    raise ValidationFailed(f"'{row['name']}' is not an .xlsx or .xlsm workbook",
                                           code="unsupported_format")
                ctx_data[fid] = (str(row["grant_id"]), str(row["name"]))
        elif isinstance(request, SchedulesComparisonRequest):
            keys = [(s.run_id, s.scenario_id) for s in request.sides]
            if len(set(keys)) != len(keys):
                raise ValidationFailed("Each run or scenario can be compared only once", code="duplicate_input")
            for s in request.sides:
                run = self._scheduling.get_run(project_id, s.run_id)
                if s.scenario_id is not None and not any(sc.scenario_id == s.scenario_id for sc in run.scenarios):
                    raise NotFoundError(f"Scenario '{s.scenario_id}' is not in run {s.run_id}",
                                        code="scenario_not_found")
        elif isinstance(request, GraphsComparisonRequest):
            if request.baseline_result_id == request.current_result_id:
                raise ValidationFailed("Choose two different graphs", code="duplicate_input")
            for rid in (request.baseline_result_id, request.current_result_id):
                r = self._results.get_result(project_id, rid)
                if r.module != "graph_intelligence" or r.kind != "graph_build":
                    raise ValidationFailed(f"{rid} is not a Graph Studio graph build", code="not_a_graph",
                                           details={"module": r.module, "kind": r.kind})
        elif isinstance(request, ModelsComparisonRequest):
            if request.baseline == request.current:
                raise ValidationFailed("Choose two different models", code="duplicate_input")
            self._model(project_id, request.baseline)
            self._model(project_id, request.current)
        else:
            if request.import_a == request.import_b:
                raise ValidationFailed("Choose two different reviews to compare", code="same_import")
            self._review_loop.get_import(project_id, request.import_a)
            self._review_loop.get_import(project_id, request.import_b)

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run(ctx, project_id, request, ctx_data)

        return self._jobs.submit(JOB_KIND, run, project_id=project_id)

    # ------------------------------------------------------------- job body
    def _run(self, ctx: JobContext, project_id: str, request: AnyRequest, files: dict[str, Any]) -> dict[str, Any]:
        ctx.report(0.0, "Preparing comparison")
        if isinstance(request, ResultsComparisonRequest):
            kind, report, inputs, status = self._results_kind(project_id, request)
        elif isinstance(request, DatasetsComparisonRequest):
            kind, report, inputs, status = self._datasets_kind(ctx, request, files)
        elif isinstance(request, WorkbooksComparisonRequest):
            kind, report, inputs, status = self._workbooks_kind(ctx, request, files)
        elif isinstance(request, SchedulesComparisonRequest):
            kind, report, inputs, status = self._schedules_kind(project_id, request)
        elif isinstance(request, GraphsComparisonRequest):
            kind, report, inputs, status = self._graphs_kind(project_id, request)
        elif isinstance(request, ModelsComparisonRequest):
            kind, report, inputs, status = self._models_kind(project_id, request)
        else:
            kind, report, inputs, status = self._reviews_kind(project_id, request)
        ctx.check_cancelled()
        ctx.report(0.95, "Storing comparison")
        parameters = request.model_dump(mode="json")
        prov = Provenance(inputs=inputs, parameters=parameters, seed=None, engine=MODULE, engine_version=ENGINE_VERSION,
                          deterministic=True,
                          input_fingerprint=fingerprint_inputs([i.model_dump(mode="json") for i in inputs], parameters))
        metrics = _summary_metrics(report.metrics) if report.metrics else []
        metrics += self._kind_metrics(report)
        findings = _unique(report.findings)
        create = AnalysisResultCreate(module=MODULE, kind=f"{kind}_comparison", title=report.title[:300], status=status,
                                      status_explanation=None if status == ResultStatus.completed else
                                      "Part of the input was not compared; see the limitations.",
                                      quality="deterministic", summary=report.summary[:4000], provenance=prov,
                                      metrics=metrics, findings=findings)
        result = self._results.record(project_id, create, report.model_dump(mode="json"))
        self._audit.record_audit(project_id, "user", JOB_KIND, target=result.id,
                                 details={"kind": kind, "inputs": [i.ref for i in inputs], "status": status.value})
        ctx.report(1.0, "Done")
        return {"result_id": result.id, "kind": kind, "status": status.value}

    # ------------------------------------------------------------- kinds
    def _results_kind(self, project_id: str, request: ResultsComparisonRequest):  # type: ignore[no-untyped-def]
        results = [self._results.get_result(project_id, rid) for rid in request.result_ids]
        sides = [result_side(r) for r in results]
        comparison, findings = compare_sides(sides)
        inputs = [InputRef(kind="result", ref=r.id, fingerprint=r.provenance.input_fingerprint, label=r.title[:300])
                  for r in results]
        title = f"Result comparison: {results[0].title} vs {len(results) - 1} other(s)"
        k = comparison.counts
        summary = (f"{len(results)} results compared with the baseline {results[0].id}: {k['metrics']} metric(s), "
                   f"{k['better']} better, {k['worse']} worse, {k['same']} the same, {k['changed']} changed, "
                   f"{k['not_comparable']} not comparable, {k['not_computable']} not computable.")
        fdiffs = [findings_diff(results[0].findings, r.findings, i) for i, r in enumerate(results) if i > 0]
        for d in fdiffs:
            k2 = d.counts
            side = results[d.side_index]
            ev = [EvidenceRef(kind="result", ref=side.id, detail=side.title[:2000])]
            if k2["new"] or k2["removed"] or k2["severity_changed"]:
                findings.append(Finding(
                    id=_fid("FD", side.id), finding_class=FindingClass.fact,
                    severity=Severity.medium if k2["new_high"] else Severity.info, evidence=ev,
                    statement=(f"Findings of {side.id} against the baseline: {k2['new']} new ({k2['new_high']} high or "
                               f"critical), {k2['removed']} no longer reported ({k2['removed_high']} high or critical), "
                               f"{k2['severity_changed']} with a changed severity, {k2['persisting']} unchanged. "
                               "Pairing by finding id, else by class and evidence; never by wording.")[:4000]))
        summary += (" Findings: " + "; ".join(f"side {d.side_index}: {d.counts['new']} new, {d.counts['removed']} "
                                               f"removed" for d in fdiffs) + ".") if fdiffs else ""
        status = ResultStatus.partial if comparison.rows_truncated else ResultStatus.completed
        report = ComparisonReport(kind="results", title=title, summary=summary, request=request.model_dump(mode="json"),
                                  metrics=comparison, findings=findings, notes=[], findings_diff=fdiffs)
        return "result", report, inputs, status

    def _graphs_kind(self, project_id: str, request: GraphsComparisonRequest):  # type: ignore[no-untyped-def]
        stored = [self._results.get(project_id, rid) for rid in (request.baseline_result_id, request.current_result_id)]
        results = [s.result for s in stored]
        graphs = [GraphData.model_validate(s.payload["graph"]) for s in stored]
        diff = graph_diff(graphs[0], graphs[1])
        comparison, findings = compare_sides([result_side(r) for r in results])
        fd = findings_diff(results[0].findings, results[1].findings, 1)
        ev = [EvidenceRef(kind="result", ref=r.id, detail=r.title[:2000]) for r in results]
        if not diff.comparable:
            findings.append(Finding(id="GR-not-comparable", finding_class=FindingClass.limitation,
                                    severity=Severity.medium, evidence=ev, statement=str(diff.reason)[:4000]))
            summary = f"The graphs are not comparable: {diff.reason}"
        else:
            k = diff.counts
            findings.append(Finding(id="GR-changes", finding_class=FindingClass.fact, evidence=ev, statement=(
                f"Relationship changes: {k['edges_added']} edge(s) added, {k['edges_removed']} removed, "
                f"{k['edges_changed']} changed (kind, weight or count); {k['nodes_added']} node(s) added, "
                f"{k['nodes_removed']} removed. Nodes are matched by id.")))
            if diff.reason:
                findings.append(Finding(id="GR-weights", finding_class=FindingClass.limitation, evidence=ev,
                                        statement=diff.reason[:4000]))
            if not diff.complete:
                findings.append(Finding(id="GR-incomplete", finding_class=FindingClass.limitation, evidence=ev,
                                        statement="At least one graph is an incomplete build (see its limitations); "
                                                  "changes in the left-out parts are not shown."))
            summary = (f"{k['edges_added']} edge(s) added, {k['edges_removed']} removed, {k['edges_changed']} changed; "
                       f"{k['nodes_added']} node(s) added, {k['nodes_removed']} removed.")
        inputs = [InputRef(kind="result", ref=r.id, fingerprint=r.provenance.input_fingerprint, label=r.title[:300])
                  for r in results]
        report = ComparisonReport(kind="graphs", title=f"Graph comparison: {results[0].title} vs {results[1].title}"[:300],
                                  summary=summary, request=request.model_dump(mode="json"), metrics=comparison,
                                  findings=findings, notes=[], findings_diff=[fd], graph=diff)
        status = ResultStatus.completed if diff.comparable and diff.complete else ResultStatus.partial
        return "graph", report, inputs, status

    def _models_kind(self, project_id: str, request: ModelsComparisonRequest):  # type: ignore[no-untyped-def]
        (a, la, fa), (b, lb, fb) = self._model(project_id, request.baseline), self._model(project_id, request.current)
        diff = model_diff(request.baseline.family, a, request.current.family, b)
        ev = [EvidenceRef(kind="model", ref=request.baseline.model_id, detail=la),
              EvidenceRef(kind="model", ref=request.current.model_id, detail=lb)]
        findings: list[Finding] = []
        if not diff.comparable:
            findings.append(Finding(id="MD-not-comparable", finding_class=FindingClass.limitation,
                                    severity=Severity.medium, evidence=ev, statement=str(diff.reason)[:4000]))
            summary = str(diff.reason)
        else:
            parts = ", ".join(f"{k}: {v}" for k, v in sorted(diff.sections.items())) or "none"
            findings.append(Finding(id="MD-changes", finding_class=FindingClass.fact, evidence=ev, statement=(
                f"{diff.change_count} difference(s) between the models ({parts}). Items in lists are matched by "
                "their id or name; the model names, descriptions and version numbers are not compared.")[:4000]))
            summary = f"{diff.change_count} difference(s): {parts}."
        inputs = [InputRef(kind="model", ref=request.baseline.model_id, fingerprint=fa, label=la),
                  InputRef(kind="model", ref=request.current.model_id, fingerprint=fb, label=lb)]
        report = ComparisonReport(kind="models", title=f"Model comparison: {la} vs {lb}"[:300], summary=summary,
                                  request=request.model_dump(mode="json"), metrics=None, findings=findings,
                                  notes=["Structural comparison of the saved models; nothing was solved or run."],
                                  model=diff)
        return "model", report, inputs, ResultStatus.completed if diff.comparable else ResultStatus.partial

    def _datasets_kind(self, ctx: JobContext, request: DatasetsComparisonRequest, files: dict[str, Any]):  # type: ignore[no-untyped-def]
        (bg, bname), (cg, cname) = files[request.baseline.file_id], files[request.current.file_id]
        bpath, cpath = self._grants.resolve_grant(bg), self._grants.resolve_grant(cg)
        bsha = sha256_file(bpath, cancel_check=ctx.check_cancelled)
        csha = sha256_file(cpath, cancel_check=ctx.check_cancelled)
        ctx.report(0.1, "Loading baseline table")
        baseline = load_table(bpath, request.baseline.table_id, cancel_check=ctx.check_cancelled)
        ctx.report(0.4, "Loading current table")
        current = load_table(cpath, request.current.table_id, cancel_check=ctx.check_cancelled)
        ctx.report(0.7, "Comparing schema and distributions")
        dc = compare_datasets(baseline, current, alpha=request.alpha)
        b = {"file_id": request.baseline.file_id, "table_id": request.baseline.table_id, "file_name": bname, "sha256": bsha}
        c = {"file_id": request.current.file_id, "table_id": request.current.table_id, "file_name": cname, "sha256": csha}
        temporal = {name for t in (baseline, current) for name, typ in t.column_types.items() if typ in TEMPORAL}
        sides = dataset_sides(dc, DI_ENGINE_VERSION, b, c, temporal)
        dated = sorted(n for n in set(baseline.df.columns) & set(current.df.columns)
                       if baseline.column_types.get(n) in DATED and current.column_types.get(n) in DATED)
        for side, table in zip(sides, (baseline, current)):
            for n in dated:
                side.metrics.extend(date_metrics(n, col_key(n), table.df.get_column(n).to_list()))
        comparison, findings = compare_sides(sides)
        ev = [EvidenceRef(kind="table", ref=f"{x['file_id']}:{x['table_id']}"[:500], detail=x["file_name"][:2000])
              for x in (b, c)]
        for qf in dc.findings:
            fclass = FindingClass.fact if qf.finding_class == "confirmed" else FindingClass.inference
            findings.append(Finding(id=_fid("DS", qf.finding_id), finding_class=fclass,
                                    severity=_SEVERITY.get(qf.severity, Severity.info),
                                    statement=f"{qf.claim} Method: {qf.method}"[:4000],
                                    evidence=ev + [EvidenceRef(kind="column", ref=col[:500]) for col in qf.columns[:20]]))
        untested = [d.column for d in dc.drift if d.test == "none"]
        if untested:
            findings.append(Finding(id="DS-untested-columns", finding_class=FindingClass.limitation, severity=Severity.low,
                                    evidence=ev, statement=f"No distribution test for {len(untested)} common column(s): "
                                                           f"{', '.join(untested[:10])} (see the notes per column)."[:4000]))
        findings.append(Finding(id="DS-not-causal", finding_class=FindingClass.limitation, evidence=ev,
                                statement="A statistically significant distribution difference shows that the tables "
                                          "differ, not why, and is not proof of a data error."))
        inputs = [InputRef(kind="file", ref=x["file_id"], fingerprint=x["sha256"], label=x["file_name"][:300]) for x in (b, c)]
        title = f"Dataset comparison: {bname} / {request.baseline.table_id} vs {cname} / {request.current.table_id}"
        drifted = sum(1 for d in dc.drift if d.p_value is not None and d.p_value < request.alpha)
        summary = (f"Baseline {dc.baseline_rows} rows, current {dc.current_rows} rows; {len(dc.columns_added)} column(s) "
                   f"added, {len(dc.columns_removed)} removed, {len(dc.type_changes)} type change(s); "
                   f"{drifted} of {len(dc.drift)} common column(s) differ in distribution at alpha={request.alpha}.")
        notes = ["Same Data Intelligence engine as Data Studio's dataset comparison (compare_datasets)."]
        report = ComparisonReport(kind="datasets", title=title, summary=summary, request=request.model_dump(mode="json"),
                                  metrics=comparison, dataset=dc, findings=findings, notes=notes)
        return "dataset", report, inputs, ResultStatus.completed

    def _workbooks_kind(self, ctx: JobContext, request: WorkbooksComparisonRequest, files: dict[str, Any]):  # type: ignore[no-untyped-def]
        (lg, lname), (rg, rname) = files[request.left_file_id], files[request.right_file_id]
        lpath, rpath = self._grants.resolve_grant(lg), self._grants.resolve_grant(rg)
        ctx.report(0.05, "Comparing formulas (Workbook X-Ray)")
        fdiff = diff_workbook_formulas(lpath, rpath, cancel_check=ctx.check_cancelled)
        ctx.report(0.4, "Comparing cached values and formulas per cell")
        cells = compare_workbook_cells(lpath, rpath, max_cells_per_sheet=request.max_cells_per_sheet,
                                       max_listed_changes=request.max_listed_changes, cancel_check=ctx.check_cancelled)
        sides = workbook_sides(cells, ENGINE_VERSION, request.left_file_id, request.right_file_id)
        comparison, findings = compare_sides(sides)
        ev = [EvidenceRef(kind="file", ref=request.left_file_id, detail=lname[:2000]),
              EvidenceRef(kind="file", ref=request.right_file_id, detail=rname[:2000])]
        values_changed = sum(s.values_changed for s in cells.sheets)
        unknown = sum(s.unknown for s in cells.sheets)
        findings.append(Finding(id="WB-cells", finding_class=FindingClass.fact, evidence=ev,
                                statement=f"{cells.changes_total} cell(s) differ: {values_changed} cached value change(s), "
                                          f"{sum(s.formulas_changed for s in cells.sheets)} formula change(s), "
                                          f"{sum(s.added for s in cells.sheets)} added, "
                                          f"{sum(s.removed for s in cells.sheets)} removed, "
                                          f"{sum(s.type_changed for s in cells.sheets)} type change(s)."))
        findings.append(Finding(id="WB-formulas", finding_class=FindingClass.fact, evidence=ev,
                                statement=f"Workbook X-Ray formula diff: {fdiff.formulas_added} formula(s) added, "
                                          f"{fdiff.formulas_removed} removed, {fdiff.formulas_changed} changed; sheets "
                                          f"added {fdiff.sheets_added or 'none'}, removed {fdiff.sheets_removed or 'none'}."))
        for s in cells.sheets:
            al = s.row_alignment
            if al is None or not al.computed or not (al.inserted_rows or al.deleted_rows or al.moved_rows):
                continue
            findings.append(Finding(
                id=_fid("WB-rows", s.sheet), finding_class=FindingClass.calculation, evidence=ev,
                statement=(f"Sheet '{s.sheet}': by row content, {len(al.inserted_rows)} row(s) were inserted "
                           f"({', '.join(map(str, al.inserted_rows[:20]))}), {len(al.deleted_rows)} deleted "
                           f"({', '.join(map(str, al.deleted_rows[:20]))}) and {len(al.moved_rows)} moved; "
                           f"{al.shifted_rows} row(s) only changed position, which explains {al.cells_explained_by_shift} "
                           f"of the cell changes listed by address. {al.ambiguous_rows} repeated row(s) could not be "
                           "placed and are not called moved.")[:4000]))
        if unknown:
            findings.append(Finding(id="WB-unknown-values", finding_class=FindingClass.limitation, severity=Severity.medium,
                                    evidence=ev,
                                    statement=f"{unknown} formula cell(s) have no cached value on at least one side, so "
                                              f"their values are unknown and were not compared. Open and save the "
                                              f"workbook in Excel to store calculated values."))
        for d in cells.diagnostics + fdiff.diagnostics:
            if d.level.value == "warning":
                findings.append(Finding(id=_fid("WB", d.code), finding_class=FindingClass.limitation,
                                        severity=Severity.low, statement=d.message[:4000], evidence=ev))
        findings.append(Finding(id="WB-static", finding_class=FindingClass.limitation, evidence=ev,
                                statement="Values are the cached results stored in the files; nothing was recalculated "
                                          "and no macro was executed, so a cached value can be stale."))
        truncated = any(s.left_truncated or s.right_truncated for s in cells.sheets)
        inputs = [InputRef(kind="file", ref=request.left_file_id, fingerprint=cells.left_sha256, label=lname[:300]),
                  InputRef(kind="file", ref=request.right_file_id, fingerprint=cells.right_sha256, label=rname[:300])]
        summary = (f"{cells.changes_total} changed cell(s) across {len(cells.sheets)} sheet(s); {fdiff.formulas_changed} "
                   f"formula(s) changed, {fdiff.formulas_added} added and {fdiff.formulas_removed} removed; {unknown} cell(s) "
                   f"with unknown cached values.")
        report = ComparisonReport(kind="workbooks", title=f"Workbook comparison: {lname} vs {rname}", summary=summary,
                                  request=request.model_dump(mode="json"), metrics=comparison,
                                  workbook=WorkbookComparisonDetail(formula_diff=fdiff, cells=cells), findings=findings,
                                  notes=["Formula diff from Workbook X-Ray (diff_workbook_formulas); cached values from the "
                                         "Comparison engine's cell comparison."])
        return "workbook", report, inputs, ResultStatus.partial if truncated else ResultStatus.completed

    def _schedules_kind(self, project_id: str, request: SchedulesComparisonRequest):  # type: ignore[no-untyped-def]
        sides: list[Side] = []
        infos: list[ScheduleSideInfo] = []
        inputs: list[InputRef] = []
        for ref in request.sides:
            run = self._scheduling.get_run(project_id, ref.run_id)
            try:
                side, res, changes, label = schedule_side(run, ref.scenario_id)
            except KeyError as exc:
                raise NotFoundError(f"Scenario '{ref.scenario_id}' is not in run {ref.run_id}",
                                    code="scenario_not_found") from exc
            sides.append(side)
            solver = run.request.solver
            infos.append(ScheduleSideInfo(run_id=run.id, scenario_id=ref.scenario_id, label=label,
                                          problem_name=run.problem_name, problem_fingerprint=run.problem_fingerprint,
                                          status=res.status.value,
                                          optimisation_quality=res.optimisation.quality.value if res.optimisation else None,
                                          seed=solver.random_seed, workers=solver.workers,
                                          time_limit_seconds=solver.time_limit_seconds, scenario_changes=changes))
            inputs.extend(i for i in side.provenance.inputs if i.ref not in {x.ref for x in inputs})
        comparison, findings = compare_sides(sides)
        ev = [EvidenceRef(kind="run", ref=s.ref[:500], detail=s.label[:2000]) for s in sides]
        if len({i.problem_fingerprint for i in infos}) > 1:
            findings.append(Finding(id="SC-different-problems", finding_class=FindingClass.fact, severity=Severity.medium,
                                    evidence=ev, statement="The runs were solved from different scheduling problems "
                                                           "(problem fingerprints differ): staff, demand or rules changed."))
        if len({i.optimisation_quality for i in infos}) > 1:
            q = "; ".join(f"{i.label}: {i.optimisation_quality or 'not stated'}" for i in infos)
            findings.append(Finding(id="SC-optimisation-quality", finding_class=FindingClass.limitation,
                                    severity=Severity.medium, evidence=ev,
                                    statement=f"The schedules were optimised to different degrees ({q}); their fairness "
                                              f"numbers are not like-for-like."[:4000]))
        if any(i.workers > 1 for i in infos):
            findings.append(Finding(id="SC-parallel", finding_class=FindingClass.limitation, severity=Severity.low,
                                    evidence=ev, statement="At least one run used several solver workers and is not "
                                                           "reproducible."))
        findings.append(Finding(id="SC-no-cost", finding_class=FindingClass.limitation, evidence=ev,
                                statement="Scheduling runs record no monetary cost. The objective is in solver penalty "
                                          "units and hours are working hours; neither is money."))
        findings.append(Finding(id="SC-engine-version", finding_class=FindingClass.limitation, evidence=ev,
                                statement="Scheduling runs do not record an engine version ('not_recorded'); a "
                                          "difference between old and new runs can also come from an engine change."))
        title = f"Schedule comparison: {infos[0].label} vs {len(infos) - 1} other(s)"
        k = comparison.counts
        summary = (f"{len(infos)} schedules compared with the baseline {infos[0].label}: {k['better']} better, "
                   f"{k['worse']} worse, {k['same']} the same, {k['not_computable']} not computable.")
        report = ComparisonReport(kind="schedules", title=title[:300], summary=summary, request=request.model_dump(mode="json"),
                                  metrics=comparison, schedules=infos, findings=findings,
                                  notes=["Read from stored scheduling runs; nothing was re-solved."])
        return "schedule", report, inputs, ResultStatus.completed

    def _reviews_kind(self, project_id: str, request: ReviewsComparisonRequest):  # type: ignore[no-untyped-def]
        rc = self._review_loop.compare_imports(project_id, request.import_a, request.import_b)
        a = self._review_loop.get_import(project_id, request.import_a)
        b = self._review_loop.get_import(project_id, request.import_b)
        ev = [EvidenceRef(kind="review", ref=request.import_a), EvidenceRef(kind="review", ref=request.import_b)]
        counts = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(rc.counts.items()))
        findings = [
            Finding(id="RV-counts", finding_class=FindingClass.calculation, evidence=ev,
                    statement=f"{len(rc.pairs)} finding pair(s), {len(rc.only_in_a)} only in review A, "
                              f"{len(rc.only_in_b)} only in review B ({counts or 'no counts'})."[:4000]),
            Finding(id="RV-unverified", finding_class=FindingClass.unverified, evidence=ev,
                    statement="Reviewer claims are unverified statements; agreement and conflict are decided only by "
                              "WorkForge's independent verification of each finding, never by the reviewers' wording."),
        ]
        for i, lim in enumerate(rc.limitations[:50]):
            findings.append(Finding(id=f"RV-limitation-{i + 1}", finding_class=FindingClass.limitation,
                                    statement=lim[:4000], evidence=ev))
        inputs = [InputRef(kind="review", ref=a.import_id, fingerprint=a.raw_sha256, label=a.reviewer_provider[:300]),
                  InputRef(kind="review", ref=b.import_id, fingerprint=b.raw_sha256, label=b.reviewer_provider[:300])]
        summary = (f"Review {request.import_a} vs {request.import_b}: {len(rc.pairs)} paired finding(s), "
                   f"{len(rc.only_in_a)} only in A, {len(rc.only_in_b)} only in B.")
        report = ComparisonReport(kind="reviews", title=f"Review comparison: {request.import_a} vs {request.import_b}",
                                  summary=summary, request=request.model_dump(mode="json"), metrics=None, reviews=rc,
                                  findings=findings, notes=["Same pairing as Review Center's compare tab."])
        return "review", report, inputs, ResultStatus.completed

    @staticmethod
    def _kind_metrics(report: ComparisonReport) -> list[Metric]:
        out: list[Metric] = []
        if report.dataset:
            d = report.dataset
            out += [_count("dataset_compare.columns_added", "Columns added", len(d.columns_added), "columns"),
                    _count("dataset_compare.columns_removed", "Columns removed", len(d.columns_removed), "columns"),
                    _count("dataset_compare.type_changes", "Type changes", len(d.type_changes), "columns"),
                    _count("dataset_compare.drift_flagged", "Columns with a significant distribution difference",
                           sum(1 for x in d.drift if x.p_value is not None and x.p_value < d.alpha), "columns")]
        if report.workbook:
            c, f = report.workbook.cells, report.workbook.formula_diff
            out += [_count("workbook_compare.cells_changed", "Changed cells", c.changes_total, "cells"),
                    _count("workbook_compare.values_changed", "Cached value changes", sum(s.values_changed for s in c.sheets), "cells"),
                    _count("workbook_compare.unknown_cells", "Cells with unknown cached values", sum(s.unknown for s in c.sheets), "cells"),
                    _count("workbook_compare.formulas_changed", "Formulas changed (X-Ray)", f.formulas_changed, "cells"),
                    _count("workbook_compare.formulas_added", "Formulas added (X-Ray)", f.formulas_added, "cells"),
                    _count("workbook_compare.formulas_removed", "Formulas removed (X-Ray)", f.formulas_removed, "cells")]
        if report.reviews:
            r = report.reviews
            out += [_count("review_compare.pairs", "Paired findings", len(r.pairs), "findings"),
                    _count("review_compare.only_in_a", "Findings only in review A", len(r.only_in_a), "findings"),
                    _count("review_compare.only_in_b", "Findings only in review B", len(r.only_in_b), "findings")]
            out += [_count(_fid("review_compare.status", k).replace("review_compare.status-", "review_compare.status."),
                           f"Pairs: {k.replace('_', ' ')}", v, "findings")
                    for k, v in sorted(r.counts.items()) if isinstance(v, int)]
        return out


def _unique(findings: list[Finding]) -> list[Finding]:
    seen: dict[str, int] = {}
    out = []
    for f in findings:
        n = seen.get(f.id, 0)
        seen[f.id] = n + 1
        out.append(f if n == 0 else f.model_copy(update={"id": f"{f.id[:110]}-{n + 1}"}))
    return out[:2000]
