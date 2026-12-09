"""Source adapters: stored analysis results -> :class:`ExportDocument` (pure functions of the stored records).

* :func:`xray_document` - Workbook X-Ray (curated: every section the X-Ray report must contain).
* :func:`result_document` - any result in the shared results index (Statistics, Simulation, Optimization, Graph,
  Comparison, Model Studio, Report renders): envelope (metrics, findings, provenance) plus the module payload.
* :func:`quality_document`, :func:`rule_run_document`, :func:`schedule_run_document`,
  :func:`review_findings_document`, :func:`report_document` - modules that store their results elsewhere.

Everything the engine produced is kept: curated tables first, then the remaining payload flattened generically
(lists of objects become tables, scalars become key/value rows, nested values become JSON text). Values are never
rounded, rewritten or defaulted; ``None`` stays ``None``.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from app.engines.export.document import (BulletBlock, ChartBlock, Column, ExportDocument, KeyValueBlock, Section,
                                         TableBlock, TextBlock, canonical_sha256)
from app.engines.file_intelligence.cached_values import MISSING_DEFINITION
from app.engines.workbook_xray.index import FLAG_DYNAMIC

MODULE_LABELS = {
    "workbook_xray": "Workbook X-Ray", "data_studio": "Data Studio", "rule_builder": "Rule Builder",
    "statistics_lab": "Statistics Lab", "simulation_lab": "Simulation Lab", "optimization_lab": "Optimization Lab",
    "graph_studio": "Graph Studio", "scheduling_lab": "Scheduling Lab", "comparison_studio": "Comparison Studio",
    "report_studio": "Report Studio", "model_studio": "Model Studio", "review_center": "Review Center",
}
RESULT_MODULES = {"statistics": "statistics_lab", "simulation": "simulation_lab", "optimization": "optimization_lab",
                  "graph": "graph_studio", "graph_intelligence": "graph_studio", "comparison": "comparison_studio",
                  "model_studio": "model_studio", "report": "report_studio", "report_studio": "report_studio",
                  "scheduling": "scheduling_lab", "data_intelligence": "data_studio", "workbook": "workbook_xray",
                  "workbook_xray": "workbook_xray"}
CLASS_ORDER = ["critical", "high", "medium", "low", "informational", "likely_intentional"]
MAX_FLAT_COLUMNS = 60


class Ctx:
    """What every adapter needs besides the record."""

    def __init__(self, project_name: str, workforge_version: str, now: datetime) -> None:
        self.project_name = project_name
        self.version = workforge_version
        self.now = now


def _t(id_: str, title: str, cols: list[tuple[str, str, str]], rows: list[list[Any]], note: str | None = None,
       key: str | None = None) -> TableBlock:
    return TableBlock(id=id_, title=title, columns=[Column(k, label, typ) for k, label, typ in cols],  # type: ignore[arg-type]
                      rows=rows, note=note, key_column=key)


# ---------------------------------------------------------------- generic flattening
def _ctype(values: list[Any]) -> str:
    seen = {type(v) for v in values if v is not None}
    if not seen:
        return "text"
    if seen <= {bool}:
        return "boolean"
    if seen <= {int}:
        return "integer"
    if seen <= {int, float}:
        return "number"
    if seen & {dict, list}:
        return "json"
    return "text"


def flatten(payload: Any, prefix: str, title_prefix: str, max_depth: int = 3) -> tuple[list[tuple[str, Any]],
                                                                                         list[TableBlock]]:
    """Scalars -> key/value rows; lists of objects -> tables; nested objects recurse (dotted names)."""
    kv: list[tuple[str, Any]] = []
    tables: list[TableBlock] = []

    def walk(obj: Any, path: str, depth: int) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{path}.{k}" if path else str(k), depth + 1)
            return
        if isinstance(obj, list):
            if obj and all(isinstance(x, dict) for x in obj):
                keys: list[str] = []
                for x in obj:
                    for k in x:
                        if k not in keys:
                            keys.append(k)
                keys = keys[:MAX_FLAT_COLUMNS]
                rows = [[x.get(k) for k in keys] for x in obj]
                cols = [Column(k, k, _ctype([r[i] for r in rows]))  # type: ignore[arg-type]
                        for i, k in enumerate(keys)]
                tables.append(TableBlock(id=f"{prefix}{path}"[:120], title=f"{title_prefix}{path}", columns=cols,
                                         rows=rows))
                return
            if obj and all(not isinstance(x, (dict, list)) for x in obj) and len(obj) > 20:
                tables.append(TableBlock(id=f"{prefix}{path}"[:120], title=f"{title_prefix}{path}",
                                         columns=[Column("index", "index", "integer"),
                                                  Column("value", "value", _ctype(obj))],  # type: ignore[arg-type]
                                         rows=[[i, v] for i, v in enumerate(obj)]))
                return
            kv.append((path, obj))
            return
        kv.append((path, obj))

    walk(payload, "", 0)
    return kv, tables


def _view_doc(doc: ExportDocument, view: Any) -> ExportDocument:
    """Reduce a full document to one filtered table (mode 'view')."""
    from app.engines.export.view import apply_view, describe
    tables = {t.id: t for t in doc.tables()}
    t = tables.get(view.table)
    if t is None:
        raise KeyError(f"table:{view.table}")
    cols = [c.key for c in t.columns]
    new_cols, rows = apply_view(cols, t.rows, view, view.key_column or t.key_column)
    by_key = {c.key: c for c in t.columns}
    vt = TableBlock(id=t.id, title=t.title, columns=[by_key[c] for c in new_cols], rows=rows, note=t.note,
                    key_column=t.key_column)
    doc.mode = "view"
    doc.view_description = describe(view, len(rows), len(t.rows), t.title)
    doc.sections = [Section("view", f"{t.title} (current view)", [TextBlock(doc.view_description, "warning"), vt])]
    doc.metadata = doc.metadata + [("Rows in this view", f"{len(rows):,} of {len(t.rows):,}")]
    return doc


def apply_mode(doc: ExportDocument, mode: str, view: Any) -> ExportDocument:
    return _view_doc(doc, view) if mode == "view" else doc


def _warnings_section(warnings: list[str], limitations: list[str]) -> Section:
    blocks: list[Any] = []
    if warnings:
        blocks.append(BulletBlock(warnings))
    if limitations:
        blocks.append(TextBlock("Limitations and uncertainty", "meta"))
        blocks.append(BulletBlock(limitations))
    if not blocks:
        blocks.append(TextBlock("No warnings were reported.", "note"))
    return Section("warnings", "Diagnostics, warnings and limitations", blocks)


# ---------------------------------------------------------------- Workbook X-Ray
def xray_document(record: Any, exceptions: list[Any], ctx: Ctx, file_name: str | None = None,
                  index: Any = None, focus: list[Any] | None = None) -> ExportDocument:
    """``index``: the record's stored dependency index (XRayIndex) or None. With it, the formula inventory and the
    list of formulas without a cached value hold every cell; without it they hold what the record lists.
    ``focus``: focused analyses (XRayFocusRecord) of this X-Ray. They get their own section with their own coverage;
    they never make the document complete, since they cover only the chosen targets."""
    x = record.xray
    a = x.analysis
    vs = x.value_states
    cov = x.graph_coverage
    arch = x.architecture
    exc_by_key = {e.finding_key: e for e in exceptions}
    findings = list(x.inconsistencies) + list(x.run_breaks)
    findings.sort(key=lambda f: (CLASS_ORDER.index(f.anomaly_class) if f.anomaly_class in CLASS_ORDER else 9,
                                 f.sheet, f.cell, f.direction))
    states = {s.name: s.state for s in x.sheets}
    hidden = [s for s in x.sheets if s.state != "visible"]
    if a is not None:
        complete, reasons = a.complete, list(a.incomplete_reasons)
    else:
        reasons = []
        if not x.dependency_graph.complete:
            reasons.append("Dependency graph incomplete: " + "; ".join(x.dependency_graph.incompleteness_reasons))
        if x.formulas_truncated:
            reasons.append("The formula list is truncated.")
        if x.cycles_truncated:
            reasons.append("The cycle list is truncated.")
        reasons.append("This X-Ray was made by an earlier engine version: anomaly classes, cached-value states and "
                       "the architecture view are not available. Re-analyse the workbook to get them.")
        complete = False
    full_inventory = index is not None and index.formula_count == x.formula_count
    if full_inventory and x.formulas_truncated:
        # the record caps its formula list; this export lists every formula from the index, so that reason does
        # not apply to the file (every other reason, e.g. an exhausted expansion budget, stays)
        reasons = [r for r in reasons if not (r.startswith("Only ") and "formulas are listed" in r)]
        complete = not reasons
    by_class = Counter(f.anomaly_class or "unclassified" for f in findings)
    meta: list[tuple[str, Any]] = [
        ("Analysis", "Workbook X-Ray (static formula analysis; nothing evaluated, no macros executed)"),
        ("Analysed at", record.created_at.isoformat(timespec="seconds")),
        ("Exported at", ctx.now.isoformat(timespec="seconds")),
        ("Project", ctx.project_name),
        ("Workbook file", file_name or x.file_name),
        ("Workbook SHA-256", x.sha256),
        ("X-Ray record", record.xray_id),
        ("WorkForge version", ctx.version),
        ("X-Ray engine version", x.engine_version),
        ("Analysis mode", a.mode if a else "not recorded (earlier engine)"),
        ("Settings", f"min_neighbors {record.parameters.min_neighbors}; max_formulas "
                     f"{record.parameters.max_formulas:,}; mode {record.parameters.mode}"),
    ]
    if a is not None:
        meta += [("Limits", f"range expansion {a.range_expansion_limit:,} cells per range; expansion budget "
                            f"{a.max_expanded_cells:,} cells ({a.expanded_cells_used:,} used"
                            f"{', exhausted' if a.budget_exhausted else ''}); at most {a.max_cycles} cycles listed"),
                 ("Priority ranges", ", ".join(a.priority_ranges) or "none"),
                 ("Cached values read", "yes" if a.cached_values_read else "no"),
                 ("Unknown-value propagation", a.unknown_propagation)]
    meta += [("Sheets", f"{len(x.sheets)} ({len(hidden)} hidden)"), ("Formula cells", x.formula_count),
             ("Dependency graph", f"{x.dependency_graph.node_count:,} nodes, {x.dependency_graph.edge_count:,} edges, "
                                  f"{x.dependency_graph.range_nodes:,} range nodes"),
             ("Sheet dependencies", f"{len(x.sheet_edges)} sheet-to-sheet edges"),
             ("Anomaly findings", f"{len(findings):,} (" + ", ".join(f"{k} {v}" for k, v in sorted(
                 by_class.items(), key=lambda kv: CLASS_ORDER.index(kv[0]) if kv[0] in CLASS_ORDER else 9)) + ")"),
             ("Circular reference groups", f"{len(x.cycles)}{'+' if x.cycles_truncated else ''}"),
             ("Broken references", len(x.broken_references)),
             ("Dynamic-reference cells", len(x.dynamic_reference_cells)), ("Volatile cells", x.volatile_cell_count),
             ("Approved exceptions", f"{sum(1 for e in exceptions if e.status == 'matched')} matched, "
                                     f"{sum(1 for e in exceptions if e.status == 'stale')} stale")]
    sections: list[Section] = []

    # 1 structure summary + charts
    order = [s.name for s in x.sheets]
    roles = {s.name: s for s in (arch.sheets if arch else [])}
    sheet_rows = [[s.name, s.state, s.dimensions, s.formula_count, s.constant_cell_count, s.outgoing_reference_count,
                   s.incoming_reference_count, roles[s.name].role if s.name in roles else None,
                   roles[s.name].layer if s.name in roles else None] for s in x.sheets]
    sections.append(Section("structure", "Structure summary", [
        TextBlock(f"{len(x.sheets)} sheets, {x.formula_count:,} formula cells, {len(x.sheet_edges)} sheet-to-sheet "
                  f"dependency edges, {len(x.groups):,} formula groups, {len(x.named_ranges)} defined names, "
                  f"{len(x.excel_tables or [])} Excel tables."),
        ChartBlock("formulas_per_sheet", "Formula cells per sheet", "hbar", categories=order,
                   series=[("Formula cells", [float(s.formula_count) for s in x.sheets])], value_label="formula cells"),
        _t("sheets", "Sheets", [("name", "Sheet", "text"), ("state", "State", "text"),
                                ("dimensions", "Used range", "text"), ("formulas", "Formula cells", "integer"),
                                ("constants", "Constant cells", "integer"),
                                ("outgoing", "References to other sheets", "integer"),
                                ("incoming", "References from other sheets", "integer"),
                                ("role", "Technical role", "text"), ("layer", "Flow layer", "integer")],
           sheet_rows, key="name")]))

    # 2 sheet dependencies
    internal = [e for e in x.sheet_edges if not e.external]
    idx = {n: i for i, n in enumerate(order)}
    matrix = [[None for _ in order] for _ in order]
    for e in internal:
        if e.source_sheet in idx and e.target_sheet in idx:
            matrix[idx[e.source_sheet]][idx[e.target_sheet]] = float(e.reference_count)
    top_edges = sorted(x.sheet_edges, key=lambda e: -e.reference_count)[:25]
    dep_blocks: list[Any] = [TextBlock("A reference from sheet A to sheet B means formulas on A read cells on B "
                                       "(values flow from B to A). Counts are references as written in formula text.",
                                       "meta")]
    if 0 < len(order) <= 40 and internal:
        dep_blocks.append(ChartBlock("sheet_matrix", "Sheet dependency matrix (references from row sheet to column "
                                                     "sheet)", "matrix", row_labels=order, col_labels=order,
                                     matrix=matrix, value_label="read sheet (column) - numbered, see key"))
    if top_edges:
        dep_blocks.append(ChartBlock("sheet_edges_top", "Largest sheet dependencies (references)", "hbar",
                                     categories=[f"{e.source_sheet} -> {e.target_sheet}" for e in top_edges],
                                     series=[("References", [float(e.reference_count) for e in top_edges])],
                                     value_label="references", note="Top 25 edges; every edge is in the table."))
    dep_blocks.append(_t("sheet_edges", "Sheet dependency list",
                         [("source", "Reading sheet", "text"), ("target", "Read sheet / external", "text"),
                          ("references", "References", "integer"), ("external", "External workbook", "boolean")],
                         [[e.source_sheet, e.target_sheet, e.reference_count, e.external] for e in x.sheet_edges]))
    sections.append(Section("sheet_dependencies", "Sheet dependencies", dep_blocks))

    # 3 architecture
    if arch is not None:
        sections.append(Section("architecture", "Workbook engine architecture (technical roles)", [
            TextBlock(arch.disclaimer, "meta"),
            *([TextBlock("How roles are derived: " + arch.method, "meta")] if arch.method else
              [TextBlock("This X-Ray was made before roles had a confidence and before visibility was kept apart "
                         "from the role ('hidden_support' is a visibility, not a role). Re-analyse the workbook for "
                         "the current classification.", "warning")]),
            BulletBlock([f"Layer {i}: " + ", ".join(names) for i, names in enumerate(arch.layers)]),
            _t("architecture_sheets", "Sheet roles and evidence",
               [("name", "Sheet", "text"), ("role", "Technical role", "text"),
                ("confidence", "Confidence", "text"), ("alternatives", "Also fits", "text"),
                ("name_hint", "Name suggests", "text"), ("state", "State", "text"),
                ("hidden_support", "Hidden support", "boolean"),
                ("layer", "Layer", "integer"), ("precedents", "Reads", "text"), ("dependents", "Read by", "text"),
                ("betweenness", "Betweenness", "number"), ("articulation", "Articulation point", "boolean"),
                ("evidence", "Evidence", "text")],
               [[s.name, s.role, s.confidence or "not recorded", ", ".join(s.alternatives), s.name_hint, s.state,
                 s.hidden_support or s.role == "hidden_support", s.layer, ", ".join(s.precedent_sheets),
                 ", ".join(s.dependent_sheets), s.betweenness, s.articulation_point, "; ".join(s.evidence)]
                for s in arch.sheets], key="name"),
            _t("bottlenecks", "Bottlenecks (where many dependencies meet)",
               [("kind", "Kind", "text"), ("ref", "Where", "text"), ("metric", "Metric", "text"),
                ("value", "Value", "number"), ("explanation", "Explanation", "text")],
               [[b.kind, b.ref, b.metric, b.value, b.explanation] for b in arch.bottlenecks]),
        ] + ([BulletBlock([" -> ".join(c) for c in arch.sheet_cycles])] if arch.sheet_cycles else [])))

    # 4 anomalies
    anomaly_rows = []
    for f in findings:
        e = exc_by_key.get(f.finding_key or "")
        anomaly_rows.append([f.finding_key, f.anomaly_class, f.sheet, f.cell, f.direction, f.kind, f.difference,
                             f.position, f.formula or None, f.value_text, f.expected_example_cell,
                             f.expected_example_formula, f.region, f.matching_neighbors, f.differing_neighbors,
                             f.orthogonal_run, f.explanation, f.class_reason, "; ".join(f.signals) or None,
                             (f"approved ({e.status})" if e else None), (e.note or None) if e else None])
    sections.append(Section("anomalies", "Formula anomalies (inconsistencies and run breaks)", [
        TextBlock("Every candidate is listed; none is hidden. The class is a heuristic about formula structure "
                  "(R1C1 relative form, reference offsets, the cell's own run in the other direction, run boundaries, "
                  "summary formulas, repeating patterns). 'Likely intentional' findings are kept so that they can be "
                  "reviewed; approved exceptions are marked, not removed. A finding is a potential problem, not proof "
                  "of an error.", "meta"),
        ChartBlock("anomaly_classes", "Findings per class", "hbar", categories=CLASS_ORDER,
                   series=[("Findings", [float(by_class.get(c, 0)) for c in CLASS_ORDER])], value_label="findings"),
        _t("anomalies", "All anomaly findings",
           [("key", "Finding key", "text"), ("class", "Class", "text"), ("sheet", "Sheet", "text"),
            ("cell", "Cell", "text"), ("direction", "Compared along", "text"), ("kind", "Kind", "text"),
            ("difference", "Difference", "text"), ("position", "Position in run", "text"),
            ("formula", "Formula", "formula_text"), ("value", "Constant value", "text"),
            ("expected_cell", "Example of expected pattern", "text"),
            ("expected_formula", "Expected formula (example)", "formula_text"), ("region", "Run", "text"),
            ("matching", "Matching neighbours", "integer"), ("differing", "Differing neighbours", "integer"),
            ("orthogonal_run", "Own run in other direction", "integer"), ("why_flagged", "Why flagged", "text"),
            ("why_class", "Why this class", "text"), ("signals", "Signals", "text"),
            ("exception", "Exception", "text"), ("exception_note", "Exception note", "text")],
           anomaly_rows, key="key")]))

    # 5 groups
    sections.append(Section("groups", "Formula groups and patterns", [
        TextBlock("A group is a run of adjacent cells (one row or column) sharing one relative (R1C1) formula form.",
                  "meta"),
        _t("groups", "Formula groups", [("group_id", "Group", "text"), ("sheet", "Sheet", "text"),
                                        ("orientation", "Orientation", "text"), ("range", "Range", "text"),
                                        ("cells", "Cells", "integer"), ("normalized", "Relative form", "formula_text"),
                                        ("example", "Example formula", "formula_text")],
           [[g.group_id, g.sheet, g.orientation, g.range, g.cell_count, g.normalized, g.example_formula]
            for g in x.groups], key="group_id"),
        _t("functions", "Function usage", [("function", "Function", "text"), ("cells", "Formula cells", "integer")],
           [[k, v] for k, v in sorted(x.function_usage.items(), key=lambda kv: (-kv[1], kv[0]))])]))

    # 6 cycles, broken, dynamic/volatile
    sections.append(Section("cycles", "Circular references", [
        TextBlock(f"{len(x.cycles)} circular reference group(s) in the static graph"
                  + (" (list truncated)." if x.cycles_truncated else "."), "warning" if x.cycles else "note"),
        _t("cycles", "Circular reference groups", [("n", "#", "integer"), ("length", "Cells", "integer"),
                                                    ("cells", "Cells in order", "text")],
           [[i + 1, len(c.cells), " -> ".join(c.cells)] for i, c in enumerate(x.cycles)])]))
    sections.append(Section("broken", "Broken references", [
        _t("broken_references", "Broken references", [("sheet", "Sheet", "text"), ("cell", "Cell", "text"),
                                                      ("formula", "Formula", "formula_text"),
                                                      ("reason", "Reason", "text"), ("detail", "Detail", "text")],
           [[b.sheet, b.cell, b.formula, b.reason, b.detail] for b in x.broken_references]),
        _t("named_ranges", "Defined names", [("name", "Name", "text"), ("value", "Refers to", "formula_text"),
                                             ("scope", "Scope", "text"), ("valid", "Valid", "boolean"),
                                             ("reason", "Reason", "text"), ("refs", "Referenced by", "integer")],
           [[n.name, n.value, n.scope, n.valid, n.reason, n.referenced_by_count] for n in x.named_ranges])]))
    formula_text = {f"{f.sheet}!{f.cell}": f.formula for f in x.formulas}
    sections.append(Section("dynamic", "Dynamic and volatile formulas", [
        TextBlock(f"{len(x.dynamic_reference_cells)} cell(s) use INDIRECT or OFFSET: their targets are decided at run "
                  f"time and cannot be resolved statically, so the dependency graph is incomplete for them. "
                  f"{x.volatile_cell_count} cell(s) use volatile functions (recalculated on every change).", "meta"),
        _t("dynamic_cells", "Dynamic-reference cells", [("cell", "Cell", "text"),
                                                        ("formula", "Formula (if listed)", "formula_text")],
           [[c, formula_text.get(c)] for c in x.dynamic_reference_cells])]))

    # 7 hidden sheets
    hidden_refs = {d.location.get("sheet"): d.location.get("cells", []) for d in x.diagnostics
                   if d.code == "hidden_sheet_referenced" and d.location}
    sections.append(Section("hidden", "Hidden sheets and their dependencies", [
        _t("hidden_sheets", "Hidden sheets", [("sheet", "Sheet", "text"), ("state", "State", "text"),
                                              ("formulas", "Formula cells", "integer"),
                                              ("read_by", "Read by sheets", "text"),
                                              ("reads", "Reads sheets", "text"),
                                              ("incoming", "References from other sheets", "integer"),
                                              ("example_cells", "Example referencing cells", "text")],
           [[s.name, s.state, s.formula_count, ", ".join(roles[s.name].dependent_sheets) if s.name in roles else None,
             ", ".join(roles[s.name].precedent_sheets) if s.name in roles else None, s.incoming_reference_count,
             ", ".join(hidden_refs.get(s.name, [])) or None] for s in hidden])]))

    # 8 graph coverage / large ranges
    cov_blocks: list[Any] = []
    if cov is not None:
        cov_blocks += [TextBlock(cov.explanation, "meta"),
                       KeyValueBlock([("Formula dependencies complete", cov.formula_dependencies_complete),
                                      ("Gaps", "; ".join(cov.formula_dependency_gaps) or "none"),
                                      ("Cell listing complete", cov.cell_listing_complete),
                                      ("Ranges kept as single nodes", cov.range_nodes_total),
                                      ("Range list truncated", cov.range_nodes_truncated)]),
                       _t("large_ranges", "Large range references kept as single nodes",
                          [("node", "Range", "text"), ("cells", "Cells", "integer"), ("reason", "Why not expanded", "text"),
                           ("refs", "Formulas referencing exactly this range", "integer"),
                           ("inside", "Formula cells inside", "integer")],
                          [[r.node, r.cell_count, r.reason, r.referencing_formulas, r.formula_cells_inside]
                           for r in cov.range_nodes], key="node")]
    else:
        cov_blocks.append(TextBlock("Graph coverage was not recorded by the engine version that made this X-Ray.",
                                    "warning"))
    cov_blocks.append(KeyValueBlock([("Nodes", x.dependency_graph.node_count), ("Edges", x.dependency_graph.edge_count),
                                     ("Formula nodes", x.dependency_graph.formula_nodes),
                                     ("Range nodes", x.dependency_graph.range_nodes),
                                     ("Graph complete (strict)", x.dependency_graph.complete),
                                     ("Reasons", "; ".join(x.dependency_graph.incompleteness_reasons) or "none")],
                                    title="Dependency graph"))
    sections.append(Section("graph", "Dependency graph coverage and large ranges", cov_blocks))

    # 9 values
    if vs is not None:
        fs = vs.formula_cells
        if index is not None:
            rows_m = [[sh, cell, text] for sh, cell, text, _st, _fl in index.formula_rows("missing_cache")]
            missing_table = _t("missing_cache", f"Formula cells without a cached value (all {len(rows_m):,})",
                               [("sheet", "Sheet", "text"), ("cell", "Cell", "text"),
                                ("formula", "Formula", "formula_text")], rows_m,
                               note="Every formula cell without a stored result, from the dependency index.")
        else:
            listed = len(vs.missing_cache_cells)
            missing_table = _t(
                "missing_cache", f"Formula cells without a cached value (first {listed:,} of {vs.missing_cache_total:,})",
                [("cell", "Cell", "text")], [[c] for c in vs.missing_cache_cells],
                note=None if listed >= vs.missing_cache_total else
                "Only the cells stored in the record are listed: this X-Ray has no dependency index (re-analyse the "
                "workbook to list them all).")
        n_dep, n_dep_listed = vs.depends_on_unknown, len(vs.depends_on_unknown_cells)
        if n_dep and not n_dep_listed:
            depends_title = "Possibly stale cached values (not recorded)"
            depends_note = "This X-Ray was made before the cells were stored; re-analyse the workbook to list them."
        elif n_dep_listed < n_dep:
            depends_title = f"Possibly stale cached values (first {n_dep_listed:,} of {n_dep:,})"
            depends_note = "The record lists at most 5,000 cells; the count above covers all of them."
        else:
            depends_title, depends_note = f"Possibly stale cached values (all {n_dep:,})", None
        sections.append(Section("values", "Cached values, unknown results and empty cells", [
            TextBlock(vs.explanation, "meta"),
            ChartBlock("value_states", "Formula cells by cached-value state", "hbar", categories=list(fs.keys()),
                       series=[("Formula cells", [float(v) for v in fs.values()])], value_label="formula cells"),
            KeyValueBlock([("Missing cached values (unknown results)", vs.missing_cache_total),
                           ("Formulas returning empty text (a known value, not missing)",
                            fs.get("cached_empty_text", 0)),
                           ("Definition", MISSING_DEFINITION),
                           ("Cached values that may be stale (the formula reads an unknown value)",
                            vs.depends_on_unknown),
                           ("Propagation complete", vs.propagation_complete),
                           ("Empty cells read by single-cell references", vs.referenced_empty_cells),
                           ("Constant cells by kind", ", ".join(f"{k} {v}" for k, v in vs.constant_cells.items()))]),
            missing_table,
            _t("depends_on_unknown", "Stale-risk cells by sheet",
               [("sheet", "Sheet", "text"), ("cells", "Formula cells", "integer")],
               [[k, v] for k, v in vs.depends_on_unknown_by_sheet.items()]),
            _t("depends_on_unknown_cells", depends_title, [("cell", "Cell", "text")],
               [[c] for c in vs.depends_on_unknown_cells], note=depends_note)]))

    # 10 formulas, tables, exceptions
    formula_cols = [("sheet", "Sheet", "text"), ("cell", "Cell", "text"), ("formula", "Formula", "formula_text"),
                    ("normalized", "Relative form", "formula_text"), ("functions", "Functions", "text"),
                    ("volatile", "Volatile", "boolean"), ("dynamic", "Dynamic reference", "boolean"),
                    ("error", "Error literal", "boolean")]
    if full_inventory:
        listed = {(f.sheet, f.cell): f for f in x.formulas}
        f_rows = []
        for sh, cell, text, state, flags in index.formula_rows():
            f = listed.get((sh, cell))
            f_rows.append([sh, cell, text, f.normalized if f else None, ", ".join(f.functions) if f else None,
                           f.is_volatile if f else None, bool(flags & FLAG_DYNAMIC),
                           f.has_error_literal if f else None, state])
        inventory_text = (f"All {x.formula_count:,} formula cells, read from the dependency index"
                          + (f". The record itself lists {len(x.formulas):,} (capped by max_formulas): relative form, "
                             "functions, volatile and error-literal are empty for the others, as only the record holds "
                             "them." if x.formulas_truncated else "."))
        sections.append(Section("formulas", "Formula inventory", [
            TextBlock(inventory_text, "meta"),
            _t("formulas", f"Formulas (all {x.formula_count:,})",
               formula_cols + [("cached_state", "Cached value", "text")], f_rows)]))
    else:
        sections.append(Section("formulas", "Formula inventory", [
            TextBlock(f"{len(x.formulas):,} of {x.formula_count:,} formula cells are stored in this record"
                      + (" (the list is capped by max_formulas and this X-Ray has no dependency index to list the rest; "
                         "every count and finding above covers all formulas)." if x.formulas_truncated else "."),
                      "warning" if x.formulas_truncated else "meta"),
            _t("formulas", "Formulas" + (f" (first {len(x.formulas):,} of {x.formula_count:,})"
                                         if x.formulas_truncated else ""), formula_cols,
               [[f.sheet, f.cell, f.formula, f.normalized, ", ".join(f.functions), f.is_volatile,
                 f.has_dynamic_reference, f.has_error_literal] for f in x.formulas])]))
    focus_here = [f for f in (focus or []) if f.xray_id == record.xray_id]
    if focus_here:
        sections.append(Section("focus", "Focused analysis", [
            TextBlock("Cell-level analysis of chosen sheets and ranges, answered from the dependency index stored with "
                      "this X-Ray. Each run covers only its targets: analysed, approximate (depends on a dynamic "
                      "reference that cannot be resolved statically) and not analysed (unit not run, e.g. cancelled) "
                      "cells are counted apart. These runs do not change the completeness of the X-Ray above.", "meta"),
            _t("focus_runs", "Focused analysis runs",
               [("focus_id", "Run", "text"), ("status", "Status", "text"), ("targets", "Targets", "text"),
                ("direction", "Direction", "text"), ("target_cells", "Formula cells in targets", "integer"),
                ("analysed", "Analysed", "integer"), ("approximate", "Approximate", "integer"),
                ("not_analysed", "Not analysed", "integer"), ("units", "Units done / total", "text"),
                ("updated_at", "Updated", "datetime"), ("explanation", "Coverage", "text")],
               [[f.focus_id, f.status, ", ".join(f.targets_resolved), f.request.direction,
                 f.coverage.target_formula_cells, f.coverage.analysed, f.coverage.approximate,
                 f.coverage.not_analysed, f"{f.coverage.units_done} / {f.coverage.units_total}",
                 f.updated_at.isoformat(timespec="seconds"), f.coverage.explanation] for f in focus_here]),
            _t("focus_units", "Focused analysis units",
               [("focus_id", "Run", "text"), ("area", "Area", "text"), ("cells", "Formula cells", "integer"),
                ("approximate", "Approximate", "integer"), ("missing", "No cached value", "integer"),
                ("depends", "Read an unknown value (all)", "integer"),
                ("depends_cached", "Of those with a cached value (may be stale)", "integer"),
                ("up", "Upstream formulas", "integer"),
                ("up_sheets", "Upstream by sheet", "text"), ("down", "Downstream formulas", "integer"),
                ("down_sheets", "Downstream by sheet", "text"), ("inputs_const", "Constant inputs", "integer"),
                ("inputs_empty", "Empty inputs", "integer"), ("inputs_formula", "Formula inputs", "integer")],
               [[f.focus_id, u.area, u.formula_cells, u.approximate_cells, u.missing_cache_cells,
                 u.depends_on_unknown_cells, u.depends_on_unknown_with_cache, u.upstream_formulas,
                 ", ".join(f"{k} {v}" for k, v in u.upstream_by_sheet.items()), u.downstream_formulas,
                 ", ".join(f"{k} {v}" for k, v in u.downstream_by_sheet.items()), u.inputs.constant_cells,
                 u.inputs.empty_cells, u.inputs.formula_cells] for f in focus_here for u in f.units],
               note="Pending units of a partial run are not listed; they are counted as not analysed above.")]))
    sections.append(Section("exceptions", "Approved exceptions", [
        TextBlock("Findings a reviewer approved as intentional. 'stale' means the formula changed or the finding is no "
                  "longer flagged, so the approval no longer applies.", "meta"),
        _t("exceptions", "Approved exceptions", [("key", "Finding key", "text"), ("status", "Status", "text"),
                                                 ("sheet", "Sheet", "text"), ("cell", "Cell", "text"),
                                                 ("class", "Class when approved", "text"), ("note", "Note", "text"),
                                                 ("approved_at", "Approved at", "datetime")],
           [[e.finding_key, e.status, e.sheet, e.cell, e.anomaly_class, e.note,
             e.created_at.isoformat(timespec="seconds")] for e in exceptions])]))
    warnings = [f"[{d.level}] {d.code}: {d.message}" for d in x.diagnostics]
    warnings += [f"[warning] focus_{f.status}: focused analysis {f.focus_id} is {f.status}: "
                 f"{f.coverage.not_analysed:,} of {f.coverage.target_formula_cells:,} target formula cells not analysed"
                 for f in focus_here if f.status != "complete"]
    limitations = ["Formulas are analysed as text; no formula is evaluated and no macro is executed.",
                   "Dynamic references (INDIRECT/OFFSET) and names that are formulas are not resolved statically.",
                   "Anomaly classes and sheet roles are structural heuristics, not statements about business meaning.",
                   "A missing cached value is reported as unknown; X-Ray never estimates a formula result."]
    sections.append(_warnings_section(warnings, limitations + reasons))
    payload = record.model_dump(mode="json")
    return ExportDocument(
        title=f"Workbook X-Ray: {file_name or x.file_name}", module="workbook_xray",
        module_label=MODULE_LABELS["workbook_xray"], source_label=f"X-Ray {record.xray_id} of {file_name or x.file_name}",
        project_name=ctx.project_name, generated_at=ctx.now, workforge_version=ctx.version, engine="workbook_xray",
        engine_version=x.engine_version, mode="full", complete=complete, status_reasons=reasons, metadata=meta,
        parameters=record.parameters.model_dump(mode="json"), warnings=warnings, sections=sections, payload=payload,
        source_sha256=canonical_sha256(payload), source_file_name=file_name or x.file_name, source_file_sha256=x.sha256)


# ---------------------------------------------------------------- results index
def result_document(item: Any, ctx: Ctx, module: str) -> ExportDocument:
    r, payload = item.result, item.payload
    p = r.provenance
    complete = r.status.value == "completed"
    reasons = [] if complete else [f"Result status '{r.status.value}'" + (f": {r.status_explanation}"
                                                                          if r.status_explanation else ".")]
    meta: list[tuple[str, Any]] = [("Result", r.id), ("Module / kind", f"{r.module} / {r.kind}"), ("Title", r.title),
                                   ("Status", r.status.value), ("Quality", r.quality), ("Created", r.created_at),
                                   ("Exported at", ctx.now.isoformat(timespec="seconds")), ("Project", ctx.project_name),
                                   ("WorkForge version", ctx.version), ("Engine", f"{p.engine} {p.engine_version}"),
                                   ("Deterministic", p.deterministic), ("Seed", p.seed),
                                   ("Input fingerprint (SHA-256)", p.input_fingerprint)]
    for i, inp in enumerate(p.inputs, start=1):
        meta.append((f"Input {i}", f"{inp.kind}: {inp.ref}" + (f" ({inp.label})" if inp.label else "")
                     + (f"; SHA-256 {inp.fingerprint}" if inp.fingerprint else "")))
    metric_rows = [[m.key, m.label, m.value, m.unit, m.basis.value, m.direction.value, m.group, m.note]
                   for m in r.metrics]
    blocks: list[Any] = []
    if r.summary:
        blocks.append(TextBlock(r.summary))
    numeric = [m for m in r.metrics if isinstance(m.value, (int, float)) and not isinstance(m.value, bool)]
    if len(numeric) >= 2:
        unit = Counter(m.unit for m in numeric).most_common(1)[0][0]
        same = [m for m in numeric if m.unit == unit][:30]
        if len(same) >= 2:
            blocks.append(ChartBlock("metrics_chart", "Metrics" + (f" ({unit})" if unit else ""), "hbar",
                                     categories=[m.label for m in same],
                                     series=[("Value", [float(m.value) for m in same])], value_label="value",  # type: ignore[arg-type]
                                     unit=unit, note="Metrics with the most common unit; all metrics are in the table."))
    blocks.append(_t("metrics", "Metrics", [("key", "Key", "text"), ("label", "Metric", "text"),
                                            ("value", "Value", "json"), ("unit", "Unit", "text"),
                                            ("basis", "Basis", "text"), ("direction", "Direction", "text"),
                                            ("group", "Group", "text"), ("note", "Note", "text")], metric_rows,
                     note="A metric without a value is not computable; it is never shown as 0.", key="key"))
    finding_rows = [[f.id, f.finding_class.value, f.severity.value, f.statement,
                     "; ".join(f"{e.kind}:{e.ref}" + (f" ({e.detail})" if e.detail else "") for e in f.evidence)]
                    for f in r.findings]
    sections = [Section("summary", "Summary and metrics", blocks),
                Section("findings", "Findings", [_t("findings", "Findings", [
                    ("id", "Finding", "text"), ("class", "Class", "text"), ("severity", "Severity", "text"),
                    ("statement", "Statement", "text"), ("evidence", "Evidence", "text")], finding_rows, key="id")])]
    kv, tables = flatten(payload, "payload.", "Result payload: ")
    payload_blocks: list[Any] = [TextBlock("The module's own full result, flattened: lists of objects are tables, "
                                           "single values are listed below, nested values are JSON text.", "meta")]
    if kv:
        payload_blocks.append(KeyValueBlock(kv, "Single values"))
    payload_blocks += tables
    sections.append(Section("payload", "Full result payload", payload_blocks))
    sections.append(Section("provenance", "Provenance and parameters", [
        _t("parameters", "Parameters", [("name", "Parameter", "text"), ("value", "Value", "json")],
           [[k, v] for k, v in p.parameters.items()])]))
    warnings = [f.statement for f in r.findings if f.finding_class.value == "limitation"]
    sections.append(_warnings_section(warnings, reasons))
    full = item.model_dump(mode="json")
    label = MODULE_LABELS.get(module, module)
    return ExportDocument(
        title=f"{label}: {r.title}", module=module, module_label=label, source_label=f"Result {r.id}",
        project_name=ctx.project_name, generated_at=ctx.now, workforge_version=ctx.version, engine=p.engine,
        engine_version=p.engine_version, mode="full", complete=complete, status_reasons=reasons, metadata=meta,
        parameters=p.parameters, warnings=warnings, sections=sections, payload=full, source_sha256=canonical_sha256(full))


# ---------------------------------------------------------------- other stores
def _generic(module: str, title: str, source_label: str, ctx: Ctx, record: Any, meta: list[tuple[str, Any]],
             lead: list[Section], warnings: list[str], complete: bool, reasons: list[str], engine: str,
             engine_version: str, parameters: dict[str, Any], file_name: str | None = None,
             file_sha: str | None = None) -> ExportDocument:
    payload = record.model_dump(mode="json") if hasattr(record, "model_dump") else record
    kv, tables = flatten(payload, "data.", "")
    blocks: list[Any] = [TextBlock("Everything the engine stored, flattened.", "meta")]
    if kv:
        blocks.append(KeyValueBlock(kv, "Single values"))
    blocks += tables
    label = MODULE_LABELS[module]
    meta = meta + [("Exported at", ctx.now.isoformat(timespec="seconds")), ("Project", ctx.project_name),
                   ("WorkForge version", ctx.version)]
    return ExportDocument(
        title=f"{label}: {title}", module=module, module_label=label, source_label=source_label,
        project_name=ctx.project_name, generated_at=ctx.now, workforge_version=ctx.version, engine=engine,
        engine_version=engine_version, mode="full", complete=complete, status_reasons=reasons, metadata=meta,
        parameters=parameters, warnings=warnings,
        sections=lead + [Section("data", "Full stored result", blocks), _warnings_section(warnings, reasons)],
        payload=payload, source_sha256=canonical_sha256(payload), source_file_name=file_name,
        source_file_sha256=file_sha)


def quality_document(rec: Any, ctx: Ctx, file_name: str | None, file_sha: str | None) -> ExportDocument:
    rep = rec.report
    cols = rep.columns
    lead = [Section("quality", "Data quality overview", [
        ChartBlock("missing_share", "Missing values per column (share of rows)", "hbar",
                   categories=[c.name for c in cols], series=[("Missing share", [c.null_fraction for c in cols])],
                   value_label="share of rows (0-1)"),
        _t("findings", "Findings", [("id", "Finding", "text"), ("category", "Category", "text"),
                                    ("severity", "Severity", "text"), ("class", "Class", "text"),
                                    ("columns", "Columns", "text"), ("claim", "Claim", "text"),
                                    ("method", "Method", "text")],
           [[f.finding_id, f.category, f.severity, f.finding_class, ", ".join(f.columns), f.claim, f.method]
            for f in rep.findings], key="id"),
        _t("columns", "Columns", [("name", "Column", "text"), ("type", "Inferred type", "text"),
                                  ("rows", "Rows", "integer"), ("nulls", "Missing", "integer"),
                                  ("null_fraction", "Missing share", "number"), ("distinct", "Distinct", "integer"),
                                  ("unique_fraction", "Unique share", "number")],
           [[c.name, str(c.inferred_type), c.row_count, c.null_count, c.null_fraction, c.distinct_count,
             c.unique_fraction] for c in cols], key="name")])]
    warnings = [f"[{d.level}] {d.code}: {d.message}" for d in rep.diagnostics]
    meta = [("Quality record", rec.quality_id), ("File", file_name or rec.file_id), ("File SHA-256", file_sha or rec.sha256),
            ("Table", rec.table_id), ("Rows / columns", f"{rep.row_count:,} / {rep.column_count}"),
            ("Created", rec.created_at)]
    return _generic("data_studio", f"{file_name or rec.file_id} / {rec.table_id}", f"Quality record {rec.quality_id}",
                    ctx, rec, meta, lead, warnings, True, [], "data_intelligence", rep.engine_version,
                    {"request": rec.request.model_dump(mode="json"), "thresholds": rep.thresholds},
                    file_name, file_sha or rec.sha256)


def rule_run_document(run: Any, ctx: Ctx) -> ExportDocument:
    rows = [[r.rule_id, r.rule_name, r.rule_version, r.constraint, r.severity, r.status, r.evaluated_count,
             r.violation_count, r.penalty, r.violations_truncated, r.explanation] for r in run.results]
    lead = [Section("rules", "Rule results", [
        KeyValueBlock([("Rules passed", run.rules_passed), ("Rules violated", run.rules_violated),
                       ("Rules with errors", run.rules_errored), ("Hard violations", run.hard_violations),
                       ("Soft penalty", run.soft_penalty)]),
        ChartBlock("violations", "Violations per rule", "hbar", categories=[r.rule_name for r in run.results],
                   series=[("Violations", [float(r.violation_count) for r in run.results])], value_label="violations"),
        _t("rule_results", "Rule results", [("rule_id", "Rule", "text"), ("name", "Name", "text"),
                                            ("version", "Version", "integer"), ("constraint", "Constraint", "text"),
                                            ("severity", "Severity", "text"), ("status", "Status", "text"),
                                            ("evaluated", "Evaluated", "integer"),
                                            ("violations", "Violations", "integer"), ("penalty", "Penalty", "number"),
                                            ("truncated", "Violation sample truncated", "boolean"),
                                            ("explanation", "Explanation", "text")], rows, key="rule_id")])]
    errored = [f"Rule {r.rule_name} failed: {r.error}" for r in run.results if r.status == "error"]
    reasons = errored[:]
    meta = [("Rule run", run.run_id), ("Created", run.created_at),
            ("Data fingerprints", "; ".join(f"{k}: {v}" for k, v in run.data_fingerprints.items()))]
    return _generic("rule_builder", run.run_id, f"Rule run {run.run_id}", ctx, run, meta, lead, errored,
                    not reasons, reasons, "rule_engine", "1", {"rule_ids": [r.rule_id for r in run.results]})


def schedule_run_document(run: Any, ctx: Ctx) -> ExportDocument:
    base = run.baseline
    status = str(getattr(base.status, "value", base.status))
    complete = status in ("optimal", "feasible")
    reasons = [] if complete else [f"Solver status '{status}': {base.status_explanation}"]
    lead_blocks: list[Any] = [KeyValueBlock([("Problem", run.problem_name),
                                             ("Problem fingerprint (SHA-256)", run.problem_fingerprint),
                                             ("Status", status), ("Status explanation", base.status_explanation),
                                             ("Objective", base.objective), ("Best bound", base.best_bound),
                                             ("Scenarios", len(run.scenarios))])]
    emps = base.employees or []
    if emps:
        lead_blocks.append(ChartBlock("hours", "Assigned hours per employee (baseline)", "hbar",
                                      categories=[f"{e.name} ({e.employee_id})" for e in emps],
                                      series=[("Hours", [float(e.hours) for e in emps])], value_label="hours"))
        lead_blocks.append(_t("employees", "Employee load (baseline)",
                              [("employee_id", "Employee", "text"), ("name", "Name", "text"),
                               ("team", "Team", "text"), ("fte", "FTE", "number"), ("shifts", "Shifts", "integer"),
                               ("hours", "Hours", "number"), ("weighted_load", "Weighted load", "number"),
                               ("target_load", "Target load", "number"), ("deviation", "Deviation", "number"),
                               ("weekend_shifts", "Weekend shifts", "integer")],
                              [[e.employee_id, e.name, e.team, e.fte, e.shifts, e.hours, e.weighted_load,
                                e.target_load, e.deviation, e.weekend_shifts] for e in emps], key="employee_id"))
    meta = [("Schedule run", run.id), ("Created", run.created_at), ("Problem", run.problem_name)]
    return _generic("scheduling_lab", run.problem_name, f"Schedule run {run.id}", ctx, run, meta,
                    [Section("schedule", "Schedule overview", lead_blocks)], list(base.notes), complete, reasons,
                    "scheduling", "1",
                    run.request.solver.model_dump(mode="json"))


def review_findings_document(findings: list[Any], internal: list[Any], ctx: Ctx) -> ExportDocument:
    sev = Counter((f.severity or "not stated") for f in findings)
    rows = [[f.id, f.import_id, f.finding_id, f.origin, f.reviewer_provider, f.round, f.category, f.severity,
             f.finding_type, f.confidence, str(getattr(f.current_status, "value", f.current_status)), f.claim]
            for f in findings]
    lead = [Section("review", "Review findings", [
        TextBlock("Claims are quoted verbatim from the reviewer and are unverified until a verification method "
                  "confirms them.", "meta"),
        ChartBlock("severity", "Findings per stated severity", "hbar", categories=list(sev.keys()),
                   series=[("Findings", [float(v) for v in sev.values()])], value_label="findings"),
        _t("review_findings", "Findings", [("id", "Key", "text"), ("import", "Import", "text"),
                                           ("finding", "Reviewer id", "text"), ("origin", "Origin", "text"),
                                           ("provider", "Reviewer", "text"), ("round", "Round", "integer"),
                                           ("category", "Category", "text"), ("severity", "Severity", "text"),
                                           ("type", "Type", "text"), ("confidence", "Confidence", "text"),
                                           ("status", "Verification status", "text"), ("claim", "Claim", "text")],
           rows, key="id")])]
    record = {"findings": [f.model_dump(mode="json") for f in findings],
              "internal_findings": [f.model_dump(mode="json") for f in internal]}
    return _generic("review_center", "findings", "Review findings", ctx, record, [("Findings", len(findings)),
                    ("Internal findings", len(internal))], lead, [], True, [], "review_protocol", "1", {})


def report_document(resolved: Any, ctx: Ctx) -> ExportDocument:
    from app.engines.reporting.blocks import BulletList, Heading, Paragraph, Table, report_blocks
    sections: list[Section] = []
    current = Section("intro", resolved.report.title, [])
    n = 0
    for b in report_blocks(resolved):
        if isinstance(b, Heading) and b.level <= 2:
            if current.blocks or n:
                sections.append(current)
            n += 1
            current = Section(f"s{n}", b.text, [])
        elif isinstance(b, Heading):
            current.blocks.append(TextBlock(b.text, "meta"))
        elif isinstance(b, Paragraph):
            current.blocks.append(TextBlock(b.text, b.tone))
        elif isinstance(b, BulletList):
            current.blocks.append(BulletBlock(b.items))
        elif isinstance(b, Table):
            header = b.header or ["Field", "Value"]
            n += 1
            current.blocks.append(TableBlock(id=f"t{n}", title=b.caption or current.title,
                                             columns=[Column(f"c{i}", h, "text") for i, h in enumerate(header)],
                                             rows=[list(r) for r in b.rows]))
    sections.append(current)
    complete = not resolved.missing_result_ids
    reasons = [] if complete else [f"{len(resolved.missing_result_ids)} referenced result(s) are missing: "
                                   + ", ".join(resolved.missing_result_ids)]
    payload = resolved.model_dump(mode="json")
    info = resolved.report
    meta = [("Report", f"{info.id}, version {info.version}"), ("Generated", ctx.now.isoformat(timespec="seconds")),
            ("Project", ctx.project_name), ("WorkForge version", ctx.version),
            ("Results included", len(resolved.included_result_ids))]
    return ExportDocument(
        title=info.title, module="report_studio", module_label=MODULE_LABELS["report_studio"],
        source_label=f"Report {info.id} v{info.version}", project_name=ctx.project_name, generated_at=ctx.now,
        workforge_version=ctx.version, engine="reporting", engine_version=resolved.engine_version, mode="full",
        complete=complete, status_reasons=reasons, metadata=meta, parameters={"report_version": info.version},
        warnings=list(resolved.notes), sections=sections + [_warnings_section(list(resolved.notes), reasons)],
        payload=payload, source_sha256=canonical_sha256(payload))
