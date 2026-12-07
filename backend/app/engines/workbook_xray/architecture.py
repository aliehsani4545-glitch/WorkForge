"""Technical architecture of a workbook: sheet roles, flow layers and bottlenecks (Workbook X-Ray).

Roles describe *technical dependency structure only*, derived from reference counts, formula/constant shares and
sheet visibility. They do not say what a sheet means for the business, and no business rule is inferred from them.

Role rules (first match wins):

* ``hidden_support``: a hidden or very hidden sheet that other sheets read.
* ``isolated``: no references to or from other sheets.
* ``input``: reads no other sheet, is read by at least one, and holds at least as many constants as formulas.
* ``output``: reads other sheets and no other sheet reads it (a result or report end point).
* ``central_calculation``: reads and is read, holds formulas, and is a hub of the flow: its betweenness is at least
  half of the workbook's highest (and above zero), or it reads three or more sheets and two or more read it.
* ``intermediate_calculation``: every other sheet with formulas that is read by other sheets.

Bottlenecks: articulation points of the (undirected) sheet graph, the sheets with the highest betweenness, the
cells with the most direct dependents and the ranges read by the most formulas. A bottleneck is a place where many
dependencies meet; it is not a claim that anything there is wrong.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import networkx as nx

from app.models.xray import Bottleneck, SheetArchitecture, SheetEdge, SheetSummary, WorkbookArchitecture

DISCLAIMER = ("Roles and bottlenecks describe technical dependency structure (who reads whom, how many formulas and "
              "constants). They do not describe business meaning, and no business rule is inferred from reference "
              "counts. Hidden-sheet and dynamic references follow the same static rules as the rest of X-Ray.")
TOP_N = 15


def build_architecture(sheets: list[SheetSummary], edges: list[SheetEdge], g: nx.DiGraph,
                       range_refs: dict[str, int]) -> WorkbookArchitecture:
    names = [s.name for s in sheets]
    sg = nx.DiGraph()
    sg.add_nodes_from(names)
    weights: Counter[tuple[str, str]] = Counter()
    for e in edges:
        if e.external or e.source_sheet == e.target_sheet:
            continue
        # value flow: precedent (target_sheet) -> dependent (source_sheet)
        sg.add_edge(e.target_sheet, e.source_sheet)
        weights[(e.target_sheet, e.source_sheet)] += e.reference_count
    between = nx.betweenness_centrality(sg) if sg.number_of_edges() else {n: 0.0 for n in names}
    articulation = set(nx.articulation_points(sg.to_undirected())) if sg.number_of_edges() else set()
    max_b = max(between.values(), default=0.0)

    # layers on the condensation (cycles collapse into one layer node)
    cond = nx.condensation(sg)
    layer_of: dict[str, int] = {}
    for comp in nx.topological_sort(cond):
        preds = list(cond.predecessors(comp))
        lvl = 0 if not preds else 1 + max(cond.nodes[p]["layer"] for p in preds)
        cond.nodes[comp]["layer"] = lvl
        for n in cond.nodes[comp]["members"]:
            layer_of[n] = lvl
    sheet_cycles = sorted(sorted(cond.nodes[c]["members"]) for c in cond.nodes if len(cond.nodes[c]["members"]) > 1)

    out: list[SheetArchitecture] = []
    for s in sheets:
        precedents = sorted(sg.predecessors(s.name))
        dependents = sorted(sg.successors(s.name))
        b = round(float(between.get(s.name, 0.0)), 6)
        ev = [f"{s.formula_count} formula cells, {s.constant_cell_count} constant cells",
              f"reads {len(precedents)} sheet(s), read by {len(dependents)} sheet(s)",
              f"betweenness {b:.3f} (highest in workbook {max_b:.3f})"]
        if s.state != "visible" and dependents:
            role = "hidden_support"
            ev.append(f"the sheet is {s.state} and {len(dependents)} sheet(s) read it")
        elif not precedents and not dependents:
            role = "isolated"
            ev.append("no references to or from other sheets")
        elif not precedents and dependents and s.constant_cell_count >= s.formula_count:
            role = "input"
            ev.append("reads no other sheet and holds at least as many constants as formulas")
        elif precedents and not dependents:
            role = "output"
            ev.append("reads other sheets and no sheet reads it (an end point of the flow)")
        elif s.formula_count > 0 and precedents and dependents and (
                (max_b > 0 and b >= 0.5 * max_b) or (len(precedents) >= 3 and len(dependents) >= 2)):
            role = "central_calculation"
            ev.append("a hub of the flow (high betweenness or many sheets in and out)")
        else:
            role = "intermediate_calculation"
            ev.append("computes values that other sheets read" if s.formula_count else
                      "is read by other sheets and holds more formulas than constants")
        if s.name in articulation:
            ev.append("articulation point: removing it would split the sheet graph")
        out.append(SheetArchitecture(name=s.name, state=s.state, role=role, evidence=ev,  # type: ignore[arg-type]
                                     layer=layer_of.get(s.name, 0), formula_count=s.formula_count,
                                     constant_count=s.constant_cell_count, precedent_sheets=precedents,
                                     dependent_sheets=dependents, betweenness=b,
                                     articulation_point=s.name in articulation))

    bottlenecks: list[Bottleneck] = []
    for n in sorted(articulation):
        bottlenecks.append(Bottleneck(kind="sheet", ref=n, metric="articulation_point", value=1.0,
                                      explanation="All dependency paths between some sheets pass through this sheet."))
    for n, b in sorted(between.items(), key=lambda kv: (-kv[1], kv[0]))[:5]:
        if b > 0:
            bottlenecks.append(Bottleneck(kind="sheet", ref=n, metric="betweenness", value=round(float(b), 6),
                                          explanation="Share of shortest sheet-to-sheet dependency paths through "
                                                      "this sheet."))
    fan_in: list[tuple[int, str]] = []
    for node in g.nodes:
        if ":" in node or node.startswith("["):
            continue
        d = g.in_degree(node)
        if d >= 2:
            fan_in.append((d, node))
    for d, node in sorted(fan_in, key=lambda t: (-t[0], t[1]))[:TOP_N]:
        bottlenecks.append(Bottleneck(kind="cell", ref=node, metric="direct_dependents", value=float(d),
                                      explanation=f"{d} formulas or ranges read this cell directly; a change here "
                                                  "reaches all of them."))
    for rng, cnt in sorted(range_refs.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N]:
        if cnt >= 2:
            bottlenecks.append(Bottleneck(kind="range", ref=rng, metric="referencing_formulas", value=float(cnt),
                                          explanation=f"{cnt} formula cells read exactly this range."))
    layers: dict[int, list[str]] = defaultdict(list)
    for s in out:
        layers[s.layer].append(s.name)
    return WorkbookArchitecture(sheets=out, bottlenecks=bottlenecks,
                                layers=[sorted(layers[k]) for k in sorted(layers)], sheet_cycles=sheet_cycles,
                                disclaimer=DISCLAIMER)
