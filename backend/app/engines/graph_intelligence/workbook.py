"""Workbook dependency graphs from a stored Workbook X-Ray (and optionally the deep structure analysis).

Formula parsing is never re-implemented: every reference stored by X-Ray is re-read with X-Ray's own
``parse_reference`` and resolved to areas with X-Ray's own ``resolve`` (the same functions X-Ray used to
build its dependency graph), on a workbook model rebuilt from the X-Ray record (sheet order and defined
names). Declared Excel tables are rebuilt from the record too (records made since tables are stored), so
structured references resolve with X-Ray's own table logic; in older records they stay unresolved nodes.

Dynamic references: when the deep structure analysis of the same file version is available, INDIRECT/OFFSET
targets it resolved from literal arguments are added as separate ``dynamic_reference`` edges with
``basis = dynamic_literal`` (never mixed with plain references). Computed arguments stay unresolved and are
listed as a limitation.

Edge direction: u -> v means the value of u flows into v (v depends on u). X-Ray's own graph points the
other way (formula -> precedent); Structure's sheet edges use this direction.

Sheet level: one node per sheet (plus external workbooks); edge weights are X-Ray's reference counts.
Cell level: formula cells, the cells they read, ranges kept whole (larger than the expansion limit, or
whole rows / columns), defined names, structured references and external targets.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable

from openpyxl.utils import get_column_letter, range_boundaries

from app.engines.workbook_xray.graph import Area, TableInfo, WorkbookModel, resolve
from app.engines.workbook_xray.references import MAX_COL, MAX_ROW, NameContext, parse_reference
from app.models.graph import GraphData, GraphEvidence, WorkbookGraphSource
from app.models.results import FindingClass, Severity
from app.models.workbook_structure import WorkbookStructure
from app.models.xray import WorkbookXRay

from .common import FindingList, GraphAccumulator, GraphTooLarge, evidence_ref, listing

SEMANTICS = ("u -> v: the value of u flows into v (v depends on u). Downstream of X = everything that "
             "depends on X (its impact); upstream of X = everything X depends on.")


def _a1(row: int, col: int) -> str:
    return f"{get_column_letter(min(col, MAX_COL))}{row}"


def _clip(text: str, n: int = 300) -> str:
    return text if len(text) <= n else text[: n - 3] + "..."


def rebuild_model(xray: WorkbookXRay) -> tuple[NameContext, WorkbookModel, list[str]]:
    """X-Ray's name context and workbook model, rebuilt from the stored record."""
    ctx, model = NameContext(), WorkbookModel()
    for s in xray.sheets:
        ctx.sheets[s.name.lower()] = s.name
        model.sheets[s.name.lower()] = s.name
        model.sheet_order.append(s.name)
    for t in xray.excel_tables or []:
        c1, r1, c2, r2 = range_boundaries(t.ref)
        model.tables[t.name.lower()] = TableInfo(t.name, t.sheet, c1, r1, c2, r2, list(t.columns), t.header_rows,
                                                 t.totals_rows)
        ctx.tables.add(t.name.lower())
    unresolved: list[str] = []
    for n in xray.named_ranges:
        key = n.name.lower()
        dests: list[tuple[str, str]] | None
        if not n.valid:
            dests = []
        else:
            value = n.value.lstrip("=").strip()
            parsed = parse_reference(value, n.scope or (model.sheet_order[0] if model.sheet_order else ""), ctx)
            if parsed.kind in ("cell", "range", "whole_column", "whole_row") and parsed.sheet and parsed.target:
                dests = [(parsed.sheet, parsed.target)]
            elif parsed.kind == "external" and parsed.target:
                dests = [(f"[{parsed.external_workbook}]{parsed.sheet or ''}", parsed.target)]
            else:
                dests = None
                unresolved.append(n.name)
        if n.scope is None:
            ctx.workbook_names.add(key)
            model.workbook_names[key] = dests
        else:
            ctx.sheet_names.setdefault(n.scope.lower(), set()).add(key)
            model.sheet_names.setdefault(n.scope.lower(), {})[key] = dests
    return ctx, model, unresolved


