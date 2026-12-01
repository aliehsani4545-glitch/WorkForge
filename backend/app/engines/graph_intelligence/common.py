"""Shared pieces of the graph engine: graph accumulation, networkx conversion, result helpers.

Determinism: networkx algorithms (BFS order, Louvain, spring layout, sampling) depend on node and edge
insertion order, even with a fixed seed. ``to_nx`` therefore always inserts nodes and edges in sorted
order, so the same payload always gives the same graph object.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import networkx as nx

from app.models.graph import GraphData, GraphEdge, GraphEvidence, GraphNode, NodeRef
from app.models.results import (Direction, EvidenceRef, Finding, FindingClass, Metric, MetricBasis, ResultStatus,
                                Severity)

ENGINE = "graph_intelligence"
ENGINE_VERSION = "1.0"
MAX_EVIDENCE = 10
MAX_FINDING_EVIDENCE = 50
MAX_FINDINGS = 300
CancelCheck = Callable[[], None] | None


class GraphTooLarge(Exception):
    """Raised by the accumulator when the node cap is reached."""


@dataclass
class _NodeAcc:
    label: str
    kind: str
    attrs: dict[str, Any]
    evidence: list[GraphEvidence] = field(default_factory=list)
    total: int = 0


@dataclass
class _EdgeAcc:
    kind: str
    weight: float | None
    count: int
    attrs: dict[str, Any]
    evidence: list[GraphEvidence] = field(default_factory=list)
    total: int = 0
    weights: list[float] = field(default_factory=list)


class GraphAccumulator:
    """Collects nodes and edges (merging repeats) and emits a :class:`GraphData`."""

    def __init__(self, directed: bool, max_nodes: int) -> None:
        self.directed = directed
        self.max_nodes = max_nodes
        self.nodes: dict[str, _NodeAcc] = {}
        self.edges: dict[tuple[str, str], _EdgeAcc] = {}

    def has_node(self, node_id: str) -> bool:
        return node_id in self.nodes

    def node(self, node_id: str, label: str, kind: str, attrs: dict[str, Any] | None = None,
             evidence: GraphEvidence | None = None) -> None:
        acc = self.nodes.get(node_id)
        if acc is None:
            if len(self.nodes) >= self.max_nodes:
                raise GraphTooLarge()
            acc = self.nodes[node_id] = _NodeAcc(label=label, kind=kind, attrs=dict(attrs or {}))
        elif attrs:
            for k, v in attrs.items():
                acc.attrs.setdefault(k, v)
        if evidence is not None:
            acc.total += 1
            if len(acc.evidence) < MAX_EVIDENCE and evidence not in acc.evidence:
                acc.evidence.append(evidence)

    def set_kind(self, node_id: str, kind: str) -> None:
        self.nodes[node_id].kind = kind

    def _key(self, u: str, v: str) -> tuple[str, str]:
        if self.directed or u <= v:
            return (u, v)
        return (v, u)

    def edge(self, u: str, v: str, kind: str, weight: float | None = None,
             evidence: GraphEvidence | None = None, attrs: dict[str, Any] | None = None) -> None:
        key = self._key(u, v)
        acc = self.edges.get(key)
        if acc is None:
            acc = self.edges[key] = _EdgeAcc(kind=kind, weight=None, count=0, attrs=dict(attrs or {}))
        else:
            if acc.kind != kind:
                kinds = sorted(set(str(acc.attrs.get("kinds", acc.kind)).split("|")) | {kind})
                acc.attrs["kinds"] = "|".join(kinds)
                acc.kind = "mixed"
            for k, val in (attrs or {}).items():
                acc.attrs.setdefault(k, val)
        acc.count += 1
        if weight is not None:
            acc.weights.append(float(weight))
        if evidence is not None:
            acc.total += 1
            if len(acc.evidence) < MAX_EVIDENCE and evidence not in acc.evidence:
                acc.evidence.append(evidence)

    def build(self, *, source_kind: str, edge_semantics: str, weight_meaning: str, complete: bool,
              limitations: list[str], stats: dict[str, Any], aggregate: str | None = None) -> GraphData:
        nodes = [GraphNode(id=k, label=a.label, kind=a.kind, attrs=a.attrs, evidence=a.evidence,
                           evidence_total=a.total) for k, a in sorted(self.nodes.items())]
        edges = []
        for (u, v), a in sorted(self.edges.items()):
            weight = None
            if a.weights:
                ws = a.weights
                if aggregate == "min":
                    weight = min(ws)
                elif aggregate == "max":
                    weight = max(ws)
                elif aggregate == "mean":
                    weight = sum(ws) / len(ws)
                else:
                    weight = sum(ws)
            edges.append(GraphEdge(source=u, target=v, kind=a.kind, weight=weight, count=a.count, attrs=a.attrs,
                                   evidence=a.evidence, evidence_total=a.total))
        return GraphData(source_kind=source_kind, directed=self.directed, edge_semantics=edge_semantics,  # type: ignore[arg-type]
                         weight_meaning=weight_meaning, nodes=nodes, edges=edges, complete=complete,  # type: ignore[arg-type]
                         limitations=limitations, stats=stats)


# ---------------------------------------------------------------- networkx
def to_nx(graph: GraphData) -> nx.Graph:
    """networkx graph with nodes and edges inserted in sorted order (see module docstring)."""
    g: nx.Graph = nx.DiGraph() if graph.directed else nx.Graph()
    for n in sorted(graph.nodes, key=lambda n: n.id):
        g.add_node(n.id, label=n.label, kind=n.kind)
    for e in sorted(graph.edges, key=lambda e: (e.source, e.target)):
        g.add_edge(e.source, e.target, kind=e.kind, weight=e.weight, count=e.count)
    return g


def distance_of(weight: float | None, meaning: str) -> float | None:
    """Path length of one edge: the weight (distance), 1/weight (strength), or 1 (unweighted).

    None means the edge has no valid distance (missing, negative, or a zero strength)."""
    if meaning == "none":
        return 1.0
    if weight is None:
        return None
    if meaning == "distance":
        return weight if weight >= 0 else None
    return 1.0 / weight if weight > 0 else None


def node_ref(g: nx.Graph, n: str) -> NodeRef:
    d = g.nodes[n]
    return NodeRef(id=n, label=str(d.get("label", n)), kind=str(d.get("kind", "")))


def sorted_groups(groups: Iterable[Iterable[str]]) -> list[list[str]]:
    """Groups as sorted lists, largest first, ties by smallest member."""
    out = [sorted(g) for g in groups]
    out.sort(key=lambda g: (-len(g), g[0] if g else ""))
    return out


# ---------------------------------------------------------------- results helpers
def metric(key: str, label: str, value: Any, basis: MetricBasis = MetricBasis.calculated, *,
           unit: str | None = None, direction: Direction = Direction.neutral, note: str | None = None,
           group: str | None = None) -> Metric:
    if isinstance(value, float) and value != value:  # NaN is not a value
        value = None
    if isinstance(value, str):
        value = value[:1000]
    return Metric(key=key, label=label[:200], value=value, unit=unit, basis=basis, direction=direction,
                  note=note[:1000] if note else None, group=group[:80] if group else None)


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def evidence_ref(kind: str, ref: str, detail: str | None = None) -> EvidenceRef:
    ref = ref if len(ref) <= 500 else ref[:497] + "..."
    return EvidenceRef(kind=kind, ref=ref or "-", detail=detail[:2000] if detail else None)


def node_evidence(graph_index: dict[str, GraphNode], node_ids: Iterable[str],
                  limit: int = MAX_FINDING_EVIDENCE) -> list[EvidenceRef]:
    """Evidence for a finding about nodes: each node, plus its first source evidence."""
    out: list[EvidenceRef] = []
    for n in node_ids:
        if len(out) >= limit:
            break
        node = graph_index.get(n)
        if node is None:
            continue
        src = node.evidence[0] if node.evidence else None
        if src is not None:
            out.append(evidence_ref(src.kind, src.ref, src.detail))
        else:
            out.append(evidence_ref("node", n, f"{node.kind}: {node.label}"))
    return out[:200]


def listing(items: list[str], limit: int = 12) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


class FindingList:
    """Collects findings, with deterministic ids and a cap (a limitation is added when the cap is hit)."""

    def __init__(self, prefix: str, cap: int = MAX_FINDINGS) -> None:
        self.prefix = prefix
        self.cap = cap
        self.items: list[Finding] = []
        self.dropped = 0
        self._n = 0

    def add(self, cls: FindingClass, severity: Severity, statement: str,
            evidence: list[EvidenceRef] | None = None, tag: str = "f") -> None:
        if len(self.items) >= self.cap:
            self.dropped += 1
            return
        self._n += 1
        if len(statement) > 4000:
            statement = statement[:3997] + "..."
        self.items.append(Finding(id=f"{self.prefix}.{tag}.{self._n:04d}", finding_class=cls, severity=severity,
                                  statement=statement, evidence=(evidence or [])[:200]))

    def done(self) -> list[Finding]:
        if self.dropped:
            self._n += 1
            self.items.append(Finding(id=f"{self.prefix}.limit.{self._n:04d}", finding_class=FindingClass.limitation,
                                      severity=Severity.info,
                                      statement=f"{self.dropped} further findings were not listed (at most "
                                                f"{self.cap} findings are stored per result)."))
            self.dropped = 0
        return self.items


@dataclass
class AnalysisOutput:
    kind: str
    title: str
    status: ResultStatus
    summary: str
    result: Any
    metrics: list[Metric]
    findings: list[Finding]
    status_explanation: str | None = None
    seed: int | None = None
    quality: str | None = None
