"""Structural comparisons: findings pairing, graph relationship changes, model diffs and date metrics."""

from __future__ import annotations

from datetime import date, datetime

from app.engines.comparison.structure import date_metrics, findings_diff, graph_diff, model_diff
from app.models.graph import GraphData, GraphEdge, GraphNode
from app.models.results import EvidenceRef, Finding, FindingClass, Severity


def f(fid, cls="fact", sev="medium", ev=(("cell", "S!A1"),), text="x"):
    return Finding(id=fid, finding_class=FindingClass(cls), severity=Severity(sev), statement=text,
                   evidence=[EvidenceRef(kind=k, ref=r) for k, r in ev])


def test_findings_pair_by_id_then_unambiguous_evidence_never_by_text():
    base = [f("R-1"), f("R-2", sev="low"), f("R-old", ev=(("cell", "S!B2"),)), f("R-gone", ev=(("cell", "S!Z9"),)),
            f("R-dupA", ev=(("cell", "S!D4"),)), f("R-dupB", ev=(("cell", "S!D4"),))]
    cur = [f("R-1"), f("R-2", sev="high"), f("R-renamed", ev=(("cell", "S!B2"),)),
           f("R-new", sev="critical", ev=(("cell", "S!Q1"),), text="x"), f("R-dupC", ev=(("cell", "S!D4"),))]
    d = findings_diff(base, cur, 1)
    assert d.counts == {"new": 2, "removed": 3, "severity_changed": 1, "persisting": 2, "new_high": 1,
                        "removed_high": 0}
    pairs = {(c.baseline["id"], c.current["id"]): c.basis for c in d.persisting}
    assert pairs == {("R-1", "R-1"): "same_id", ("R-old", "R-renamed"): "same_class_and_evidence"}
    assert d.severity_changed[0].change == "severity_raised"
    # Same wording but other evidence is not a match; two baseline findings on D4 make D4 ambiguous.
    assert {c.current["id"] for c in d.new} == {"R-new", "R-dupC"}
    assert {c.baseline["id"] for c in d.removed} == {"R-gone", "R-dupA", "R-dupB"}


def _g(edges, directed=True, semantics="u -> v", meaning="strength", complete=True):
    nodes = sorted({x for e in edges for x in e[:2]})
    return GraphData(source_kind="table", directed=directed, edge_semantics=semantics, weight_meaning=meaning,
                     nodes=[GraphNode(id=n, label=n, kind="entity") for n in nodes],
                     edges=[GraphEdge(source=s, target=t, kind=k, weight=w) for s, t, k, w in edges],
                     complete=complete)


def test_graph_diff_lists_added_removed_and_changed_relationships():
    a = _g([("A", "B", "uses", 1.0), ("B", "C", "uses", 1.0), ("C", "D", "feeds", 2.0)])
    b = _g([("A", "B", "uses", 1.0), ("B", "C", "uses", 3.0), ("C", "E", "feeds", 2.0)])
    d = graph_diff(a, b)
    assert d.comparable and d.counts == {"nodes_added": 1, "nodes_removed": 1, "edges_added": 1, "edges_removed": 1,
                                         "edges_changed": 1}
    ch = {(e.source, e.target): e for e in d.edges}
    assert ch[("C", "E")].change == "added" and ch[("C", "D")].change == "removed"
    assert (ch[("B", "C")].weight_before, ch[("B", "C")].weight_after) == (1.0, 3.0)
    assert d.nodes_added == ["E"] and d.nodes_removed == ["D"]


def test_graph_diff_refuses_graphs_with_different_meaning_and_flags_weights():
    a = _g([("A", "B", "uses", 1.0)])
    assert not graph_diff(a, _g([("A", "B", "uses", 1.0)], directed=False)).comparable
    d = graph_diff(a, _g([("A", "B", "uses", 1.0)], semantics="a -> b: process"))
    assert not d.comparable and "mean different things" in d.reason and not d.edges
    w = graph_diff(a, _g([("A", "B", "uses", 1.0)], meaning="distance"))
    assert w.comparable and "must not be read as stronger or weaker" in w.reason


def test_model_diff_matches_list_items_by_name_and_refuses_other_families():
    a = {"name": "M", "version": 1, "variables": [{"name": "x", "upper": 6}, {"name": "y", "upper": 10}],
         "constraints": [{"name": "cap", "sense": "le", "rhs": 10}], "objectives": [{"name": "p", "sense": "maximize"}]}
    b = {"name": "M2", "version": 4, "variables": [{"name": "y", "upper": 10}, {"name": "x", "upper": 8}],
         "constraints": [{"name": "cap", "sense": "le", "rhs": 12}, {"name": "min_y", "sense": "ge", "rhs": 1}],
         "objectives": [{"name": "p", "sense": "maximize"}]}
    d = model_diff("optimization", a, "optimization", b)
    got = {(c.path, c.change) for c in d.changes}
    assert got == {("variables[x].upper", "changed"), ("constraints[cap].rhs", "changed"),
                   ("constraints[min_y]", "added")}  # reordering, name and version are not differences
    assert d.sections == {"variables": 1, "constraints": 2}
    other = model_diff("optimization", a, "scheduling", b)
    assert not other.comparable and "different problems" in other.reason


def test_date_metrics_earliest_latest_span():
    m = {x.key: x.value for x in date_metrics("Start", "Start", [date(2026, 1, 1), None, datetime(2026, 1, 11, 12)])}
    assert m == {"Start.earliest": "2026-01-01T00:00:00", "Start.latest": "2026-01-11T12:00:00",
                 "Start.span_days": 10.5}
    assert date_metrics("x", "x", [None, "text"]) == []
