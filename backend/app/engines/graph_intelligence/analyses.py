"""Graph analyses on a built graph: structure summary, components, paths, centrality, cycles,
communities, dependency chains and the longest chain.

Exact methods are used up to stated size limits. Above them, betweenness is estimated from a seeded
sample of source nodes (basis ``estimated``) and closeness is not computed (``None``, with a limitation);
nothing is ever filled in with 0.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Callable

import networkx as nx

from app.models.graph import (CentralityMeasure, CentralityParams, CentralityResult, CommunitiesParams,
                              CommunitiesResult, ComponentsResult, CycleItem, CyclesParams, CyclesResult,
                              DependencyParams, DependencyResult, DepthLevel, FoundPath, GraphData, GraphNode,
                              LongestChainParams, LongestChainResult, NodeGroup, PathsParams, PathsResult, PathStep,
                              RankedNode)
from app.models.results import Direction, FindingClass, Metric, MetricBasis, ResultStatus, Severity

from .common import (AnalysisOutput, FindingList, distance_of, evidence_ref, listing, metric, node_evidence, node_ref,
                     sorted_groups, to_nx)

EXACT_BETWEENNESS_LIMIT = 2000
BETWEENNESS_SAMPLE = 500
EXACT_CLOSENESS_LIMIT = 2000
SCORES_LIMIT = 5000
MEMBERSHIP_LIMIT = 20_000
GROUP_LIST = 500
GROUPS_LISTED = 200
CancelCheck = Callable[[], None] | None


def _group(g: nx.Graph, i: int, members: list[str]) -> NodeGroup:
    return NodeGroup(index=i, size=len(members), nodes=[node_ref(g, n) for n in members[:GROUP_LIST]],
                     truncated=len(members) > GROUP_LIST)


def _index(graph: GraphData) -> dict[str, GraphNode]:
    return {n.id: n for n in graph.nodes}


def _cyclic_components(g: nx.DiGraph) -> list[list[str]]:
    comps = [c for c in nx.strongly_connected_components(g) if len(c) > 1 or g.has_edge(next(iter(c)), next(iter(c)))]
    return sorted_groups(comps)


# ---------------------------------------------------------------- build summary
def build_summary(graph: GraphData, findings: FindingList) -> tuple[list[Metric], list[str]]:
    """Structure metrics of a built graph, plus cycle findings. Returns (metrics, summary parts)."""
    g = to_nx(graph)
    n, m = g.number_of_nodes(), g.number_of_edges()
    weak = list(nx.weakly_connected_components(g) if graph.directed else nx.connected_components(g))
    largest = max((len(c) for c in weak), default=0)
    loops = nx.number_of_selfloops(g)
    metrics = [
        metric("graph.node_count", "Nodes", n, MetricBasis.measured),
        metric("graph.edge_count", "Edges", m, MetricBasis.measured),
        metric("graph.density", "Density", nx.density(g) if n > 1 else None,
               note="Edges divided by the possible edges (directed: n(n-1))"),
        metric("graph.weak_component_count", "Weakly connected components" if graph.directed else "Connected components",
               len(weak)),
        metric("graph.largest_component_size", "Largest component (nodes)", largest if n else None),
        metric("graph.self_loop_count", "Self-loops", loops),
    ]
    kinds = Counter(d.get("kind") for _, d in g.nodes(data=True))
    for k, c in sorted(kinds.items()):
        metrics.append(metric(f"graph.nodes.{k}", f"Nodes of kind {k}", c, MetricBasis.measured, group="node kinds"))
    parts = [f"{n} nodes, {m} edges"]
    if graph.directed:
        cyclic = _cyclic_components(g)  # type: ignore[arg-type]
        metrics.append(metric("graph.strong_component_count", "Strongly connected components",
                              nx.number_strongly_connected_components(g)))
        metrics.append(metric("graph.cyclic_component_count", "Components containing cycles", len(cyclic)))
        metrics.append(metric("graph.is_dag", "Acyclic (DAG)", not cyclic))
        idx = _index(graph)
        sheet_level = graph.source_kind == "workbook" and graph.stats.get("granularity") == "sheet"
        cell_level = graph.source_kind == "workbook" and not sheet_level
        for comp in cyclic[:50]:
            labels = [idx[x].label for x in comp]
            if cell_level:
                stmt = (f"Circular reference (static references): {len(comp)} nodes depend on each other: "
                        f"{listing(labels)}.")
                sev = Severity.high
            elif sheet_level:
                stmt = (f"Sheets {listing(labels)} reference each other in a loop. This is a sheet-level loop, not "
                        "necessarily a circular reference between cells.")
                sev = Severity.low
            else:
                stmt = f"{len(comp)} nodes form a cycle (strongly connected component): {listing(labels)}."
                sev = Severity.medium if graph.source_kind == "table" else Severity.low
            findings.add(FindingClass.calculation, sev, stmt, node_evidence(idx, comp), tag="cycle")
        if len(cyclic) > 50:
            findings.add(FindingClass.limitation, Severity.info,
                         f"{len(cyclic) - 50} further cyclic components were not listed.", tag="cycle_cap")
        parts.append(f"{len(cyclic)} cyclic components" if cyclic else "acyclic")
    parts.append(f"{len(weak)} components")
    if not graph.complete:
        for lim in graph.limitations[:20]:
            findings.add(FindingClass.limitation, Severity.info, lim, tag="partial")
    return metrics, parts


# ---------------------------------------------------------------- components
def analyze_components(graph: GraphData) -> AnalysisOutput:
    g = to_nx(graph)
    weak = sorted_groups(nx.weakly_connected_components(g) if graph.directed else nx.connected_components(g))
    strong_all = sorted_groups(nx.strongly_connected_components(g)) if graph.directed else None
    strong_nt = [c for c in (strong_all or []) if len(c) > 1]
    isolated = sum(1 for x in g.nodes if g.degree(x) == 0)
    res = ComponentsResult(directed=graph.directed, weak=[_group(g, i, c) for i, c in enumerate(weak[:GROUPS_LISTED])],
                           weak_count=len(weak),
                           strong_nontrivial=[_group(g, i, c) for i, c in enumerate(strong_nt[:GROUPS_LISTED])],
                           strong_count=len(strong_all) if strong_all is not None else None, isolated_count=isolated)
    n = g.number_of_nodes()
    largest = len(weak[0]) if weak else None
    f = FindingList("graph.components")
    if weak:
        f.add(FindingClass.calculation, Severity.info,
              f"The graph has {len(weak)} {'weakly ' if graph.directed else ''}connected components; the largest has "
              f"{largest} of {n} nodes ({100 * (largest or 0) / max(n, 1):.1f}%).",
              node_evidence(_index(graph), weak[0][:20]), tag="weak")
    if isolated:
        f.add(FindingClass.fact, Severity.low, f"{isolated} nodes have no edges at all.", tag="isolated")
    if strong_nt:
        f.add(FindingClass.calculation, Severity.info,
              f"{len(strong_nt)} strongly connected components have more than one node (nodes that can all reach "
              f"each other); the largest has {len(strong_nt[0])} nodes.",
              node_evidence(_index(graph), strong_nt[0][:20]), tag="strong")
    metrics = [metric("graph.weak_component_count", "Weakly connected components", len(weak)),
               metric("graph.strong_component_count", "Strongly connected components",
                      len(strong_all) if strong_all is not None else None,
                      note=None if graph.directed else "Not applicable to an undirected graph"),
               metric("graph.largest_component_size", "Largest component (nodes)", largest),
               metric("graph.isolated_node_count", "Isolated nodes", isolated)]
    return AnalysisOutput("components", "Connected components", ResultStatus.completed,
                          f"{len(weak)} components, largest {largest}", res, metrics, f.done())


# ---------------------------------------------------------------- paths
def _distance_graph(graph: GraphData, g: nx.Graph, undirected: bool) -> tuple[nx.Graph, int]:
    """Graph whose edge attribute 'dist' is the path length; undirected merge keeps the shorter edge."""
    h: nx.Graph = nx.Graph() if undirected else g.__class__()
    h.add_nodes_from(g.nodes(data=True))
    invalid = 0
    for u, v, d in g.edges(data=True):
        dist = distance_of(d.get("weight"), graph.weight_meaning)
        if dist is None:
            invalid += 1
            continue
        if h.has_edge(u, v):
            if dist < h[u][v]["dist"]:
                h[u][v].update(d, dist=dist)
        else:
            h.add_edge(u, v, **d, dist=dist)
    return h, invalid


def _edge_record(graph: GraphData) -> dict[tuple[str, str], object]:
    rec: dict[tuple[str, str], object] = {}
    for e in graph.edges:
        rec[(e.source, e.target)] = e
        if not graph.directed:
            rec[(e.target, e.source)] = e
    return rec


def _found(graph: GraphData, g: nx.Graph, path: list[str], rec: dict, undirected_view: bool) -> FoundPath:
    steps = []
    total: float | None = 0.0
    for u, v in itertools.pairwise(path):
        e = rec.get((u, v)) or (rec.get((v, u)) if undirected_view else None)
        w = getattr(e, "weight", None)
        dist = distance_of(w, graph.weight_meaning)
        total = None if total is None or dist is None else total + dist
        steps.append(PathStep(source=u, target=v, kind=getattr(e, "kind", "?"), weight=w, distance=dist,
                              evidence=list(getattr(e, "evidence", []))[:3]))
    return FoundPath(nodes=[node_ref(g, x) for x in path], steps=steps, hops=len(path) - 1, distance=total)


def analyze_paths(graph: GraphData, p: PathsParams, cancel_check: CancelCheck = None) -> AnalysisOutput:
    g = to_nx(graph)
    undirected = p.ignore_direction or not graph.directed
    rec = _edge_record(graph)
    src, tgt = node_ref(g, p.source), node_ref(g, p.target)
    f = FindingList("graph.paths")
    title = f"{p.mode.replace('_', ' ').capitalize()} path: {src.label} -> {tgt.label}"[:300]
    dir_text = "ignoring direction" if undirected and graph.directed else ("following edge direction"
                                                                            if graph.directed else "undirected")
    status = ResultStatus.completed
    explanation: str | None = None
    paths: list[FoundPath] = []
    truncated = False
    count: int | None = None
    if p.mode == "weighted":
        if graph.weight_meaning == "none":
            return _not_computable("paths", title, "This graph has no edge weights; use the shortest (fewest hops) "
                                   "mode.", PathsResult(source=src, target=tgt, mode=p.mode,
                                                        ignore_direction=p.ignore_direction, paths=[], truncated=False,
                                                        explanation="No weights"))
        h, invalid = _distance_graph(graph, g, undirected)
        if invalid:
            why = ("negative weights" if graph.weight_meaning == "distance" else "zero or negative strengths")
            return _not_computable("paths", title, f"{invalid} edges have {why}, so a weighted shortest path is not "
                                   "defined (Dijkstra needs non-negative distances).",
                                   PathsResult(source=src, target=tgt, mode=p.mode, ignore_direction=p.ignore_direction,
                                               paths=[], truncated=False, explanation="Invalid weights"))
        try:
            path = nx.dijkstra_path(h, p.source, p.target, weight="dist")
            paths = [_found(graph, g, path, rec, undirected)]
        except nx.NetworkXNoPath:
            pass
        method = ("Dijkstra on distance = weight" if graph.weight_meaning == "distance"
                  else "Dijkstra on distance = 1 / strength")
    else:
        h = g.to_undirected(as_view=False) if undirected and graph.directed else g
        if p.mode == "shortest":
            try:
                gen = nx.all_shortest_paths(h, p.source, p.target)
                found = list(itertools.islice(gen, 1001))
                count = min(len(found), 1000)
                found = sorted(found)
                truncated = len(found) > p.max_paths
                paths = [_found(graph, g, x, rec, undirected) for x in found[:p.max_paths]]
            except nx.NetworkXNoPath:
                pass
            method = "Breadth-first search (fewest hops); every shortest path listed up to max_paths"
        else:
            gen = nx.all_simple_paths(h, p.source, p.target, cutoff=p.max_hops)
            found = []
            for x in gen:
                if cancel_check is not None and len(found) % 200 == 0:
                    cancel_check()
                found.append(x)
                if len(found) > p.max_paths:
                    break
            truncated = len(found) > p.max_paths
            found = sorted(found[:p.max_paths], key=lambda x: (len(x), x))
            paths = [_found(graph, g, x, rec, undirected) for x in found]
            method = f"All simple paths of at most {p.max_hops} hops"
    if paths:
        best = paths[0]
        explanation = f"{method}, {dir_text}. Best path: {best.hops} hops" + (
            f", distance {best.distance:g}" if best.distance is not None and p.mode == "weighted" else "") + "."
        f.add(FindingClass.calculation, Severity.info,
              f"{'Path' if len(paths) == 1 else str(len(paths)) + (' or more' if truncated else '') + ' paths'} from "
              f"{src.label} to {tgt.label} ({dir_text}); the first has {best.hops} hops: "
              f"{' -> '.join(n.label for n in best.nodes[:30])}.",
              node_evidence(_index(graph), [n.id for n in best.nodes]), tag="path")
    else:
        explanation = f"{method}, {dir_text}. No path exists" + (
            f" within {p.max_hops} hops." if p.mode == "all_simple" else ".")
        f.add(FindingClass.calculation, Severity.info, f"No path from {src.label} to {tgt.label} ({dir_text}).",
              tag="nopath")
    if truncated:
        f.add(FindingClass.limitation, Severity.info, f"More than {p.max_paths} paths exist; only {p.max_paths} are "
              "listed.", tag="truncated")
    res = PathsResult(source=src, target=tgt, mode=p.mode, ignore_direction=p.ignore_direction, paths=paths,
                      truncated=truncated, shortest_path_count=count, explanation=explanation)
    best = paths[0] if paths else None
    metrics = [metric("graph.path_hops", "Path length (hops)", best.hops if best else None,
                      direction=Direction.lower_is_better, note=None if best else "No path"),
               metric("graph.path_count", "Paths listed", len(paths))]
    if p.mode == "weighted":
        metrics.append(metric("graph.path_distance", "Path distance", best.distance if best else None,
                              direction=Direction.lower_is_better))
    return AnalysisOutput("paths", title, status, explanation, res, metrics, f.done(), status_explanation=None)


def _not_computable(kind: str, title: str, why: str, result: object) -> AnalysisOutput:
    f = FindingList(f"graph.{kind}")
    f.add(FindingClass.limitation, Severity.info, why, tag="nc")
    return AnalysisOutput(kind, title, ResultStatus.not_computable, why, result, [], f.done(), status_explanation=why)


# ---------------------------------------------------------------- centrality
def analyze_centrality(graph: GraphData, p: CentralityParams, cancel_check: CancelCheck = None) -> AnalysisOutput:
    g = to_nx(graph)
    n = g.number_of_nodes()
    f = FindingList("graph.centrality")
    weighted = p.use_weights and graph.weight_meaning != "none"
    dist_attr: str | None = None
    work = g
    if weighted:
        work, invalid = _distance_graph(graph, g, not graph.directed)
        if invalid:
            f.add(FindingClass.limitation, Severity.low, f"{invalid} edges with invalid weights were left out of the "
                  "distance-based measures (betweenness, closeness).", tag="invalid")
        dist_attr = "dist"
    measures: list[CentralityMeasure] = []
    values: dict[str, dict[str, float] | None] = {}

    def add(name: str, vals: dict[str, float] | None, basis: str, method: str, note: str | None = None) -> None:
        values[name] = vals
        top: list[RankedNode] = []
        if vals is not None:
            ranked = sorted(vals.items(), key=lambda kv: (-kv[1], kv[0]))[:p.top_n]
            top = [RankedNode(rank=i + 1, value=round(v, 10), **node_ref(g, k).model_dump()) for i, (k, v) in
                   enumerate(ranked)]
        measures.append(CentralityMeasure(measure=name, computed=vals is not None, basis=basis, method=method,  # type: ignore[arg-type]
                                          top=top, note=note))

    add("degree", nx.degree_centrality(g) if n > 1 else {k: 0.0 for k in g}, "calculated",
        "Degree centrality: degree / (n - 1)" + (" (in + out)" if graph.directed else ""))
    if graph.directed:
        add("in_degree", nx.in_degree_centrality(g) if n > 1 else {k: 0.0 for k in g}, "calculated",
            "In-degree / (n - 1)")
        add("out_degree", nx.out_degree_centrality(g) if n > 1 else {k: 0.0 for k in g}, "calculated",
            "Out-degree / (n - 1)")
    if cancel_check is not None:
        cancel_check()
    if n <= EXACT_BETWEENNESS_LIMIT:
        add("betweenness", nx.betweenness_centrality(work, weight=dist_attr, normalized=True), "calculated",
            "Exact betweenness (Brandes), normalised" + (", distances from weights" if weighted else ""))
    else:
        k = min(BETWEENNESS_SAMPLE, n)
        add("betweenness", nx.betweenness_centrality(work, k=k, seed=p.seed, weight=dist_attr, normalized=True),
            "estimated", f"Betweenness estimated from {k} sampled source nodes (seed {p.seed})",
            "Estimate: sampled because the graph has more than "
            f"{EXACT_BETWEENNESS_LIMIT} nodes")
        f.add(FindingClass.limitation, Severity.info, f"Betweenness is an estimate from {k} of {n} source nodes "
              f"(seed {p.seed}).", tag="sampled")
    if cancel_check is not None:
        cancel_check()
    if n <= EXACT_CLOSENESS_LIMIT:
        add("closeness", nx.closeness_centrality(work, distance=dist_attr), "calculated",
            "Closeness (Wasserman-Faust for disconnected graphs)" + (
                "; directed graphs use incoming distances" if graph.directed else ""))
    else:
        add("closeness", None, "calculated", "Not computed",
            f"Not computed: the graph has more than {EXACT_CLOSENESS_LIMIT} nodes")
        f.add(FindingClass.limitation, Severity.info, f"Closeness was not computed (more than "
              f"{EXACT_CLOSENESS_LIMIT} nodes).", tag="closeness")
    pr_weight = "weight" if weighted and graph.weight_meaning == "strength" else None
    if pr_weight is not None and any((d.get("weight") or 0) < 0 for _, _, d in g.edges(data=True)):
        pr_weight = None
    try:
        pr = nx.pagerank(g, alpha=0.85, weight=pr_weight, tol=1e-10, max_iter=1000) if n else {}
        add("pagerank", pr, "calculated", "PageRank, damping 0.85" + (", strength-weighted" if pr_weight else ""))
    except nx.PowerIterationFailedConvergence:
        add("pagerank", None, "calculated", "PageRank did not converge", "Did not converge in 1000 iterations")
    idx = _index(graph)
    for name in ("betweenness", "pagerank"):
        m = next(x for x in measures if x.measure == name)
        if m.top:
            t = m.top[0]
            f.add(FindingClass.calculation if m.basis == "calculated" else FindingClass.inference, Severity.info,
                  f"Highest {name}: {t.label} ({t.value:.4g})." + (
                      " It lies on the most shortest paths between other nodes." if name == "betweenness" else ""),
                  node_evidence(idx, [x.id for x in m.top[:5]]), tag=name)
    scores = None
    if n <= SCORES_LIMIT:
        scores = {k: {name: (round(v[k], 10) if v is not None else None) for name, v in values.items()} for k in g}
    res = CentralityResult(node_count=n, use_weights=weighted, measures=measures, scores=scores)
    metrics = []
    for m in measures:
        basis = MetricBasis.estimated if m.basis == "estimated" else MetricBasis.calculated
        metrics.append(metric(f"graph.max_{m.measure}_centrality", f"Highest {m.measure.replace('_', ' ')} centrality",
                              m.top[0].value if m.top else None, basis, note=m.note))
        metrics.append(metric(f"graph.top_{m.measure}_node", f"Top node by {m.measure.replace('_', ' ')}",
                              m.top[0].label if m.top else None, basis))
    return AnalysisOutput("centrality", "Centrality ranking", ResultStatus.completed,
                          f"{len(measures)} measures on {n} nodes", res, metrics, f.done(),
                          seed=p.seed if n > EXACT_BETWEENNESS_LIMIT else None)


# ---------------------------------------------------------------- cycles
def analyze_cycles(graph: GraphData, p: CyclesParams, cancel_check: CancelCheck = None) -> AnalysisOutput:
    g = to_nx(graph)
    loops = nx.number_of_selfloops(g)
    found: list[list[str]] = []
    for c in nx.simple_cycles(g, length_bound=p.max_length):
        if cancel_check is not None and len(found) % 200 == 0:
            cancel_check()
        found.append(c)
        if len(found) > p.max_cycles:
            break
    truncated = len(found) > p.max_cycles
    rotated = []
    for c in found[:p.max_cycles]:
        k = c.index(min(c))
        rotated.append(c[k:] + c[:k])
    rotated.sort(key=lambda c: (len(c), c))
    cyclic = len(_cyclic_components(g)) if graph.directed else None  # type: ignore[arg-type]
    method = ("Simple cycles (Johnson's algorithm" if graph.directed else "Simple cycles (undirected") + (
        f", at most {p.max_length} nodes)" if p.max_length else ")")
    res = CyclesResult(directed=graph.directed, cycles=[CycleItem(nodes=[node_ref(g, x) for x in c], length=len(c))
                                                         for c in rotated],
                       truncated=truncated, cyclic_component_count=cyclic, self_loop_count=loops, method=method)
    f = FindingList("graph.cycles")
    idx = _index(graph)
    cell_level = graph.source_kind == "workbook" and graph.stats.get("granularity") == "cell"
    for c in rotated[:50]:
        labels = [idx[x].label for x in c]
        what = "Circular reference (static)" if cell_level else "Cycle"
        f.add(FindingClass.calculation, Severity.high if cell_level else Severity.low,
              f"{what} of {len(c)} nodes: {' -> '.join(labels[:30])} -> {labels[0]}.", node_evidence(idx, c),
              tag="cycle")
    if not rotated:
        f.add(FindingClass.calculation, Severity.info,
              "No cycles found" + (f" of at most {p.max_length} nodes." if p.max_length else "."), tag="none")
    if truncated:
        f.add(FindingClass.limitation, Severity.info, f"More than {p.max_cycles} cycles exist; the count is a lower "
              "bound and only the first cycles found are listed.", tag="truncated")
    metrics = [metric("graph.cycle_count", "Cycles", None if truncated else len(rotated),
                      note=f"More than {p.max_cycles}" if truncated else (
                          f"Cycles of at most {p.max_length} nodes" if p.max_length else None)),
               metric("graph.cycles_listed", "Cycles listed", len(rotated)),
               metric("graph.self_loop_count", "Self-loops", loops)]
    if cyclic is not None:
        metrics.append(metric("graph.cyclic_component_count", "Components containing cycles", cyclic))
    return AnalysisOutput("cycles", "Cycles", ResultStatus.completed,
                          f"{len(rotated)}{'+' if truncated else ''} cycles", res, metrics, f.done())


# ---------------------------------------------------------------- communities
def analyze_communities(graph: GraphData, p: CommunitiesParams) -> AnalysisOutput:
    g = to_nx(graph)
    weighted = p.use_weights and graph.weight_meaning == "strength"
    u = nx.Graph()
    u.add_nodes_from(sorted(g.nodes))
    for a, b, d in sorted(g.edges(data=True), key=lambda e: (e[0], e[1])):
        if a == b:
            continue
        w = (d.get("weight") or 0.0) if weighted else 1.0
        if w <= 0:
            continue
        if u.has_edge(a, b):
            u[a][b]["w"] += w
        else:
            u.add_edge(a, b, w=w)
    if u.number_of_edges() == 0:
        comms = [[x] for x in sorted(u.nodes)]
        modularity = None
    else:
        raw = nx.community.louvain_communities(u, weight="w", resolution=p.resolution, seed=p.seed)
        comms = sorted_groups(raw)
        modularity = nx.community.modularity(u, [set(c) for c in comms], weight="w", resolution=p.resolution)
    method = (f"Louvain (seed {p.seed}, resolution {p.resolution:g}) on the undirected projection"
              + (", strength-weighted" if weighted else ", unweighted"))
    membership = {x: i for i, c in enumerate(comms) for x in c} if len(u) <= MEMBERSHIP_LIMIT else None
    res = CommunitiesResult(communities=[_group(g, i, c) for i, c in enumerate(comms[:GROUPS_LISTED])],
                            community_count=len(comms), modularity=modularity, method=method, membership=membership)
    f = FindingList("graph.communities")
    if comms:
        f.add(FindingClass.calculation, Severity.info,
              f"{len(comms)} communities ({method}); the largest has {len(comms[0])} nodes"
              + (f"; modularity {modularity:.3f}." if modularity is not None else "; modularity undefined (no edges)."),
              node_evidence(_index(graph), comms[0][:20]), tag="communities")
    f.add(FindingClass.limitation, Severity.info, "Community detection is a heuristic partition: another seed or "
          "resolution can give a different, equally valid grouping.", tag="heuristic")
    metrics = [metric("graph.community_count", "Communities", len(comms)),
               metric("graph.modularity", "Modularity", modularity, direction=Direction.higher_is_better)]
    return AnalysisOutput("communities", "Communities", ResultStatus.completed, f"{len(comms)} communities", res,
                          metrics, f.done(), seed=p.seed, quality="heuristic")


# ---------------------------------------------------------------- dependency chains
def _levels(g: nx.DiGraph, start: str, max_depth: int | None) -> list[list[str]]:
    out = []
    for i, layer in enumerate(nx.bfs_layers(g, [start])):
        if i == 0:
            continue
        if max_depth is not None and i > max_depth:
            break
        out.append(sorted(layer))
    return out


def analyze_dependency(graph: GraphData, p: DependencyParams) -> AnalysisOutput:
    g = to_nx(graph)
    ref = node_ref(g, p.node)
    title = f"Dependency chain of {ref.label}"[:300]
    if not graph.directed:
        return _not_computable("dependency", title, "Dependency chains need a directed graph; in an undirected graph "
                               "use components or paths instead.",
                               DependencyResult(node=ref, edge_semantics=graph.edge_semantics, upstream=[],
                                                upstream_count=0, downstream=[], downstream_count=0,
                                                downstream_by_kind={}, upstream_by_kind={}, max_depth=p.max_depth))
    down = _levels(g, p.node, p.max_depth)  # type: ignore[arg-type]
    up = _levels(g.reverse(copy=False), p.node, p.max_depth)  # type: ignore[attr-defined]

    def lv(levels: list[list[str]]) -> list[DepthLevel]:
        return [DepthLevel(depth=i + 1, nodes=[node_ref(g, x) for x in layer[:GROUP_LIST]], count=len(layer))
                for i, layer in enumerate(levels)]

    def by_kind(levels: list[list[str]]) -> dict[str, int]:
        return dict(sorted(Counter(g.nodes[x].get("kind") for layer in levels for x in layer).items()))

    nd, nu = sum(map(len, down)), sum(map(len, up))
    res = DependencyResult(node=ref, edge_semantics=graph.edge_semantics, upstream=lv(up), upstream_count=nu,
                           downstream=lv(down), downstream_count=nd, downstream_by_kind=by_kind(down),
                           upstream_by_kind=by_kind(up), max_depth=p.max_depth)
    f = FindingList("graph.dependency")
    idx = _index(graph)
    kinds = ", ".join(f"{v} {k}" for k, v in res.downstream_by_kind.items())
    lim = f" within {p.max_depth} steps" if p.max_depth else ""
    f.add(FindingClass.calculation, Severity.info,
          f"Impact of {ref.label}: {nd} nodes are downstream{lim}" + (f" ({kinds})" if kinds else "")
          + f", over {len(down)} levels.", node_evidence(idx, [p.node] + [x for layer in down for x in layer][:40]),
          tag="impact")
    f.add(FindingClass.calculation, Severity.info,
          f"{ref.label} has {nu} upstream nodes{lim} (what it depends on), over {len(up)} levels.",
          node_evidence(idx, [p.node] + [x for layer in up for x in layer][:40]), tag="upstream")
    metrics = [metric("graph.impact_size", "Downstream nodes (impact)", nd),
               metric("graph.dependency_size", "Upstream nodes", nu),
               metric("graph.impact_depth", "Downstream levels", len(down)),
               metric("graph.dependency_depth", "Upstream levels", len(up))]
    return AnalysisOutput("dependency", title, ResultStatus.completed, f"{nd} downstream, {nu} upstream", res, metrics,
                          f.done())


def analyze_longest_chain(graph: GraphData, p: LongestChainParams) -> AnalysisOutput:
    g = to_nx(graph)
    title = "Longest dependency chain"
    empty = LongestChainResult(is_dag=False, on_condensation=False, chain=[], length=0, distance=None)
    if not graph.directed:
        return _not_computable("longest_chain", title, "The longest chain needs a directed graph.", empty)
    weighted = p.use_weights and graph.weight_meaning != "none"
    if weighted:
        h, invalid = _distance_graph(graph, g, False)
        if invalid:
            return _not_computable("longest_chain", title, f"{invalid} edges have invalid weights.", empty)
        g = h
    f = FindingList("graph.chain")
    idx = _index(graph)
    if nx.is_directed_acyclic_graph(g):
        chain = nx.dag_longest_path(g, weight="dist" if weighted else "__none__", default_weight=1) if len(g) else []
        dist = nx.dag_longest_path_length(g, weight="dist", default_weight=1) if weighted and chain else None
        res = LongestChainResult(is_dag=True, on_condensation=False, chain=[node_ref(g, x) for x in chain],
                                 length=max(len(chain) - 1, 0), distance=float(dist) if dist is not None else None)
        f.add(FindingClass.calculation, Severity.info,
              f"The longest dependency chain has {res.length} steps: "
              f"{' -> '.join(n.label for n in res.chain[:30])}{' ...' if len(res.chain) > 30 else ''}.",
              node_evidence(idx, chain), tag="chain")
        metrics = [metric("graph.longest_chain_length", "Longest chain (steps)", res.length),
                   metric("graph.is_dag", "Acyclic (DAG)", True)]
        if weighted:
            metrics.append(metric("graph.longest_chain_distance", "Longest chain distance", res.distance))
        return AnalysisOutput("longest_chain", title, ResultStatus.completed, f"{res.length} steps", res, metrics,
                              f.done())
    c = nx.condensation(g)
    members = {i: sorted(c.nodes[i]["members"]) for i in c.nodes}
    # Relabel deterministically by smallest member, then take the longest path of the DAG of components.
    order = sorted(c.nodes, key=lambda i: members[i][0])
    d = nx.DiGraph()
    d.add_nodes_from(members[i][0] for i in order)
    d.add_edges_from(sorted((members[a][0], members[b][0]) for a, b in c.edges))
    rep = {members[i][0]: members[i] for i in c.nodes}
    path = nx.dag_longest_path(d)
    groups = [[node_ref(g, x) for x in rep[r][:50]] for r in path]
    res = LongestChainResult(is_dag=False, on_condensation=True, chain=[node_ref(g, r) for r in path], groups=groups,
                             length=max(len(path) - 1, 0), distance=None)
    f.add(FindingClass.calculation, Severity.info,
          f"The graph has cycles, so the longest chain is measured between strongly connected components (each "
          f"cycle counts as one step): {res.length} steps.", node_evidence(idx, path), tag="condensed")
    metrics = [metric("graph.longest_chain_length", "Longest chain (steps)", None, note="Graph has cycles"),
               metric("graph.longest_condensed_chain_length", "Longest chain between components (steps)", res.length),
               metric("graph.is_dag", "Acyclic (DAG)", False)]
    return AnalysisOutput("longest_chain", title, ResultStatus.completed, f"{res.length} steps (condensed)", res,
                          metrics, f.done())


def run_analysis(graph: GraphData, params, cancel_check: CancelCheck = None) -> AnalysisOutput:  # type: ignore[no-untyped-def]
    a = params.analysis
    if a == "components":
        return analyze_components(graph)
    if a == "paths":
        return analyze_paths(graph, params, cancel_check)
    if a == "centrality":
        return analyze_centrality(graph, params, cancel_check)
    if a == "cycles":
        return analyze_cycles(graph, params, cancel_check)
    if a == "communities":
        return analyze_communities(graph, params)
    if a == "dependency":
        return analyze_dependency(graph, params)
    return analyze_longest_chain(graph, params)


__all__ = ["build_summary", "run_analysis", "evidence_ref"]
