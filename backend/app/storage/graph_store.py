"""Graph Studio service: builds graphs from project sources and runs analyses on them, as jobs.

Built graphs and analyses are stored only in the shared results index (module ``graph_intelligence``):

* kind ``graph_build``: the whole graph (nodes, edges, evidence) is the payload;
* kinds ``graph_components``, ``graph_paths``, ``graph_centrality``, ``graph_cycles``, ``graph_communities``,
  ``graph_dependency``, ``graph_longest_chain``: one analysis of a stored build, referencing it in provenance.

Sources are read through other modules' public services: the latest stored Workbook X-Ray (and deep
structure analysis, when present) of a workbook, a table of an attached file (through its grant and
``app.engines.datasets``), or a scheduling model. Source files are never modified.

Results are immutable, so loaded graphs are cached in memory per (project, result id).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.datasets import list_tables, load_table
from app.engines.file_intelligence.hashing import sha256_file
from app.engines.graph_intelligence import (ENGINE, ENGINE_VERSION, LoadedGraph, build_schedule_graph, build_summary,
                                            build_table_graph, build_workbook_graph, load_graph, make_view, node_detail,
                                            run_analysis, search_nodes)
from app.engines.graph_intelligence.common import metric
from app.engines.graph_intelligence.process import build_entity_graph, build_event_log_graph
from app.jobs.context import JobContext
from app.jobs.manager import JobRunner
from app.models.common import Job
from app.models.graph import (GraphAnalysisRequest, GraphBuildInfo, GraphBuildRequest, GraphData, GraphView, GraphViewRequest,
                              EntityGraphSource, EventLogGraphSource, NodeDetail, NodeSearchHit,
                              ScheduleGraphSource, TableColumn, TableGraphSource,
                              WorkbookGraphSource)
from app.models.results import AnalysisResult, AnalysisResultCreate, Direction, InputRef, MetricBasis, Provenance, ResultStatus
from app.storage.audit import ProjectDatabases
from app.storage.fingerprints import current_file_hashes
from app.storage.grants import GrantService
from app.storage.project_files import is_project_file_id
from app.storage.projects import ProjectService
from app.storage.results_store import ResultsService, fingerprint_inputs
from app.storage.schedule_store import ScheduleService, fingerprint as problem_fingerprint
from app.storage.structure_store import StructureService
from app.storage.xray_store import XRayService

BUILD_JOB_KIND = "graph.build"
ANALYSIS_JOB_KIND = "graph.analysis"
BUILD_KIND = "graph_build"
CACHE_SIZE = 6
WORKBOOK_EXTENSIONS = {"xlsx", "xlsm"}


class GraphService:
    def __init__(self, databases: ProjectDatabases, projects: ProjectService, grants: GrantService, jobs: JobRunner,
                 xray: XRayService, structure: StructureService, scheduling: ScheduleService,
                 results: ResultsService) -> None:
        self._dbs = databases
        self._projects = projects
        self._grants = grants
        self._jobs = jobs
        self._xray = xray
        self._structure = structure
        self._scheduling = scheduling
        self._results = results
        self._cache: OrderedDict[tuple[str, str], tuple[LoadedGraph, AnalysisResult]] = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------- helpers
    def _file(self, project_id: str, file_id: str) -> dict[str, str]:
        self._projects.get(project_id)
        if not is_project_file_id(file_id):
            raise NotFoundError("Project file not found")
        with self._dbs.connect(project_id) as conn:
            row = conn.execute("SELECT id, grant_id, name, extension FROM project_files WHERE id = ?",
                               (file_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project file not found")
        return {"id": str(row["id"]), "grant_id": str(row["grant_id"]), "name": str(row["name"]),
                "extension": str(row["extension"]).lstrip(".").lower()}

    def _graph(self, project_id: str, result_id: str) -> tuple[LoadedGraph, AnalysisResult]:
        """The loaded graph and the build's result envelope (cached: results are immutable)."""
        self._projects.get(project_id)
        key = (project_id, result_id)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
        stored = self._results.get(project_id, result_id)
        if stored.result.module != ENGINE or stored.result.kind != BUILD_KIND:
            raise ValidationFailed("This result is not a Graph Studio graph build", code="not_a_graph",
                                   details={"module": stored.result.module, "kind": stored.result.kind})
        entry = (load_graph(GraphData.model_validate(stored.payload["graph"])), stored.result)
        with self._lock:
            self._cache[key] = entry
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return entry

    # ------------------------------------------------------------- queries
    def build_info(self, project_id: str, result_id: str) -> GraphBuildInfo:
        lg, result = self._graph(project_id, result_id)
        d = lg.data
        stale, reason = self._staleness(project_id, result)
        return GraphBuildInfo(result=result, source_kind=d.source_kind, directed=d.directed,
                              edge_semantics=d.edge_semantics, weight_meaning=d.weight_meaning, complete=d.complete,
                              limitations=d.limitations, stats=d.stats, node_count=len(d.nodes),
                              edge_count=len(d.edges), stale=stale, stale_reason=reason)

    def _staleness(self, project_id: str, result: AnalysisResult) -> tuple[bool | None, str | None]:
        """Compares the file fingerprints the graph was built from with each file's latest inspection."""
        files = [i for i in result.provenance.inputs if i.kind == "file"]
        if not files:
            return None, None
        with self._dbs.connect(project_id) as conn:
            now = current_file_hashes(conn)
        changed = []
        for i in files:
            if i.ref not in now:
                changed.append(f"'{i.label or i.ref}' was removed from the project")
            elif now[i.ref] is not None and now[i.ref] != i.fingerprint:
                changed.append(f"'{i.label or i.ref}' has changed since the graph was built (SHA-256 "
                               f"{(i.fingerprint or '')[:12]}… then, {str(now[i.ref])[:12]}… now)")
        if not changed:
            return False, None
        return True, "; ".join(changed) + ". Re-run X-Ray (for workbooks) and rebuild the graph."

    def columns(self, project_id: str, file_id: str, table_id: str) -> list[TableColumn]:
        f = self._file(project_id, file_id)
        table = load_table(self._grants.resolve_grant(f["grant_id"]), table_id, max_rows=0)
        return [TableColumn(name=c, inferred_type=str(table.column_types.get(c, "unknown"))) for c in table.df.columns]

    def tables(self, project_id: str, file_id: str) -> list[str]:
        f = self._file(project_id, file_id)
        return list_tables(self._grants.resolve_grant(f["grant_id"]))

    def view(self, project_id: str, result_id: str, req: GraphViewRequest) -> GraphView:
        lg, _ = self._graph(project_id, result_id)
        return make_view(lg, req)

    def node(self, project_id: str, result_id: str, node: str) -> NodeDetail:
        lg, _ = self._graph(project_id, result_id)
        return node_detail(lg, node)

    def search(self, project_id: str, result_id: str, q: str, limit: int) -> list[NodeSearchHit]:
        lg, _ = self._graph(project_id, result_id)
        return search_nodes(lg, q, limit)

    # ------------------------------------------------------------- builds
    def start_build(self, project_id: str, request: GraphBuildRequest) -> Job:
        self._projects.get(project_id)
        spec = request.spec
        if isinstance(spec, WorkbookGraphSource):
            f = self._file(project_id, spec.file_id)
            if f["extension"] not in WORKBOOK_EXTENSIONS:
                raise ValidationFailed(f"Workbook graphs need an .xlsx or .xlsm file, not '.{f['extension']}'",
                                       code="unsupported_format")
            self._xray.latest(project_id, spec.file_id)  # raises not_analyzed (404) before a job starts
        elif isinstance(spec, (TableGraphSource, EventLogGraphSource, EntityGraphSource)):
            self._file(project_id, spec.file_id)
        else:
            self._scheduling.get_model(project_id, spec.model_id)

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_build(ctx, project_id, request)

        return self._jobs.submit(BUILD_JOB_KIND, run, project_id=project_id)

    def _run_build(self, ctx: JobContext, project_id: str, request: GraphBuildRequest) -> dict[str, Any]:
        spec = request.spec
        ctx.report(0.0, "Reading the source")
        extra_metrics = []
        inputs: list[InputRef] = []
        if isinstance(spec, WorkbookGraphSource):
            f = self._file(project_id, spec.file_id)
            record = self._xray.latest(project_id, spec.file_id)
            structure = None
            try:
                st = self._structure.latest(project_id, spec.file_id)
                if st.sha256 == record.sha256:
                    structure = st
                    inputs.append(InputRef(kind="structure", ref=st.structure_id, fingerprint=st.sha256,
                                           label="Deep structure analysis"))
            except NotFoundError:
                pass
            inputs.insert(0, InputRef(kind="file", ref=f["id"], fingerprint=record.sha256, label=f["name"][:300]))
            inputs.insert(1, InputRef(kind="xray", ref=record.xray_id, fingerprint=record.sha256,
                                      label=f"Workbook X-Ray of {record.created_at:%Y-%m-%d %H:%M}"))
            ctx.report(0.2, "Building the dependency graph")
            graph, findings = build_workbook_graph(record.xray, spec, xray_id=record.xray_id, structure=structure,
                                                   cancel_check=ctx.check_cancelled)
            with self._dbs.connect(project_id) as conn:
                inspected = current_file_hashes(conn).get(f["id"])
            if inspected is not None and inspected != record.sha256:
                graph.limitations.append(
                    "The latest X-Ray is of an earlier version of this file (the file has been inspected since with "
                    "a different SHA-256); the graph shows that earlier version. Re-run X-Ray to refresh it.")
                graph.complete = False
            extra_metrics.append(metric("graph.workbook.formula_count", "Formulas in the workbook",
                                        record.xray.formula_count, MetricBasis.measured))
            title = request.title or f"{f['name']} — {spec.granularity} dependencies"
        elif isinstance(spec, TableGraphSource):
            f = self._file(project_id, spec.file_id)
            path = self._grants.resolve_grant(f["grant_id"])
            sha = sha256_file(path, cancel_check=ctx.check_cancelled)
            ctx.report(0.1, "Loading the table")
            table = load_table(path, spec.table_id, cancel_check=ctx.check_cancelled)
            inputs.append(InputRef(kind="file", ref=f["id"], fingerprint=sha, label=f["name"][:300]))
            inputs.append(InputRef(kind="table", ref=spec.table_id[:500], fingerprint=sha, label=spec.table_id[:300]))
            ctx.report(0.3, "Building the edge-list graph")
            graph, findings = build_table_graph(table, spec, file_label=f["name"], cancel_check=ctx.check_cancelled)
            extra_metrics.append(metric("graph.table.rows_skipped", "Rows skipped", graph.stats.get("rows_skipped"),
                                        MetricBasis.measured))
            title = request.title or f"{f['name']} — {spec.source_column} → {spec.target_column}"
        elif isinstance(spec, (EventLogGraphSource, EntityGraphSource)):
            f = self._file(project_id, spec.file_id)
            path = self._grants.resolve_grant(f["grant_id"])
            sha = sha256_file(path, cancel_check=ctx.check_cancelled)
            ctx.report(0.1, "Loading the table")
            table = load_table(path, spec.table_id, cancel_check=ctx.check_cancelled)
            inputs.append(InputRef(kind="file", ref=f["id"], fingerprint=sha, label=f["name"][:300]))
            inputs.append(InputRef(kind="table", ref=spec.table_id[:500], fingerprint=sha, label=spec.table_id[:300]))
            if isinstance(spec, EventLogGraphSource):
                ctx.report(0.3, "Building the process graph")
                graph, findings = build_event_log_graph(table, spec, file_label=f["name"],
                                                        cancel_check=ctx.check_cancelled)
                extra_metrics += [
                    metric("graph.process.case_count", "Cases", graph.stats.get("cases"), MetricBasis.measured),
                    metric("graph.process.variant_count", "Distinct activity sequences", graph.stats.get("variants"),
                           MetricBasis.measured)]
                title = request.title or f"{f['name']} — process ({spec.activity_column} by {spec.case_column})"
            else:
                ctx.report(0.3, "Building the entity graph")
                graph, findings = build_entity_graph(table, spec, file_label=f["name"],
                                                     cancel_check=ctx.check_cancelled)
                title = request.title or f"{f['name']} — entities ({', '.join(spec.columns)})"[:200]
            extra_metrics.append(metric("graph.table.rows_skipped", "Rows skipped",
                                        graph.stats.get("rows_skipped", graph.stats.get("rows_without_link")),
                                        MetricBasis.measured))
        else:
            assert isinstance(spec, ScheduleGraphSource)
            model = self._scheduling.get_model(project_id, spec.model_id)
            inputs.append(InputRef(kind="model", ref=model.id, fingerprint=problem_fingerprint(model.problem),
                                   label=f"{model.name} (version {model.version})"[:300]))
            ctx.report(0.3, "Building the relationship graph")
            graph, findings, counts = build_schedule_graph(model.problem, spec, model_id=model.id,
                                                           model_version=model.version)
            extra_metrics += [
                metric("graph.single_point_of_failure_count", "Qualifications held by one employee",
                       counts["single_holder_qualifications"], direction=Direction.lower_is_better),
                metric("graph.schedule.uncovered_qualification_count", "Required qualifications nobody holds",
                       counts["uncovered_qualifications"], direction=Direction.lower_is_better),
                metric("graph.schedule.single_eligible_shift_count", "Shifts with one eligible employee",
                       counts["single_eligible_shifts"], direction=Direction.lower_is_better),
                metric("graph.schedule.understaffable_shift_count", "Shifts with fewer eligible than demanded",
                       counts["understaffable_shifts"], direction=Direction.lower_is_better)]
            title = request.title or f"{model.name} — staffing relationships"
        ctx.check_cancelled()
        ctx.report(0.8, "Summarising")
        metrics, parts = build_summary(graph, findings)
        params = spec.model_dump(mode="json")
        status = ResultStatus.completed if graph.complete else ResultStatus.partial
        create = AnalysisResultCreate(
            module=ENGINE, kind=BUILD_KIND, title=title[:300], status=status,
            status_explanation=None if graph.complete else " ".join(graph.limitations)[:4000],
            summary=", ".join(parts)[:4000],
            provenance=Provenance(inputs=inputs, parameters=params, seed=None, engine=ENGINE,
                                  engine_version=ENGINE_VERSION, deterministic=True,
                                  input_fingerprint=fingerprint_inputs([i.model_dump() for i in inputs], params)),
            metrics=metrics + extra_metrics, findings=findings.done())
        result = self._results.record(project_id, create, {"graph": graph.model_dump(mode="json"), "spec": params})
        ctx.report(1.0, "Done")
        return {"result_id": result.id, "node_count": len(graph.nodes), "edge_count": len(graph.edges)}

    # ------------------------------------------------------------- analyses
    def start_analysis(self, project_id: str, request: GraphAnalysisRequest) -> Job:
        lg, _ = self._graph(project_id, request.graph_result_id)
        p = request.params
        for attr in ("source", "target", "node"):
            if hasattr(p, attr):
                lg.require(getattr(p, attr))

        def run(ctx: JobContext) -> dict[str, Any]:
            return self._run_analysis(ctx, project_id, request)

        return self._jobs.submit(ANALYSIS_JOB_KIND, run, project_id=project_id)

    def _run_analysis(self, ctx: JobContext, project_id: str, request: GraphAnalysisRequest) -> dict[str, Any]:
        ctx.report(0.0, "Loading the graph")
        lg, build = self._graph(project_id, request.graph_result_id)
        ctx.report(0.1, f"Running {request.params.analysis.replace('_', ' ')}")
        out = run_analysis(lg.data, request.params, cancel_check=ctx.check_cancelled)
        ctx.check_cancelled()
        inputs = [InputRef(kind="result", ref=build.id, fingerprint=build.provenance.input_fingerprint,
                           label=build.title[:300])]
        params = request.params.model_dump(mode="json")
        create = AnalysisResultCreate(
            module=ENGINE, kind=f"graph_{out.kind}", title=f"{out.title} — {build.title}"[:300],
            status=out.status, status_explanation=out.status_explanation, quality=out.quality,
            summary=out.summary[:4000],
            provenance=Provenance(inputs=inputs, parameters=params, seed=out.seed, engine=ENGINE,
                                  engine_version=ENGINE_VERSION, deterministic=True,
                                  input_fingerprint=fingerprint_inputs([i.model_dump() for i in inputs], params,
                                                                       out.seed)),
            metrics=out.metrics, findings=out.findings)
        result = self._results.record(project_id, create, {
            "analysis": out.kind, "graph_result_id": build.id, "graph_title": build.title,
            "result": out.result.model_dump(mode="json")})
        ctx.report(1.0, "Done")
        return {"result_id": result.id, "graph_result_id": build.id, "analysis": out.kind}