def build_workbook_graph(xray: WorkbookXRay, spec: WorkbookGraphSource, *, xray_id: str,
                         structure: WorkbookStructure | None = None,
                         cancel_check: Callable[[], None] | None = None
                         ) -> tuple[GraphData, FindingList]:
    findings = FindingList("graph.build")
    limitations: list[str] = []
    if spec.granularity == "sheet":
        graph = _sheet_graph(xray, spec, xray_id, structure, findings, limitations, cancel_check)
    else:
        graph = _cell_graph(xray, spec, xray_id, structure, findings, limitations, cancel_check)

    # Source facts carried over from X-Ray (independent of granularity).
    if xray.formulas_truncated:
        limitations.append(f"X-Ray stored {len(xray.formulas)} of {xray.formula_count} formulas "
                           "(max_formulas); formulas beyond that are not in the cell graph.")
    for reason in xray.dependency_graph.incompleteness_reasons:
        limitations.append(f"X-Ray dependency graph incomplete: {reason}.")
    dyn = structure.dynamic_references if structure is not None else None
    if xray.dynamic_reference_cells and dyn is None:
        cells = sorted(xray.dynamic_reference_cells)
        limitations.append(f"{len(cells)} formula cells use INDIRECT/OFFSET; their targets are not resolved here "
                           "(run the deep structure analysis to resolve those with literal arguments).")
        findings.add(FindingClass.limitation, Severity.medium,
                     f"Dynamic references (INDIRECT/OFFSET) in {len(cells)} cells are not resolved; "
                     f"edges from their real targets are missing: {listing(cells)}.",
                     [evidence_ref("cell", c) for c in cells[:50]], tag="dynamic")
    elif dyn is not None and (dyn.resolved or dyn.unresolved):
        lit = [r for r in dyn.resolved_examples if r.function != "NAME"]
        if lit:
            findings.add(FindingClass.fact, Severity.info,
                         f"{len(lit)} INDIRECT/OFFSET reference(s) were resolved from literal arguments by the deep "
                         "structure analysis and are shown as separate 'dynamic_reference' edges (basis: "
                         "dynamic_literal).",
                         [evidence_ref("cell", r.cell, f"{r.function} -> {r.target}") for r in lit[:50]],
                         tag="dynamic_resolved")
        if dyn.unresolved:
            reasons = ", ".join(f"{k}: {v}" for k, v in sorted(dyn.unresolved_reasons.items()))
            cells = sorted({u.cell for u in dyn.unresolved_examples})
            limitations.append(f"{dyn.unresolved} INDIRECT/OFFSET reference(s) have computed arguments and cannot "
                               f"be resolved statically ({reasons}); their edges are missing.")
            findings.add(FindingClass.limitation, Severity.medium,
                         f"{dyn.unresolved} dynamic reference(s) cannot be resolved statically ({reasons}); edges "
                         f"from their real targets are missing: {listing(cells)}.",
                         [evidence_ref("cell", c) for c in cells[:50]], tag="dynamic")
        if len(dyn.resolved_examples) < dyn.resolved and granularity_is_cell(spec):
            limitations.append(f"The structure analysis lists {len(dyn.resolved_examples)} of {dyn.resolved} "
                               "resolved dynamic references; only those listed have cell edges.")
    if xray.broken_references:
        b = xray.broken_references
        findings.add(FindingClass.fact, Severity.medium,
                     f"X-Ray found {len(b)} broken references (#REF!, missing sheets, undefined names, "
                     "out-of-bounds); they have no edges in the graph.",
                     [evidence_ref("cell", f"{x.sheet}!{x.cell}", f"{x.reason}: {x.formula[:300]}") for x in b[:50]],
                     tag="broken")
    graph.limitations = limitations
    graph.complete = not limitations
    return graph, findings


def granularity_is_cell(spec: WorkbookGraphSource) -> bool:
    return spec.granularity != "sheet"


