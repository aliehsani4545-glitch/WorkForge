/** Mirrors the X-Ray dependency explorer and exception models of backend/app/models/xray.py (engine 2.0). */

export interface XRayExceptionCreate {
  /** 24-hex finding keys (at most 5000). */
  finding_keys: string[];
  note?: string;
}

export interface XRayException {
  id: string;
  file_id: string;
  finding_key: string;
  sheet: string;
  cell: string;
  direction: string;
  kind: string;
  normalized: string;
  expected_normalized: string;
  anomaly_class: string | null;
  note: string;
  created_at: string;
  /** matched: the finding is in the latest X-Ray; stale: the formula changed or the finding is gone. */
  status: 'matched' | 'stale';
}

export interface XRayExceptionDeleted {
  status: 'deleted';
}

export type XRayNodeKind = 'formula' | 'constant' | 'empty' | 'range' | 'external';

export interface XRayGraphNode {
  id: string;
  sheet: string;
  kind: XRayNodeKind;
  formula?: string | null;
  value_state?: string | null;
  cell_count?: number | null;
  depth: number;
}

export interface XRayGraphEdge {
  /** The cell that reads. */
  source: string;
  /** The cell or range that is read (reads), or the cell inside the range (contains). */
  target: string;
  kind: 'reads' | 'contains';
}

export type GraphDirection = 'upstream' | 'downstream' | 'both';

export interface XRayGraphQuery {
  center: string;
  direction: GraphDirection;
  depth: number;
  nodes: XRayGraphNode[];
  edges: XRayGraphEdge[];
  truncated: boolean;
  limit: number;
  complete: boolean;
  notes: string[];
}

export interface XRayRangeDetail {
  range: string;
  sheet: string;
  cell_count: number;
  formula_cells: number;
  constant_cells: number;
  empty_cells: number;
  members: XRayGraphNode[];
  members_offset: number;
  members_total: number;
  referenced_exactly_by: string[];
  referenced_exactly_total: number;
  overlapping_references: number;
  expanded_in_analysis: boolean;
  reason: string | null;
  notes: string[];
}

export interface XRayIndexStatus {
  xray_id: string;
  available: boolean;
  size_bytes: number | null;
}

export interface XRayNodeHit {
  id: string;
  kind: 'formula' | 'constant' | 'range' | 'sheet';
  sheet: string;
}
