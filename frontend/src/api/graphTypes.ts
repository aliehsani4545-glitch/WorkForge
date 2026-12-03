/** Mirrors backend/app/models/graph.py (Graph Studio, engine graph_intelligence). */
import type { AnalysisResult } from './resultsTypes';

export type EvidenceKind = 'cell' | 'range' | 'sheet' | 'formula' | 'name' | 'external' | 'row' | 'table' | 'file' | 'model_element';
export type SourceKind = 'workbook' | 'table' | 'schedule';
export type WeightMeaning = 'distance' | 'strength' | 'none';
export type AttrValue = string | number | boolean | null;

export interface GraphEvidence {
  kind: EvidenceKind;
  ref: string;
  detail?: string | null;
}

export interface GraphNode {
  id: string;
  label: string;
  kind: string;
  attrs: Record<string, AttrValue>;
  evidence: GraphEvidence[];
  evidence_total: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  kind: string;
  weight: number | null;
  count: number;
  attrs: Record<string, AttrValue>;
  evidence: GraphEvidence[];
  evidence_total: number;
}

export interface GraphData {
  source_kind: SourceKind;
  directed: boolean;
  edge_semantics: string;
  weight_meaning: WeightMeaning;
  nodes: GraphNode[];
  edges: GraphEdge[];
  complete: boolean;
  limitations: string[];
  stats: Record<string, AttrValue>;
}

export interface WorkbookGraphSource {
  source: 'workbook';
  file_id: string;
  granularity?: 'sheet' | 'cell';
  range_expansion_limit?: number;
  max_nodes?: number;
  include_external?: boolean;
}

export interface TableGraphSource {
  source: 'table';
  file_id: string;
  table_id: string;
  source_column: string;
  target_column: string;
  weight_column?: string | null;
  type_column?: string | null;
  direction_column?: string | null;
  directed?: boolean;
  weight_meaning?: 'distance' | 'strength';
  aggregate?: 'sum' | 'min' | 'max' | 'mean' | null;
  max_nodes?: number;
}

export interface ScheduleGraphSource {
  source: 'schedule';
  model_id: string;
  include_eligibility?: boolean;
}

export interface EventLogGraphSource {
  source: 'event_log'; file_id: string; table_id: string; case_column: string; activity_column: string; timestamp_column: string;
  include_start_end?: boolean; max_nodes?: number;
}
export interface EntityGraphSource { source: 'entities'; file_id: string; table_id: string; columns: string[]; max_nodes?: number }

export type GraphSourceSpec = WorkbookGraphSource | TableGraphSource | ScheduleGraphSource | EventLogGraphSource | EntityGraphSource;

export interface GraphBuildRequest {
  spec: GraphSourceSpec;
  title?: string | null;
}

export type AnalysisParams =
  | { analysis: 'components' }
  | { analysis: 'paths'; source: string; target: string; mode?: 'shortest' | 'weighted' | 'all_simple'; ignore_direction?: boolean; max_hops?: number; max_paths?: number }
  | { analysis: 'centrality'; top_n?: number; use_weights?: boolean; seed?: number }
  | { analysis: 'cycles'; max_cycles?: number; max_length?: number | null }
  | { analysis: 'communities'; seed?: number; resolution?: number; use_weights?: boolean }
  | { analysis: 'dependency'; node: string; max_depth?: number | null }
  | { analysis: 'longest_chain'; use_weights?: boolean };

export type AnalysisKind = AnalysisParams['analysis'];

export interface GraphAnalysisRequest {
  graph_result_id: string;
  params: AnalysisParams;
}

export interface NodeRef {
  id: string;
  label: string;
  kind: string;
}

export interface NodeGroup {
  index: number;
  size: number;
  nodes: NodeRef[];
  truncated: boolean;
}

export interface ComponentsResult {
  directed: boolean;
  weak: NodeGroup[];
  weak_count: number;
  strong_nontrivial: NodeGroup[];
  strong_count: number | null;
  isolated_count: number;
}

export interface PathStep {
  source: string;
  target: string;
  kind: string;
  weight: number | null;
  distance: number | null;
  evidence: GraphEvidence[];
}

export interface FoundPath {
  nodes: NodeRef[];
  steps: PathStep[];
  hops: number;
  distance: number | null;
}

export interface PathsResult {
  source: NodeRef;
  target: NodeRef;
  mode: string;
  ignore_direction: boolean;
  paths: FoundPath[];
  truncated: boolean;
  shortest_path_count?: number | null;
  explanation: string;
}

