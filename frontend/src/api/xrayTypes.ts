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

// ---------------------------------------------------------------- focused analysis (from the stored index)
export type FocusDirection = 'upstream' | 'downstream' | 'both';

export interface XRayFocusRequest {
  /** Sheet names ('Calc') or ranges ('Calc!A1:H500', 'Calc!A:C'); 1 to 50. */
  targets: string[];
  direction?: FocusDirection;
  /** Formula cells per unit (100 to 50,000); each finished unit is saved. */
  unit_size?: number;
  list_limit?: number;
}

export interface FocusInputs {
  formula_cells: number;
  constant_cells: number;
  empty_cells: number;
  ranges_read: number;
}

export interface FocusUnit {
  unit_id: string;
  target: string;
  sheet: string;
  area: string;
  formula_cells: number;
  approximate_cells: number;
  missing_cache_cells: number;
  depends_on_unknown_cells: number;
  depends_on_unknown_examples: string[];
  /** Of those, cells with a cached value (it may be stale): the same measure as value_states.depends_on_unknown. */
  depends_on_unknown_with_cache?: number;
  upstream_formulas: number | null;
  upstream_by_sheet: Record<string, number>;
  upstream_missing_cache: number | null;
  upstream_dynamic_examples: string[];
  downstream_formulas: number | null;
  downstream_by_sheet: Record<string, number>;
  downstream_examples: string[];
  inputs: FocusInputs;
  seconds: number;
}

export interface FocusCoverage {
  target_formula_cells: number;
  analysed: number;
  approximate: number;
  not_analysed: number;
  units_total: number;
  units_done: number;
  fraction_analysed: number;
  workbook_formula_cells: number;
  outside_targets: number;
  explanation: string;
}

export interface XRayFocusRecord {
  focus_id: string;
  xray_id: string;
  file_id: string;
  created_at: string;
  updated_at: string;
  sha256: string;
  status: 'running' | 'partial' | 'complete';
  /** A newer X-Ray exists: this result can be read but not resumed. */
  stale?: boolean;
  request: XRayFocusRequest;
  targets_resolved: string[];
  units: FocusUnit[];
  pending_units: string[];
  coverage: FocusCoverage;
  workbook_depends_on_unknown: number;
  workbook_depends_on_unknown_with_cache: number;
  method: string;
}
