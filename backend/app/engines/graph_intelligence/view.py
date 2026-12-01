"""Server-side filtering, capping and deterministic layout of a built graph for display.

Filters are applied in this order: node kinds, component, minimum degree, minimum centrality, search,
neighbourhood (k hops around a focus node, ignoring direction). Nodes listed in ``include_nodes`` are
always kept. When more nodes match than ``max_nodes``, the focus node and the included nodes come first,
then the highest-scoring nodes (degree or PageRank, as chosen), ties by id. The response says how many
matched nodes and edges were left out, and of which kinds.

Layouts are computed with networkx on a graph built in sorted order: ``spring`` (Fruchterman-Reingold
with a seed), ``layered`` (topological generations of the strongly-connected-component condensation, so
dependencies read left to right), and ``circular``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import networkx as nx

from app.core.errors import NotFoundError
from app.models.graph import (GraphData, GraphEdge, GraphNode, GraphView, GraphViewRequest, Neighbour, NodeDetail,
                              NodeSearchHit, ViewEdge, ViewNode)

from .common import node_ref, sorted_groups, to_nx

MAX_NEIGHBOURS = 200


@dataclass
class LoadedGraph:
    """A built graph ready for views (cached per result id by the service)."""
    data: GraphData
    g: nx.Graph
    nodes: dict[str, GraphNode]
    edges: dict[tuple[str, str], GraphEdge]
    components: list[list[str]]
    _pagerank: dict[str, float] | None = field(default=None, repr=False)

    def pagerank(self) -> dict[str, float]:
        if self._pagerank is None:
            if len(self.g) == 0:
                self._pagerank = {}
            else:
                try:
                    self._pagerank = nx.pagerank(self.g, alpha=0.85, weight=None, tol=1e-8, max_iter=500)
                except nx.PowerIterationFailedConvergence:
                    self._pagerank = {n: 0.0 for n in self.g}
        return self._pagerank

    def require(self, node: str) -> None:
        if node not in self.nodes:
            raise NotFoundError("Node not found in this graph", code="node_not_found", details={"node": node[:200]})


def load_graph(data: GraphData) -> LoadedGraph:
    g = to_nx(data)
    comps = sorted_groups(nx.weakly_connected_components(g) if data.directed else nx.connected_components(g))
    return LoadedGraph(data=data, g=g, nodes={n.id: n for n in data.nodes},
                       edges={(e.source, e.target): e for e in data.edges}, components=comps)


def _deg(g: nx.Graph, n: str) -> tuple[int, int, int]:
    if g.is_directed():
        i, o = g.in_degree(n), g.out_degree(n)  # type: ignore[attr-defined]
        return i + o, i, o
    d = g.degree(n)
    return d, d, d


def _layout(sub: nx.Graph, layout: str, seed: int) -> dict[str, tuple[float, float]]:
    nodes = sorted(sub.nodes)
    if not nodes:
        return {}
    if len(nodes) == 1:
        return {nodes[0]: (0.5, 0.5)}
    if layout == "circular":
        pos = nx.circular_layout(nodes)
    elif layout == "layered":
        d = sub if sub.is_directed() else sub.to_directed()
        c = nx.condensation(d)
        level: dict[str, int] = {}
        for gi, gen in enumerate(nx.topological_generations(c)):
            for comp in gen:
                for m in c.nodes[comp]["members"]:
                    level[m] = gi
        columns: dict[int, list[str]] = {}
        for n in nodes:
            columns.setdefault(level[n], []).append(n)
        pos = {}
        width = max(columns) or 1
        for li, members in columns.items():
            k = len(members)
            for j, n in enumerate(sorted(members)):
                pos[n] = (li / width, (j + 1) / (k + 1))
    else:
        h = nx.Graph()
        h.add_nodes_from(nodes)
        h.add_edges_from(sorted((u, v) for u, v in sub.edges if u != v))
        pos = nx.spring_layout(h, seed=seed, iterations=100)
    xs = [float(p[0]) for p in pos.values()]
    ys = [float(p[1]) for p in pos.values()]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sx, sy = (x1 - x0) or 1.0, (y1 - y0) or 1.0
    return {n: (round((float(pos[n][0]) - x0) / sx, 5) if x1 > x0 else 0.5,
                round((float(pos[n][1]) - y0) / sy, 5) if y1 > y0 else 0.5) for n in nodes}


def make_view(lg: LoadedGraph, req: GraphViewRequest) -> GraphView:
    g = lg.g
    filters: list[str] = []
    matched = set(g.nodes)
    if req.node_kinds:
        kinds = set(req.node_kinds)
        matched = {n for n in matched if g.nodes[n].get("kind") in kinds}
        filters.append(f"kinds: {', '.join(sorted(kinds))}")
    if req.component is not None:
        comp = set(lg.components[req.component]) if req.component < len(lg.components) else set()
        matched &= comp
        filters.append(f"component #{req.component + 1}")
    if req.min_degree:
        matched = {n for n in matched if _deg(g, n)[0] >= req.min_degree}
        filters.append(f"degree >= {req.min_degree}")
    n_all = max(len(g) - 1, 1)
    if req.centrality == "pagerank":
        pr = lg.pagerank()
        score = lambda n: pr.get(n, 0.0)  # noqa: E731
    else:
        score = lambda n: _deg(g, n)[0] / n_all  # noqa: E731
    if req.min_centrality is not None:
        matched = {n for n in matched if score(n) >= req.min_centrality}
        filters.append(f"{req.centrality} centrality >= {req.min_centrality:g}")
    if req.search:
        q = req.search.casefold()
        matched = {n for n in matched if q in n.casefold() or q in str(g.nodes[n].get("label", "")).casefold()}
        filters.append(f"search '{req.search}'")
    if req.focus is not None:
        lg.require(req.focus)
        und = g.to_undirected(as_view=True) if g.is_directed() else g
        near = set(nx.single_source_shortest_path_length(und, req.focus, cutoff=req.hops))
        matched = (matched & near) | {req.focus}
        filters.append(f"within {req.hops} hops of {lg.nodes[req.focus].label}")
    include = [n for n in dict.fromkeys(req.include_nodes) if n in lg.nodes]
    candidates = matched | set(include)
    first = ([req.focus] if req.focus else []) + include
    first_set = set(first)
    rest = sorted((n for n in candidates if n not in first_set), key=lambda n: (-score(n), n))
    ordered = list(dict.fromkeys(first)) + rest
    shown = ordered[:req.max_nodes]
    left = ordered[req.max_nodes:]
    shown_set = set(shown)
    sub_edges = sorted((u, v) if g.is_directed() or u <= v else (v, u) for u, v in g.subgraph(shown_set).edges)
    omitted_edges = max(len(sub_edges) - req.max_edges, 0)
    if omitted_edges:
        sub_edges = sorted(sub_edges, key=lambda e: (-(score(e[0]) + score(e[1])), e))[:req.max_edges]
        sub_edges.sort()
    sub = g.__class__()
    sub.add_nodes_from(sorted(shown_set))
    sub.add_edges_from(sub_edges)
    pos = _layout(sub, req.layout, req.seed)
    rule = ("all matching nodes shown" if not left else
            f"focus and included nodes first, then highest {req.centrality} centrality (ties by id), "
            f"up to {req.max_nodes} nodes")
    nodes = []
    for n in sorted(shown_set):
        d, i, o = _deg(g, n)
        nodes.append(ViewNode(id=n, label=str(g.nodes[n].get("label", n)), kind=str(g.nodes[n].get("kind", "")),
                              x=pos[n][0], y=pos[n][1], degree=d, in_degree=i, out_degree=o,
                              score=round(score(n), 8)))
    edges = []
    for u, v in sub_edges:
        e = lg.edges.get((u, v)) or lg.edges.get((v, u))
        edges.append(ViewEdge(source=u, target=v, kind=e.kind if e else "", weight=e.weight if e else None,
                              count=e.count if e else 1))
    return GraphView(directed=lg.data.directed, edge_semantics=lg.data.edge_semantics, layout=req.layout,
                     total_nodes=len(g), total_edges=g.number_of_edges(), matched_nodes=len(matched),
                     shown_nodes=len(shown), omitted_nodes=len(left),
                     omitted_edges=omitted_edges,
                     omitted_by_kind=dict(sorted(Counter(str(g.nodes[n].get("kind")) for n in left).items())),
                     selection_rule=rule, filters_applied=filters,
                     kinds=dict(sorted(Counter(str(k) for _, k in g.nodes(data="kind")).items())),
                     component_sizes=[len(c) for c in lg.components[:50]], nodes=nodes, edges=edges)


def node_detail(lg: LoadedGraph, node: str) -> NodeDetail:
    lg.require(node)
    g = lg.g
    if g.is_directed():
        preds = sorted(g.predecessors(node))  # type: ignore[attr-defined]
        succs = sorted(g.successors(node))  # type: ignore[attr-defined]
    else:
        preds = sorted(g.neighbors(node))
        succs = preds

    def nb(other: str, incoming: bool) -> Neighbour:
        e = lg.edges.get((other, node) if incoming else (node, other))
        if e is None:
            e = lg.edges.get((node, other) if incoming else (other, node))
        return Neighbour(node=node_ref(g, other), edge=e)  # type: ignore[arg-type]

    _, i, o = _deg(g, node)
    return NodeDetail(node=lg.nodes[node], in_degree=i, out_degree=o,
                      predecessors=[nb(x, True) for x in preds[:MAX_NEIGHBOURS]],
                      successors=[] if not g.is_directed() else [nb(x, False) for x in succs[:MAX_NEIGHBOURS]],
                      predecessors_truncated=len(preds) > MAX_NEIGHBOURS,
                      successors_truncated=g.is_directed() and len(succs) > MAX_NEIGHBOURS)


def search_nodes(lg: LoadedGraph, q: str, limit: int) -> list[NodeSearchHit]:
    g = lg.g
    needle = q.casefold().strip()
    hits = []
    for n in sorted(g.nodes):
        label = str(g.nodes[n].get("label", n))
        if needle and needle not in n.casefold() and needle not in label.casefold():
            continue
        hits.append((0 if label.casefold() == needle or n.casefold() == needle else 1, -_deg(g, n)[0], n, label))
    hits.sort()
    return [NodeSearchHit(id=n, label=label, kind=str(g.nodes[n].get("kind", "")), degree=-d)
            for _, d, n, label in hits[:limit]]