export interface RankedNode extends NodeRef {
  rank: number;
  value: number;
}

export type CentralityMeasureName = 'degree' | 'in_degree' | 'out_degree' | 'betweenness' | 'closeness' | 'pagerank';

export interface CentralityMeasure {
  measure: CentralityMeasureName;
  computed: boolean;
  basis: 'calculated' | 'estimated';
  method: string;
  top: RankedNode[];
  note?: string | null;
}

export interface CentralityResult {
  node_count: number;
  use_weights: boolean;
  measures: CentralityMeasure[];
  scores?: Record<string, Record<string, number | null>> | null;
}

export interface CycleItem {
  nodes: NodeRef[];
  length: number;
}

export interface CyclesResult {
  directed: boolean;
  cycles: CycleItem[];
  truncated: boolean;
  cyclic_component_count: number | null;
  self_loop_count: number;
  method: string;
}

export interface CommunitiesResult {
  communities: NodeGroup[];
  community_count: number;
  modularity: number | null;
  method: string;
  membership?: Record<string, number> | null;
}

export interface DepthLevel {
  depth: number;
  nodes: NodeRef[];
  count: number;
}

export interface DependencyResult {
  node: NodeRef;
  edge_semantics: string;
  upstream: DepthLevel[];
  upstream_count: number;
  downstream: DepthLevel[];
  downstream_count: number;
  downstream_by_kind: Record<string, number>;
  upstream_by_kind: Record<string, number>;
  max_depth: number | null;
}

export interface LongestChainResult {
  is_dag: boolean;
  on_condensation: boolean;
  chain: NodeRef[];
  groups?: NodeRef[][] | null;
  length: number;
  distance: number | null;
}

export type AnalysisResultBody =
  | ComponentsResult
  | PathsResult
  | CentralityResult
  | CyclesResult
  | CommunitiesResult
  | DependencyResult
  | LongestChainResult;

/** Payload of a graph_build result in the results index. */
export interface GraphBuildPayload {
  graph: GraphData;
  spec: GraphSourceSpec;
}

/** Payload of a graph_<analysis> result in the results index. */
export interface GraphAnalysisPayload {
  analysis: AnalysisKind;
  graph_result_id: string;
  graph_title: string;
  result: AnalysisResultBody;
}

export interface GraphViewRequest {
  node_kinds?: string[] | null;
  component?: number | null;
  min_degree?: number;
  centrality?: 'degree' | 'pagerank';
  min_centrality?: number | null;
  focus?: string | null;
  hops?: number;
  search?: string | null;
  include_nodes?: string[];
  max_nodes?: number;
  max_edges?: number;
  layout?: 'spring' | 'layered' | 'circular';
  seed?: number;
}

export interface ViewNode {
  id: string;
  label: string;
  kind: string;
  x: number;
  y: number;
  degree: number;
  in_degree: number;
  out_degree: number;
  score: number;
}

export interface ViewEdge {
  source: string;
  target: string;
  kind: string;
  weight: number | null;
  count: number;
}

export interface GraphView {
  directed: boolean;
  edge_semantics: string;
  layout: string;
  total_nodes: number;
  total_edges: number;
  matched_nodes: number;
  shown_nodes: number;
  omitted_nodes: number;
  omitted_edges: number;
  omitted_by_kind: Record<string, number>;
  selection_rule: string;
  filters_applied: string[];
  kinds: Record<string, number>;
  component_sizes: number[];
  nodes: ViewNode[];
  edges: ViewEdge[];
}

export interface Neighbour {
  node: NodeRef;
  edge: GraphEdge;
}

export interface NodeDetail {
  node: GraphNode;
  in_degree: number;
  out_degree: number;
  predecessors: Neighbour[];
  successors: Neighbour[];
  predecessors_truncated: boolean;
  successors_truncated: boolean;
}

export interface NodeSearchHit {
  id: string;
  label: string;
  kind: string;
  degree: number;
}

/** A stored graph build without its nodes and edges. */
export interface GraphBuildInfo {
  result: AnalysisResult;
  source_kind: SourceKind;
  directed: boolean;
  edge_semantics: string;
  weight_meaning: WeightMeaning;
  complete: boolean;
  limitations: string[];
  stats: Record<string, AttrValue>;
  node_count: number;
  edge_count: number;
  /** True when a source file was inspected with a different SHA-256 after the build; null when not a file source. */
  stale?: boolean | null;
  stale_reason?: string | null;
}

export interface TableColumn {
  name: string;
  inferred_type: string;
}