# ---------------------------------------------------------------- sheet level
def _sheet_graph(xray: WorkbookXRay, spec: WorkbookGraphSource, xray_id: str, structure: WorkbookStructure | None,
                 findings: FindingList, limitations: list[str], cancel_check: Callable[[], None] | None
                 ) -> GraphData:
    acc = GraphAccumulator(directed=True, max_nodes=spec.max_nodes)
    for s in xray.sheets:
        acc.node(f"sheet:{s.name}", s.name, "sheet",
                 {"state": s.state, "formula_count": s.formula_count, "constant_cell_count": s.constant_cell_count,
                  "dimensions": s.dimensions},
                 GraphEvidence(kind="sheet", ref=s.name, detail=f"{s.formula_count} formulas (X-Ray {xray_id})"))
    # Example formulas per (precedent, dependent) pair, found with X-Ray's own resolution.
    ctx, model, _ = rebuild_model(xray)
    examples: dict[tuple[str, str], list[GraphEvidence]] = defaultdict(list)
    for i, f in enumerate(xray.formulas):
        if cancel_check is not None and i % 5000 == 0:
            cancel_check()
        for r in f.references:
            areas, _ = resolve(parse_reference(r.raw, f.sheet, ctx), f.sheet, f.row, f.column, model)
            for a in areas:
                pre = a.sheet if not a.external else (a.label or a.sheet).split("!")[0]
                if not a.external and pre == f.sheet:
                    continue
                lst = examples[(pre, f.sheet)]
                if len(lst) < 10:
                    ev = GraphEvidence(kind="formula", ref=f"{f.sheet}!{f.cell}",
                                       detail=_clip(f"{f.formula}  (reads {r.raw})", 500))
                    if ev not in lst:
                        lst.append(ev)
    struct_edges = {(e.precedent_sheet, e.dependent_sheet): e for e in (structure.dependency_edges if structure else [])}
    externals = 0
    for e in xray.sheet_edges:
        dep = e.source_sheet
        if e.external:
            if not spec.include_external:
                externals += 1
                continue
            pre_id = f"external:{e.target_sheet}"
            acc.node(pre_id, e.target_sheet, "external", {},
                     GraphEvidence(kind="external", ref=e.target_sheet[:500], detail="External workbook reference"))
        else:
            pre_id = f"sheet:{e.target_sheet}"
        attrs: dict = {"reference_count": e.reference_count}
        se = struct_edges.get((e.target_sheet, dep))
        if se is not None:
            attrs.update(formula_cells=se.formula_cells, precedent_ranges=", ".join(se.precedent_ranges)[:500],
                         dependent_ranges=", ".join(se.dependent_ranges)[:500])
        evs = examples.get((e.target_sheet, dep), [])
        if not evs and se is not None:
            evs = [GraphEvidence(kind="formula", ref=f"{dep}!{se.example_cell}", detail=_clip(se.example_formula, 500))]
        acc.edge(pre_id, f"sheet:{dep}", "external_reference" if e.external else "sheet_reference",
                 float(e.reference_count), attrs=attrs)
        edge = acc.edges[(pre_id, f"sheet:{dep}")]
        edge.evidence = evs[:10]
        edge.total = e.reference_count
        edge.count = e.reference_count
    if externals:
        limitations.append(f"{externals} sheet edges to external workbooks were left out (include_external=false).")
    dyn = structure.dynamic_references if structure is not None else None
    for de in (dyn.additional_sheet_edges if dyn is not None else []):
        u, v = f"sheet:{de.precedent_sheet}", f"sheet:{de.dependent_sheet}"
        if u not in acc.nodes or v not in acc.nodes:
            continue
        if (u, v) in acc.edges:  # also a plain reference: keep its kind, record the dynamic part beside it
            acc.edges[(u, v)].attrs.update(dynamic_reference_count=de.reference_count, dynamic_basis=de.basis)
            continue
        evs = [GraphEvidence(kind="formula", ref=r.cell[:500], detail=_clip(f"{r.expression}  ({r.function} -> "
                                                                             f"{r.target})", 500))
               for r in dyn.resolved_examples
               if r.basis == de.basis and r.cell.rsplit("!", 1)[0].strip("'") == de.dependent_sheet
               and r.target.rsplit("!", 1)[0].strip("'") == de.precedent_sheet][:10]
        acc.edge(u, v, "dynamic_reference", float(de.reference_count),
                 attrs={"reference_count": de.reference_count, "basis": de.basis})
        edge = acc.edges[(u, v)]
        edge.evidence = evs
        edge.total = de.reference_count
        edge.count = de.reference_count
    return acc.build(source_kind="workbook", edge_semantics=SEMANTICS, weight_meaning="strength", complete=True,
                     limitations=[], stats={"granularity": "sheet", "xray_id": xray_id,
                                            "sheet_edges": len(xray.sheet_edges),
                                            "structure_evidence": structure is not None})


