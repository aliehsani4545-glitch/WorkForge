"""Graph Intelligence engine: builders, analyses and views on small hand-checkable graphs."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.datasets import LoadedTable
from app.engines.graph_intelligence import (build_schedule_graph, build_summary, build_table_graph,
                                            build_workbook_graph, load_graph, make_view, node_detail, run_analysis,
                                            search_nodes)
from app.engines.graph_intelligence.common import FindingList
from app.engines.workbook_xray import analyze_workbook
from app.models.graph import (CentralityParams, CommunitiesParams, ComponentsParams, CyclesParams, DependencyParams,
                              GraphViewRequest, LongestChainParams, PathsParams, ScheduleGraphSource, TableGraphSource,
                              WorkbookGraphSource)
from app.models.results import FindingClass, ResultStatus
from app.models.scheduling import SchedulingProblem


# ---------------------------------------------------------------- helpers
def table(rows: list[tuple], columns=("src", "dst", "w")) -> LoadedTable:
    data = {c: [r[i] for r in rows] for i, c in enumerate(columns)}
    return LoadedTable.from_frame(pl.DataFrame(data, strict=False), table_id="data", source_format="csv")


def edge_graph(rows, **kw):
    spec = TableGraphSource(file_id="pfl_x", table_id="data", source_column="src", target_column="dst",
                            weight_column=kw.pop("weight", "w"), **kw)
    graph, _ = build_table_graph(table(rows), spec, file_label="edges.csv")
    return graph


CHAIN = [("A", "B", 1), ("B", "C", 1), ("A", "C", 5), ("C", "D", 1), ("E", "F", 1),
         (None, "X", 1), ("G", "H", "abc")]


# ---------------------------------------------------------------- table edge lists
def test_table_builder_counts_and_skips():
    g = edge_graph(CHAIN, weight_meaning="distance")
    assert [n.id for n in g.nodes] == ["A", "B", "C", "D", "E", "F"]
    assert len(g.edges) == 5
    assert g.stats["rows_skipped"] == 2
    assert g.stats["skipped_missing_endpoint"] == 1 and g.stats["skipped_invalid_weight"] == 1
    assert not g.complete and "2 of 7 rows were skipped" in g.limitations[0]
    ac = next(e for e in g.edges if (e.source, e.target) == ("A", "C"))
    assert ac.weight == 5 and ac.evidence[0].kind == "row" and ac.evidence[0].ref == "data:2"


def test_table_builder_merges_repeats_and_directions():
    rows = [("A", "B", 2, "fwd"), ("A", "B", 3, "->"), ("C", "B", 1, "backward"), ("D", "E", 1, "both"),
            ("F", "G", 1, "sideways")]
    spec = TableGraphSource(file_id="p", table_id="data", source_column="src", target_column="dst",
                            weight_column="w", direction_column="dir")
    graph, findings = build_table_graph(table(rows, ("src", "dst", "w", "dir")), spec, file_label="x")
    pairs = {(e.source, e.target): e for e in graph.edges}
    # 'fwd' is not a recognised value: skipped and reported.
    assert pairs[("A", "B")].count == 1 and pairs[("A", "B")].weight == 3
    assert ("B", "C") in pairs and ("D", "E") in pairs and ("E", "D") in pairs
    assert graph.stats["skipped_unknown_direction"] == 2
    assert "'sideways' x1" in graph.limitations[0]
    with pytest.raises(ValidationFailed):
        build_table_graph(table(rows, ("src", "dst", "w", "dir")),
                          spec.model_copy(update={"weight_column": "nope"}), file_label="x")


def test_strength_sums_and_distance_takes_min():
    rows = [("A", "B", 2), ("A", "B", 3)]
    assert edge_graph(rows).edges[0].weight == 5  # strength -> sum
    assert edge_graph(rows, weight_meaning="distance").edges[0].weight == 2


def test_undirected_merges_both_orientations():
    g = edge_graph([("A", "B", 1), ("B", "A", 1)], directed=False)
    assert len(g.edges) == 1 and g.edges[0].count == 2


# ---------------------------------------------------------------- analyses
def test_paths_shortest_weighted_and_simple():
    g = edge_graph(CHAIN, weight_meaning="distance")
    out = run_analysis(g, PathsParams(source="A", target="D"))
    assert [n.id for n in out.result.paths[0].nodes] == ["A", "C", "D"]
    assert out.result.shortest_path_count == 1
    w = run_analysis(g, PathsParams(source="A", target="D", mode="weighted"))
    assert [n.id for n in w.result.paths[0].nodes] == ["A", "B", "C", "D"] and w.result.paths[0].distance == 3
    s = run_analysis(g, PathsParams(source="A", target="D", mode="all_simple"))
    assert [[n.id for n in p.nodes] for p in s.result.paths] == [["A", "C", "D"], ["A", "B", "C", "D"]]
    none = run_analysis(g, PathsParams(source="D", target="A"))
    assert none.result.paths == [] and next(m for m in none.metrics if m.key == "graph.path_hops").value is None
    back = run_analysis(g, PathsParams(source="D", target="A", ignore_direction=True))
    assert [n.id for n in back.result.paths[0].nodes] == ["D", "C", "A"]


def test_weighted_path_not_computable_with_bad_weights():
    g = edge_graph([("A", "B", -1), ("B", "C", 1)], weight_meaning="distance")
    out = run_analysis(g, PathsParams(source="A", target="C", mode="weighted"))
    assert out.status == ResultStatus.not_computable and "negative" in out.status_explanation
    unweighted = edge_graph([("A", "B", 1)], weight=None)
    assert run_analysis(unweighted, PathsParams(source="A", target="B", mode="weighted")).status == \
        ResultStatus.not_computable


def test_components_and_dependency_chain():
    g = edge_graph(CHAIN)
    comp = run_analysis(g, ComponentsParams())
    assert comp.result.weak_count == 2 and [x.size for x in comp.result.weak] == [4, 2]
    assert comp.result.strong_count == 6 and comp.result.strong_nontrivial == []
    dep = run_analysis(g, DependencyParams(node="A"))
    assert [[n.id for n in lv.nodes] for lv in dep.result.downstream] == [["B", "C"], ["D"]]
    assert dep.result.downstream_count == 3 and dep.result.upstream_count == 0
    up = run_analysis(g, DependencyParams(node="D"))
    assert [[n.id for n in lv.nodes] for lv in up.result.upstream] == [["C"], ["A", "B"]]
    assert {m.key: m.value for m in up.metrics}["graph.dependency_size"] == 3
    limited = run_analysis(g, DependencyParams(node="A", max_depth=1))
    assert limited.result.downstream_count == 2
    chain = run_analysis(g, LongestChainParams())
    assert [n.id for n in chain.result.chain] == ["A", "B", "C", "D"] and chain.result.length == 3


def test_cycles_and_condensed_chain():
    g = edge_graph([("A", "B", 1), ("B", "C", 1), ("C", "A", 1), ("C", "C", 1), ("C", "D", 1)])
    out = run_analysis(g, CyclesParams())
    assert [[n.id for n in c.nodes] for c in out.result.cycles] == [["C"], ["A", "B", "C"]]
    assert out.result.cyclic_component_count == 1 and out.result.self_loop_count == 1
    assert {m.key: m.value for m in out.metrics}["graph.cycle_count"] == 2
    capped = run_analysis(g, CyclesParams(max_cycles=1))
    assert capped.result.truncated and {m.key: m.value for m in capped.metrics}["graph.cycle_count"] is None
    chain = run_analysis(g, LongestChainParams())
    assert chain.result.on_condensation and chain.result.length == 1
    assert [n.id for n in chain.result.groups[0]] == ["A", "B", "C"]


def test_centrality_hand_checked():
    star = edge_graph([("hub", x, 1) for x in "abcd"], directed=False, weight=None)
    out = run_analysis(star, CentralityParams())
    m = {x.measure: x for x in out.result.measures}
    assert m["degree"].top[0].id == "hub" and m["degree"].top[0].value == 1.0
    assert m["betweenness"].top[0].id == "hub" and m["betweenness"].top[0].value == 1.0
    assert m["closeness"].top[0].value == 1.0
    assert abs(sum(v["pagerank"] for v in out.result.scores.values()) - 1.0) < 1e-6
    path = edge_graph([("a", "b", 1), ("b", "c", 1)], directed=False, weight=None)
    sc = run_analysis(path, CentralityParams()).result.scores
    assert sc["b"]["betweenness"] == 1.0 and sc["a"]["betweenness"] == 0.0


def test_communities_deterministic():
    rows = [("a", "b", 1), ("b", "c", 1), ("a", "c", 1), ("x", "y", 1), ("y", "z", 1), ("x", "z", 1), ("c", "x", 1)]
    g = edge_graph(rows, directed=False)
    one = run_analysis(g, CommunitiesParams(seed=7))
    two = run_analysis(g, CommunitiesParams(seed=7))
    assert one.result.model_dump() == two.result.model_dump()
    assert [sorted(n.id for n in c.nodes) for c in one.result.communities] == [["a", "b", "c"], ["x", "y", "z"]]
    assert one.result.modularity == pytest.approx(5 / 14, abs=1e-9)


# ---------------------------------------------------------------- workbook
def _book(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    inp = wb.active
    inp.title = "Inputs"
    inp["A1"], inp["A2"] = 10, 20
    calc = wb.create_sheet("Calc")
    calc["B1"] = "=Inputs!A1+Inputs!A2"
    calc["B2"] = "=B1*2"
    out = wb.create_sheet("My 'Out'")
    out["C1"] = "=Calc!B2+SUM(Inputs!A1:A2)"
    loop = wb.create_sheet("Loop")
    loop["A1"] = "=B1+1"
    loop["B1"] = "=A1"
    path = tmp_path / "deps.xlsx"
    wb.save(path)
    return path


def test_workbook_cell_graph_impact_and_cycle(tmp_path):
    xray = analyze_workbook(_book(tmp_path))
    graph, findings = build_workbook_graph(xray, WorkbookGraphSource(file_id="pfl_x", granularity="cell"),
                                           xray_id="xry_1")
    ids = {n.id: n for n in graph.nodes}
    assert ids["Calc!B1"].kind == "formula" and ids["Inputs!A1"].kind == "cell"
    assert ids["Calc!B1"].evidence[0].detail == "=Inputs!A1+Inputs!A2"
    dep = run_analysis(graph, DependencyParams(node="Inputs!A1"))
    assert {n.id for lv in dep.result.downstream for n in lv.nodes} == {"Calc!B1", "Calc!B2", "My 'Out'!C1"}
    # Impact direction is pinned: a precedent reaches its dependents, not the other way round.
    assert run_analysis(graph, DependencyParams(node="My 'Out'!C1")).result.downstream_count == 0
    metrics, _ = build_summary(graph, findings)
    vals = {m.key: m.value for m in metrics}
    assert vals["graph.cyclic_component_count"] == 1 and vals["graph.is_dag"] is False
    stored = findings.done()
    cyc = [f for f in stored if "Circular reference" in f.statement]
    assert len(cyc) == 1 and {e.ref for e in cyc[0].evidence} == {"Loop!A1", "Loop!B1"}


def test_workbook_range_node_above_limit(tmp_path):
    xray = analyze_workbook(_book(tmp_path))
    graph, _ = build_workbook_graph(xray, WorkbookGraphSource(file_id="p", granularity="cell",
                                                              range_expansion_limit=1), xray_id="xry_1")
    ids = {n.id: n for n in graph.nodes}
    assert ids["Inputs!A1:A2"].kind == "range"
    assert any(e.source == "Inputs!A1:A2" and e.target == "My 'Out'!C1" for e in graph.edges)


def test_workbook_sheet_graph(tmp_path):
    xray = analyze_workbook(_book(tmp_path))
    graph, findings = build_workbook_graph(xray, WorkbookGraphSource(file_id="p"), xray_id="xry_1")
    edges = {(e.source, e.target): e for e in graph.edges}
    assert edges[("sheet:Inputs", "sheet:Calc")].weight == 2
    assert edges[("sheet:Calc", "sheet:My 'Out'")].evidence[0].ref == "My 'Out'!C1"
    assert ("sheet:Inputs", "sheet:My 'Out'") in edges
    assert graph.weight_meaning == "strength" and graph.complete


def test_workbook_node_cap_marks_partial(tmp_path):
    xray = analyze_workbook(_book(tmp_path))
    spec = WorkbookGraphSource(file_id="p", granularity="cell").model_copy(update={"max_nodes": 6})
    graph, findings = build_workbook_graph(xray, spec, xray_id="x")
    assert not graph.complete and len(graph.nodes) == 6 and graph.stats["node_cap_reached"] is True
    assert any(f.finding_class == FindingClass.limitation for f in findings.done())


# ---------------------------------------------------------------- schedule
def test_schedule_single_points_of_failure():
    problem = SchedulingProblem.model_validate({
        "start_date": date(2027, 1, 4).isoformat(), "days": 7,
        "shifts": [{"id": "D", "name": "Day", "start": "07:00", "end": "15:00"},
                   {"id": "N", "name": "Night", "start": "22:00", "end": "06:00", "required_qualifications": ["night"]},
                   {"id": "X", "name": "Xray", "start": "08:00", "end": "16:00", "required_qualifications": ["xray"]}],
        "employees": [{"id": "E1", "name": "Ann", "team": "A", "qualifications": ["night"]},
                      {"id": "E2", "name": "Bo", "team": "A"},
                      {"id": "E3", "name": "Cy", "team": "B"}],
        "demand": [{"shift_id": "D", "min_staff": 2}, {"shift_id": "N", "min_staff": 1}],
    })
    graph, findings, counts = build_schedule_graph(problem, ScheduleGraphSource(model_id="scm_1"), model_id="scm_1",
                                                   model_version=3)
    assert counts == {"single_holder_qualifications": 1, "uncovered_qualifications": 1,
                      "single_eligible_shifts": 1, "understaffable_shifts": 0}
    kinds = {n.kind for n in graph.nodes}
    assert kinds == {"employee", "qualification", "shift", "team"}
    texts = [f.statement for f in findings.done()]
    assert any("'night' is held by one employee only (E1)" in t for t in texts)
    assert any("'xray'" in t and "no employee holds it" in t for t in texts)
    dep = run_analysis(graph, DependencyParams(node="employee:E1"))
    assert {n.id for lv in dep.result.downstream for n in lv.nodes} >= {"qualification:night", "shift:N"}


# ---------------------------------------------------------------- views
def test_view_cap_focus_and_determinism():
    rows = [("hub", f"n{i:02d}", 1) for i in range(30)] + [("n00", "far", 1)]
    lg = load_graph(edge_graph(rows))
    v = make_view(lg, GraphViewRequest(max_nodes=10))
    assert v.shown_nodes == 10 and v.omitted_nodes == 22 and v.matched_nodes == 32
    assert "hub" in {n.id for n in v.nodes} and v.omitted_by_kind == {"entity": 22}
    again = make_view(lg, GraphViewRequest(max_nodes=10))
    assert v.model_dump() == again.model_dump()
    f = make_view(lg, GraphViewRequest(focus="far", hops=1))
    assert {n.id for n in f.nodes} == {"far", "n00"}
    s = make_view(lg, GraphViewRequest(search="n0", include_nodes=["far"], layout="layered"))
    assert {n.id for n in s.nodes} == {f"n0{i}" for i in range(10)} | {"far"}
    assert all(0 <= n.x <= 1 and 0 <= n.y <= 1 for n in s.nodes)
    with pytest.raises(NotFoundError):
        make_view(lg, GraphViewRequest(focus="missing"))
    d = node_detail(lg, "n00")
    assert [p.node.id for p in d.predecessors] == ["hub"] and [s.node.id for s in d.successors] == ["far"]
    assert d.predecessors[0].edge.evidence[0].kind == "row"
    assert search_nodes(lg, "hub", 5)[0].id == "hub"


def test_finding_ids_are_valid_for_odd_names():
    f = FindingList("graph.build")
    f.add(FindingClass.fact, "info", "x" * 5000, tag="cycle")  # type: ignore[arg-type]
    out = f.done()
    assert out[0].id == "graph.build.cycle.0001" and len(out[0].statement) == 4000


def _dynamic_book(tmp_path: Path) -> Path:
    wb = openpyxl.Workbook()
    src = wb.active
    src.title = "Src"
    src["A1"], src["A2"] = 5, 7
    dash = wb.create_sheet("Dash")
    dash["A1"] = '=INDIRECT("Src!A1")*2'          # literal: resolvable
    other = wb.create_sheet("Other")
    other["A1"] = '=OFFSET(Src!A1,1,0)'            # also a plain reference to Src: edge exists already
    dash["B1"] = '="S"&"rc"'                       # a formula: its value is not known statically
    dash["A3"] = '=INDIRECT(B1&"!A2")'             # argument from a formula cell: not resolvable
    path = tmp_path / "dyn.xlsx"
    wb.save(path)
    return path


@pytest.mark.parametrize("granularity", ["sheet", "cell"])
def test_dynamic_references_resolved_from_literals_are_separate_edges(tmp_path, granularity):
    from app.engines.workbook_structure.engine import analyze_structure
    path = _dynamic_book(tmp_path)
    xray, structure = analyze_workbook(path), analyze_structure(path)
    assert structure.dynamic_references is not None and structure.dynamic_references.resolved >= 1
    spec = WorkbookGraphSource(file_id="p", granularity=granularity)
    graph, findings = build_workbook_graph(xray, spec, xray_id="x", structure=structure)
    dyn = [e for e in graph.edges if e.kind == "dynamic_reference"]
    if granularity == "sheet":
        assert [(e.source, e.target) for e in dyn] == [("sheet:Src", "sheet:Dash")]
        assert dyn[0].attrs["basis"] == "dynamic_literal" and dyn[0].evidence
        plain = next(e for e in graph.edges if (e.source, e.target) == ("sheet:Src", "sheet:Other"))
        assert plain.kind == "sheet_reference"
    else:
        pairs = {(e.source, e.target) for e in dyn}
        assert ("Src!A1", "Dash!A1") in pairs
        assert all(e.evidence and "resolved from literals" in e.evidence[0].detail for e in dyn)
        assert not any(e.target == "Dash!A3" for e in dyn)  # computed argument never guessed
    stored = findings.done()
    assert any("resolved from literal" in f.statement for f in stored)
    assert any(f.finding_class == FindingClass.limitation and "cannot be resolved statically" in f.statement
               for f in stored)
    assert not graph.complete  # one dynamic reference stays unresolved

    # Without the structure analysis nothing is resolved, and the limitation says how to get more.
    graph2, f2 = build_workbook_graph(xray, spec, xray_id="x")
    assert not [e for e in graph2.edges if e.kind == "dynamic_reference"]
    assert any("deep structure analysis" in lim for lim in graph2.limitations)


def test_structured_references_resolve_from_the_stored_table_definitions(tmp_path):
    from openpyxl.worksheet.table import Table
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Name", "Hours"])
    ws.append(["Ann", 5])
    ws.append(["Bo", 7])
    ws.add_table(Table(displayName="Staff", ref="A1:B3"))
    calc = wb.create_sheet("Calc")
    calc["A1"] = "=SUM(Staff[Hours])"
    path = tmp_path / "tables.xlsx"
    wb.save(path)
    xray = analyze_workbook(path)
    assert xray.excel_tables and xray.excel_tables[0].name == "Staff" and xray.excel_tables[0].ref == "A1:B3"
    graph, _ = build_workbook_graph(xray, WorkbookGraphSource(file_id="p", granularity="cell"), xray_id="x")
    sources = {e.source for e in graph.edges if e.target == "Calc!A1"}
    assert sources == {"Data!B2", "Data!B3"}  # the Hours data body, not the header
    assert not any(n.kind == "structured" for n in graph.nodes)

    # A record stored before tables were kept still shows the reference as an unresolved node, and says why.
    old = xray.model_copy(update={"excel_tables": None})
    graph2, _ = build_workbook_graph(old, WorkbookGraphSource(file_id="p", granularity="cell"), xray_id="x")
    node = next(n for n in graph2.nodes if n.kind == "structured")
    assert "re-run X-Ray" in node.evidence[0].detail
    assert any("could not be resolved" in lim for lim in graph2.limitations)
