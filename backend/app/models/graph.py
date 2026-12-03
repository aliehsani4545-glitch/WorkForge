"""Graph Intelligence contracts (Engine 08, Graph Studio).

A graph is built from one source (workbook dependencies from a stored Workbook X-Ray, an edge list read
from a table of an attached file, or a scheduling model) and stored whole as the payload of a
``graph_build`` result in the shared results index. Analyses (components, paths, centrality, cycles,
communities, dependency chains) read a stored build and are stored as results of their own.

Traceability: every node and edge carries evidence that points back to its source (a cell and its
formula, a sheet, a data row of a table, or an element of a scheduling model).

Edge direction is stated per graph in ``GraphData.edge_semantics``. For workbooks, an edge u -> v means
"the value of u flows into v" (v depends on u), so the downstream set of X is everything that depends
on X (its impact) and the upstream set is everything X depends on.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from app.models.common import ApiModel
from app.models.results import AnalysisResult

RESULT_ID = r"^RES-[0-9]{8}-[0-9a-f]{12}$"
NodeId = Annotated[str, Field(min_length=1, max_length=1000)]
AttrValue = str | int | float | bool | None

EvidenceKind = Literal["cell", "range", "sheet", "formula", "name", "external", "row", "table", "file",
                       "model_element"]
SourceKind = Literal["workbook", "table", "schedule"]
WeightMeaning = Literal["distance", "strength", "none"]


# ---------------------------------------------------------------- graph payload
class GraphEvidence(ApiModel):
    kind: EvidenceKind
    ref: str = Field(min_length=1, max_length=500, description="Cell address, sheet, data row, model element, ...")
    detail: str | None = Field(None, max_length=2000)


class GraphNode(ApiModel):
    id: NodeId
    label: str
    kind: str = Field(description="formula, cell, range, sheet, name, structured, external, entity, employee, "
                                  "qualification, shift, team")
    attrs: dict[str, AttrValue] = Field(default_factory=dict)
    evidence: list[GraphEvidence] = Field(default_factory=list, description="At most 10 items")
    evidence_total: int = Field(0, ge=0, description="Evidence items found (may exceed the listed ones)")


class GraphEdge(ApiModel):
    source: NodeId
    target: NodeId
    kind: str
    weight: float | None = Field(None, description="Relationship weight; null when the source has no weights")
    count: int = Field(1, ge=1, description="Source records (references, rows, ...) merged into this edge")
    attrs: dict[str, AttrValue] = Field(default_factory=dict)
    evidence: list[GraphEvidence] = Field(default_factory=list, description="At most 10 items")
    evidence_total: int = Field(0, ge=0)


class GraphData(ApiModel):
    source_kind: SourceKind
    directed: bool
    edge_semantics: str = Field(description="What an edge u -> v means for this graph")
    weight_meaning: WeightMeaning = Field(description="distance: lower is closer; strength: higher is closer "
                                                      "(paths use 1/weight); none: unweighted")
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    complete: bool = Field(description="False when limits or unresolvable references left parts of the source out")
    limitations: list[str] = Field(default_factory=list)
    stats: dict[str, AttrValue] = Field(default_factory=dict, description="Source counters (rows skipped, ...)")


# ---------------------------------------------------------------- build requests
class WorkbookGraphSource(ApiModel):
    source: Literal["workbook"] = "workbook"
    file_id: str = Field(min_length=1, max_length=64)
    granularity: Literal["sheet", "cell"] = "sheet"
    range_expansion_limit: int = Field(50, ge=1, le=10_000,
                                       description="Ranges with at most this many cells become cell nodes; "
                                                   "larger ranges (and whole rows / columns) stay one range node")
    max_nodes: int = Field(20_000, ge=10, le=200_000)
    include_external: bool = True


class TableGraphSource(ApiModel):
    source: Literal["table"] = "table"
    file_id: str = Field(min_length=1, max_length=64)
    table_id: str = Field(min_length=1, max_length=1024)
    source_column: str = Field(min_length=1, max_length=500)
    target_column: str = Field(min_length=1, max_length=500)
    weight_column: str | None = Field(None, max_length=500)
    type_column: str | None = Field(None, max_length=500, description="Relationship type of each row")
    direction_column: str | None = Field(
        None, max_length=500,
        description="Per-row direction: forward/->, backward/<-, both/<->/undirected (directed graphs only)")
    directed: bool = True
    weight_meaning: Literal["distance", "strength"] = "strength"
    aggregate: Literal["sum", "min", "max", "mean"] | None = Field(
        None, description="How weights of repeated edges combine; default sum for strength, min for distance")
    max_nodes: int = Field(50_000, ge=10, le=200_000)

    @model_validator(mode="after")
    def _check(self) -> TableGraphSource:
        if self.source_column == self.target_column:
            raise ValueError("source_column and target_column must differ")
        if self.direction_column and not self.directed:
            raise ValueError("direction_column needs a directed graph")
        return self


class EventLogGraphSource(ApiModel):
    """Process graph from an event log: one row per event (case, activity, time). Within each case, events are
    ordered by time; each consecutive pair a -> b is one direct succession (directly-follows graph)."""
    source: Literal["event_log"] = "event_log"
    file_id: str = Field(min_length=1, max_length=64)
    table_id: str = Field(min_length=1, max_length=1024)
    case_column: str = Field(min_length=1, max_length=500)
    activity_column: str = Field(min_length=1, max_length=500)
    timestamp_column: str = Field(min_length=1, max_length=500)
    include_start_end: bool = Field(True, description="Add 'Start' and 'End' nodes linked to each case's first "
                                                      "and last activity")
    max_nodes: int = Field(5_000, ge=10, le=50_000)

    @model_validator(mode="after")
    def _check(self) -> EventLogGraphSource:
        if len({self.case_column, self.activity_column, self.timestamp_column}) < 3:
            raise ValueError("case, activity and timestamp columns must differ")
        return self


class EntityGraphSource(ApiModel):
    """Entity relationships from the entity columns of a table: the values in one row are linked pairwise
    (undirected). Each node is a (column, value) pair, so equal text in different columns stays apart."""
    source: Literal["entities"] = "entities"
    file_id: str = Field(min_length=1, max_length=64)
    table_id: str = Field(min_length=1, max_length=1024)
    columns: list[str] = Field(min_length=2, max_length=6)
    max_nodes: int = Field(50_000, ge=10, le=200_000)

    @model_validator(mode="after")
    def _check(self) -> EntityGraphSource:
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("columns must differ")
        return self


class ScheduleGraphSource(ApiModel):
    source: Literal["schedule"] = "schedule"
    model_id: str = Field(min_length=1, max_length=64)
    include_eligibility: bool = Field(True, description="Add employee -> shift edges for every shift whose "
                                                        "required qualifications the employee holds")


GraphSourceSpec = Annotated[WorkbookGraphSource | TableGraphSource | ScheduleGraphSource | EventLogGraphSource
                            | EntityGraphSource,
                            Field(discriminator="source")]


class GraphBuildRequest(ApiModel):
    spec: GraphSourceSpec
    title: str | None = Field(None, max_length=200)


# ---------------------------------------------------------------- analysis requests
class ComponentsParams(ApiModel):
    analysis: Literal["components"] = "components"


class PathsParams(ApiModel):
    analysis: Literal["paths"] = "paths"
    source: NodeId
    target: NodeId
    mode: Literal["shortest", "weighted", "all_simple"] = "shortest"
    ignore_direction: bool = False
    max_hops: int = Field(6, ge=1, le=12, description="Length bound for all simple paths")
    max_paths: int = Field(50, ge=1, le=500)


class CentralityParams(ApiModel):
    analysis: Literal["centrality"] = "centrality"
    top_n: int = Field(25, ge=1, le=500)
    use_weights: bool = False
    seed: int = Field(0, ge=0, le=2**31 - 1, description="Used only when betweenness is sampled on large graphs")


class CyclesParams(ApiModel):
    analysis: Literal["cycles"] = "cycles"
    max_cycles: int = Field(100, ge=1, le=1000)
    max_length: int | None = Field(None, ge=1, le=100)


class CommunitiesParams(ApiModel):
    analysis: Literal["communities"] = "communities"
    seed: int = Field(0, ge=0, le=2**31 - 1)
    resolution: float = Field(1.0, gt=0, le=10)
    use_weights: bool = True


class DependencyParams(ApiModel):
    analysis: Literal["dependency"] = "dependency"
    node: NodeId
    max_depth: int | None = Field(None, ge=1, le=1000)


class LongestChainParams(ApiModel):
    analysis: Literal["longest_chain"] = "longest_chain"
    use_weights: bool = False


AnalysisParams = Annotated[ComponentsParams | PathsParams | CentralityParams | CyclesParams | CommunitiesParams
                           | DependencyParams | LongestChainParams, Field(discriminator="analysis")]


class GraphAnalysisRequest(ApiModel):
    graph_result_id: str = Field(pattern=RESULT_ID)
    params: AnalysisParams


# ---------------------------------------------------------------- analysis outputs (payload "result")
class NodeRef(ApiModel):
    id: str
    label: str
    kind: str


class NodeGroup(ApiModel):
    index: int
    size: int
    nodes: list[NodeRef] = Field(description="At most 500 listed")
    truncated: bool


class ComponentsResult(ApiModel):
    directed: bool
    weak: list[NodeGroup] = Field(description="Weakly connected (connected, when undirected); largest first, "
                                              "at most 200 listed")
    weak_count: int
    strong_nontrivial: list[NodeGroup] = Field(description="Strongly connected components with more than one node")
    strong_count: int | None = Field(description="All strongly connected components; null for undirected graphs")
    isolated_count: int


class PathStep(ApiModel):
    source: str
    target: str
    kind: str
    weight: float | None
    distance: float | None
    evidence: list[GraphEvidence]


class FoundPath(ApiModel):
    nodes: list[NodeRef]
    steps: list[PathStep]
    hops: int
    distance: float | None


class PathsResult(ApiModel):
    source: NodeRef
    target: NodeRef
    mode: str
    ignore_direction: bool
    paths: list[FoundPath]
    truncated: bool = Field(description="More paths exist than were listed")
    shortest_path_count: int | None = Field(None, description="Number of distinct shortest paths (capped at 1000)")
    explanation: str


class RankedNode(ApiModel):
    rank: int
    id: str
    label: str
    kind: str
    value: float


class CentralityMeasure(ApiModel):
    measure: Literal["degree", "in_degree", "out_degree", "betweenness", "closeness", "pagerank"]
    computed: bool
    basis: Literal["calculated", "estimated"]
    method: str
    top: list[RankedNode]
    note: str | None = None


class CentralityResult(ApiModel):
    node_count: int
    use_weights: bool
    measures: list[CentralityMeasure]
    scores: dict[str, dict[str, float | None]] | None = Field(
        None, description="node -> measure -> value, for graphs up to 5000 nodes")


class CycleItem(ApiModel):
    nodes: list[NodeRef]
    length: int


class CyclesResult(ApiModel):
    directed: bool
    cycles: list[CycleItem]
    truncated: bool
    cyclic_component_count: int | None
    self_loop_count: int
    method: str


class CommunitiesResult(ApiModel):
    communities: list[NodeGroup]
    community_count: int
    modularity: float | None
    method: str
    membership: dict[str, int] | None = Field(None, description="node -> community index, up to 20000 nodes")


class DepthLevel(ApiModel):
    depth: int
    nodes: list[NodeRef] = Field(description="At most 500 listed")
    count: int


class DependencyResult(ApiModel):
    node: NodeRef
    edge_semantics: str
    upstream: list[DepthLevel]
    upstream_count: int
    downstream: list[DepthLevel]
    downstream_count: int
    downstream_by_kind: dict[str, int]
    upstream_by_kind: dict[str, int]
    max_depth: int | None


class LongestChainResult(ApiModel):
    is_dag: bool
    on_condensation: bool = Field(description="True when the graph has cycles and the chain runs through "
                                              "strongly connected components (each counted as one step)")
    chain: list[NodeRef]
    groups: list[list[NodeRef]] | None = None
    length: int
    distance: float | None


# ---------------------------------------------------------------- view, details, search
class GraphViewRequest(ApiModel):
    node_kinds: list[str] | None = Field(None, max_length=50)
    component: int | None = Field(None, ge=0, description="Index of a weakly connected component, largest first")
    min_degree: int = Field(0, ge=0)
    centrality: Literal["degree", "pagerank"] = "degree"
    min_centrality: float | None = Field(None, ge=0)
    focus: NodeId | None = None
    hops: int = Field(1, ge=0, le=6)
    search: str | None = Field(None, max_length=200)
    include_nodes: list[NodeId] = Field(default_factory=list, max_length=500,
                                        description="Always shown when present (for example a highlighted path)")
    max_nodes: int = Field(150, ge=1, le=1000)
    max_edges: int = Field(3000, ge=1, le=20_000)
    layout: Literal["spring", "layered", "circular"] = "spring"
    seed: int = Field(0, ge=0, le=2**31 - 1)


class ViewNode(ApiModel):
    id: str
    label: str
    kind: str
    x: float
    y: float
    degree: int
    in_degree: int
    out_degree: int
    score: float


class ViewEdge(ApiModel):
    source: str
    target: str
    kind: str
    weight: float | None
    count: int


class GraphView(ApiModel):
    directed: bool
    edge_semantics: str
    layout: str
    total_nodes: int
    total_edges: int
    matched_nodes: int = Field(description="Nodes passing every filter")
    shown_nodes: int
    omitted_nodes: int = Field(description="Matched nodes left out by the node cap")
    omitted_edges: int = Field(description="Edges between shown nodes left out by the edge cap")
    omitted_by_kind: dict[str, int]
    selection_rule: str
    filters_applied: list[str]
    kinds: dict[str, int] = Field(description="Node kinds in the whole graph")
    component_sizes: list[int] = Field(description="Sizes of the largest weakly connected components (at most 50)")
    nodes: list[ViewNode]
    edges: list[ViewEdge]


class NodeDetailRequest(ApiModel):
    node: NodeId


class Neighbour(ApiModel):
    node: NodeRef
    edge: GraphEdge


class NodeDetail(ApiModel):
    node: GraphNode
    in_degree: int
    out_degree: int
    predecessors: list[Neighbour] = Field(description="At most 200 listed")
    successors: list[Neighbour] = Field(description="At most 200 listed")
    predecessors_truncated: bool
    successors_truncated: bool


class NodeSearchRequest(ApiModel):
    q: str = Field("", max_length=200)
    limit: int = Field(20, ge=1, le=200)


class NodeSearchHit(ApiModel):
    id: str
    label: str
    kind: str
    degree: int


class GraphBuildInfo(ApiModel):
    """A stored graph build without its nodes and edges (for page headers on large graphs)."""
    result: AnalysisResult
    source_kind: SourceKind
    directed: bool
    edge_semantics: str
    weight_meaning: WeightMeaning
    complete: bool
    limitations: list[str]
    stats: dict[str, AttrValue]
    node_count: int
    edge_count: int
    stale: bool | None = Field(default=None, description=(
        "True when a source file has been inspected with a different SHA-256 since this graph was built; None when "
        "the source is not a project file (scheduling models are versioned instead)"))
    stale_reason: str | None = None


class TableColumn(ApiModel):
    name: str
    inferred_type: str


def payload_dict(model: ApiModel) -> dict[str, Any]:
    return model.model_dump(mode="json")