# ---------------------------------------------------------------- cell level
def _cell_graph(xray: WorkbookXRay, spec: WorkbookGraphSource, xray_id: str, structure: WorkbookStructure | None,
                findings: FindingList, limitations: list[str], cancel_check: Callable[[], None] | None
                ) -> GraphData:
    acc = GraphAccumulator(directed=True, max_nodes=spec.max_nodes)
    ctx, model, unresolved_names = rebuild_model(xray)
    order = {s: i for i, s in enumerate(model.sheet_order)}
    formulas = sorted(xray.formulas, key=lambda f: (order.get(f.sheet, 1 << 30), f.sheet, f.row, f.column))
    formula_ids = {f"{f.sheet}!{f.cell}" for f in formulas}
    index: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for f in formulas:
        index[f.sheet][f.column].append(f.row)
    for cols in index.values():
        for rows in cols.values():
            rows.sort()
    range_nodes: set[str] = set()
    name_nodes: set[str] = set()
    counters = {"error_references": 0, "unresolved_references": 0, "external_skipped": 0, "range_nodes": 0,
                "dynamic_edges_resolved": 0}
    reasons: set[str] = set()
    processed = 0
    stopped = False
    cap_message = ""

    def cell_node(sheet: str, row: int, col: int) -> str:
        nid = f"{sheet}!{_a1(row, col)}"
        if nid not in formula_ids:
            acc.node(nid, nid, "cell", {"sheet": sheet, "cell": _a1(row, col)},
                     GraphEvidence(kind="cell", ref=nid, detail="Cell read by a formula (no formula of its own)"))
        return nid

    def area_into(area: Area, target: str, ev: GraphEvidence, kind: str = "reference") -> None:
        if area.external or area.bounds is None:
            if not spec.include_external:
                counters["external_skipped"] += 1
                return
            label = area.label or area.sheet
            nid = f"external:{label}"
            acc.node(nid, label, "external", {}, GraphEvidence(kind="external", ref=label[:500],
                                                                detail="External workbook reference"))
            acc.edge(nid, target, kind, None, ev)
            return
        c1, r1, c2, r2 = area.bounds
        size = (c2 - c1 + 1) * (r2 - r1 + 1)
        whole = r1 == 1 and r2 == MAX_ROW or c1 == 1 and c2 == MAX_COL
        if size <= spec.range_expansion_limit and not whole:
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    acc.edge(cell_node(area.sheet, r, c), target, kind, None, ev)
            return
        rng = f"{_a1(r1, c1)}:{_a1(r2, c2)}"
        if r1 == 1 and r2 == MAX_ROW:
            rng = f"{get_column_letter(c1)}:{get_column_letter(c2)}"
        elif c1 == 1 and c2 == MAX_COL:
            rng = f"{r1}:{r2}"
        nid = f"{area.sheet}!{rng}"
        if nid not in range_nodes:
            acc.node(nid, nid, "range", {"sheet": area.sheet, "cells": size},
                     GraphEvidence(kind="range", ref=nid, detail=f"Range of {size} cells kept as one node"))
            range_nodes.add(nid)
            counters["range_nodes"] += 1
            # Formula cells inside the range feed it (keeps cycles through ranges visible).
            for col, rows in index.get(area.sheet, {}).items():
                if c1 <= col <= c2:
                    for r in rows[bisect_left(rows, r1):bisect_right(rows, r2)]:
                        acc.edge(f"{area.sheet}!{_a1(r, col)}", nid, "contained_in", None,
                                 GraphEvidence(kind="range", ref=nid, detail="Formula cell inside the range"))
        acc.edge(nid, target, kind, None, ev)

    try:
        for f in formulas:
            nid = f"{f.sheet}!{f.cell}"
            acc.node(nid, nid, "formula",
                     {"sheet": f.sheet, "cell": f.cell, "formula": _clip(f.formula, 500),
                      "functions": ", ".join(f.functions)[:300], "volatile": f.is_volatile,
                      "dynamic_reference": f.has_dynamic_reference},
                     GraphEvidence(kind="formula", ref=nid, detail=_clip(f.formula, 1000)))
        for i, f in enumerate(formulas):
            if cancel_check is not None and i % 2000 == 0:
                cancel_check()
            target = f"{f.sheet}!{f.cell}"
            for r in f.references:
                ev = GraphEvidence(kind="formula", ref=target, detail=_clip(f"{f.formula}  (reads {r.raw})", 500))
                parsed = parse_reference(r.raw, f.sheet, ctx)
                if parsed.kind == "error":
                    counters["error_references"] += 1
                    continue
                areas, reason = resolve(parsed, f.sheet, f.row, f.column, model)
                if parsed.kind == "named":
                    name = parsed.target or parsed.raw
                    scope = model.canonical(parsed.sheet) if parsed.sheet else f.sheet
                    scoped = name.lower() in model.sheet_names.get(scope.lower(), {})
                    name_id = f"name:{scope + '!' if scoped else ''}{name}"
                    first = name_id not in name_nodes
                    acc.node(name_id, name if not scoped else f"{scope}!{name}", "name",
                             {"scope": scope if scoped else "workbook"},
                             GraphEvidence(kind="name", ref=name[:500], detail="Defined name"))
                    name_nodes.add(name_id)
                    acc.edge(name_id, target, "reference", None, ev)
                    if first:
                        for a in areas:
                            area_into(a, name_id, GraphEvidence(kind="name", ref=name[:500],
                                                                detail="Destination of the defined name"))
                    if reason:
                        reasons.add(reason)
                        counters["unresolved_references"] += 1
                    continue
                if parsed.kind == "structured" and not areas:
                    sid = f"structured:{parsed.target or parsed.raw}"
                    acc.node(sid, parsed.target or parsed.raw, "structured", {},
                             GraphEvidence(kind="formula", ref=target, detail=(
                                 "Structured (table) reference; the table area is not in this X-Ray record (re-run "
                                 "X-Ray)" if xray.excel_tables is None else
                                 "Structured (table) reference that does not resolve to a table area")))
                    acc.edge(sid, target, "reference", None, ev)
                    counters["unresolved_references"] += 1
                    continue
                if reason:
                    reasons.add(reason)
                    counters["unresolved_references"] += 1
                for a in areas:
                    area_into(a, target, ev)
            processed += 1
        dyn = structure.dynamic_references if structure is not None else None
        formula_by_id = {f"{f.sheet}!{f.cell}": f for f in formulas} if dyn is not None else {}
        for rd in (dyn.resolved_examples if dyn is not None else []):
            if rd.function == "NAME" or rd.cell not in formula_ids:
                continue
            sheet = rd.cell.rsplit("!", 1)[0].strip("'")
            fr = formula_by_id.get(rd.cell)
            if fr is None:
                continue
            areas, _reason = resolve(parse_reference(rd.target, sheet, ctx), sheet, fr.row, fr.column, model)
            ev = GraphEvidence(kind="formula", ref=rd.cell[:500],
                               detail=_clip(f"{rd.expression}  ({rd.function} resolved from literals -> {rd.target})",
                                            500))
            for a in areas:
                area_into(a, rd.cell, ev, kind="dynamic_reference")
            counters["dynamic_edges_resolved"] += 1 if areas else 0
    except GraphTooLarge:
        stopped = True
        cap_message = (f"The node cap ({spec.max_nodes}) was reached after {processed} of {len(formulas)} "
                       "formula cells; the remaining formulas' references are not in the graph.")
        limitations.append(cap_message)
    if unresolved_names:
        limitations.append(f"{len(unresolved_names)} defined names do not refer to a single static range and have "
                           f"no precedents in the graph: {listing(sorted(unresolved_names))}.")
    if counters["unresolved_references"]:
        limitations.append(f"{counters['unresolved_references']} references could not be resolved to cells "
                           "(structured references or dynamic names); they appear as unresolved nodes.")
    if counters["external_skipped"]:
        limitations.append(f"{counters['external_skipped']} external references were left out (include_external=false).")
    if stopped:
        findings.add(FindingClass.limitation, Severity.medium, cap_message, tag="cap")
    return acc.build(source_kind="workbook", edge_semantics=SEMANTICS, weight_meaning="none", complete=True,
                     limitations=[], stats={"granularity": "cell", "xray_id": xray_id, "formulas_used": processed,
                                            "range_expansion_limit": spec.range_expansion_limit,
                                            "node_cap_reached": stopped, **counters})
