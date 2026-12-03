/** Mirrors backend/app/models/comparison.py (Comparison Studio, Engine 10). */
import type { Direction, Finding, MetricBasis } from './resultsTypes';
import type { DatasetComparison, Diagnostic, ReviewComparison, TableRef, WorkbookFormulaDiff } from './types';

export type MetricValue = number | string | boolean | null;
export type Verdict = 'better' | 'worse' | 'same' | 'changed' | 'not_comparable' | 'not_computable';
export type ComparisonKind = 'results' | 'datasets' | 'workbooks' | 'schedules' | 'reviews' | 'graphs' | 'models';

export interface ResultsComparisonRequest {
  kind: 'results';
  result_ids: string[];
}
export interface DatasetsComparisonRequest {
  kind: 'datasets';
  baseline: TableRef;
  current: TableRef;
  alpha?: number;
}
export interface WorkbooksComparisonRequest {
  kind: 'workbooks';
  left_file_id: string;
  right_file_id: string;
  max_cells_per_sheet?: number;
  max_listed_changes?: number;
}
export interface ScheduleSideRef {
  run_id: string;
  scenario_id?: string | null;
}
export interface SchedulesComparisonRequest {
  kind: 'schedules';
  sides: ScheduleSideRef[];
}
export interface ReviewsComparisonRequest {
  kind: 'reviews';
  import_a: string;
  import_b: string;
}
export interface GraphsComparisonRequest {
  kind: 'graphs';
  baseline_result_id: string;
  current_result_id: string;
}
export type ModelFamily = 'optimization' | 'scheduling' | 'simulation';
export interface ModelRef {
  family: ModelFamily;
  model_id: string;
}
export interface ModelsComparisonRequest {
  kind: 'models';
  baseline: ModelRef;
  current: ModelRef;
}
export type ComparisonRequest =
  | GraphsComparisonRequest
  | ModelsComparisonRequest
  | ResultsComparisonRequest
  | DatasetsComparisonRequest
  | WorkbooksComparisonRequest
  | SchedulesComparisonRequest
  | ReviewsComparisonRequest;

export interface ComparisonRunResult {
  result_id: string;
  kind: ComparisonKind;
  status: string;
}

export interface ComparedSide {
  index: number;
  ref: string;
  label: string;
  module: string;
  kind: string;
  status: string;
  quality: string | null;
  engine: string;
  engine_version: string;
  seed: number | null;
  deterministic: boolean;
  input_fingerprint: string;
  data_fingerprints: string[];
  inputs_without_fingerprint: number;
}

export interface MetricDelta {
  side: number;
  verdict: Verdict;
  abs_diff: number | null;
  rel_diff: number | null;
  reason: string | null;
}

export interface MetricRow {
  key: string;
  label: string;
  unit: string | null;
  basis: MetricBasis | null;
  direction: Direction;
  group: string | null;
  values: MetricValue[];
  present: boolean[];
  units: (string | null)[];
  bases: (MetricBasis | null)[];
  deltas: MetricDelta[];
}

export interface ParameterDifference {
  path: string;
  values: (string | null)[];
}

export interface ProvenanceCheck {
  data_identical: boolean | null;
  runs_identical: boolean;
  modules_differ: boolean;
  kinds_differ: boolean;
  engines_differ: boolean;
  engine_versions_differ: boolean;
  parameter_differences: ParameterDifference[];
  parameter_differences_truncated: boolean;
  seeds: (number | null)[];
  seeds_differ: boolean;
  simulated_metrics: boolean;
  non_deterministic_sides: number[];
  statuses_differ: boolean;
  qualities_differ: boolean;
}

export interface MetricComparison {
  sides: ComparedSide[];
  rows: MetricRow[];
  rows_truncated: boolean;
  counts: Record<string, number>;
  provenance: ProvenanceCheck;
  tolerance: string;
}

export type CellChangeKind = 'value_changed' | 'formula_changed' | 'formula_and_value_changed' | 'added' | 'removed' | 'type_changed';

export interface CellSnapshot {
  value: string | null;
  value_type: 'empty' | 'number' | 'text' | 'bool' | 'date' | 'error' | 'unknown';
  value_known: boolean;
  formula: string | null;
}

export interface CellChange {
  sheet: string;
  cell: string;
  change: CellChangeKind;
  left: CellSnapshot;
  right: CellSnapshot;
  numeric_diff: number | null;
}

export interface SheetCellSummary {
  sheet: string;
  in_left: boolean;
  in_right: boolean;
  cells_compared: number;
  values_changed: number;
  formulas_changed: number;
  added: number;
  removed: number;
  type_changed: number;
  unknown: number;
  left_truncated: boolean;
  right_truncated: boolean;
  row_alignment?: RowAlignment | null;
}

export interface RowAlignment {
  computed: boolean;
  reason: string | null;
  inserted_rows: number[];
  deleted_rows: number[];
  moved_rows: { left_row: number; right_row: number }[];
  shifted_rows: number;
  cells_explained_by_shift: number;
  ambiguous_rows: number;
}

export interface WorkbookSideStats {
  sheets: number;
  non_empty_cells: number;
  formula_cells: number;
  formulas_without_cached_value: number;
  error_values: number;
  truncated_sheets: number;
}

export interface WorkbookCellComparison {
  left_file: string;
  right_file: string;
  left_sha256: string;
  right_sha256: string;
  left_stats: WorkbookSideStats;
  right_stats: WorkbookSideStats;
  sheets: SheetCellSummary[];
  changes: CellChange[];
  changes_total: number;
  changes_truncated: boolean;
  max_cells_per_sheet: number;
  diagnostics: Diagnostic[];
}

export interface WorkbookComparisonDetail {
  formula_diff: WorkbookFormulaDiff;
  cells: WorkbookCellComparison;
}

export interface ScheduleSideInfo {
  run_id: string;
  scenario_id: string | null;
  label: string;
  problem_name: string;
  problem_fingerprint: string;
  status: string;
  optimisation_quality: string | null;
  seed: number;
  workers: number;
  time_limit_seconds: number;
  scenario_changes: Record<string, unknown>[];
}

export interface ComparisonReport {
  kind: ComparisonKind;
  title: string;
  summary: string;
  request: Record<string, unknown>;
  metrics: MetricComparison | null;
  dataset: DatasetComparison | null;
  workbook: WorkbookComparisonDetail | null;
  schedules: ScheduleSideInfo[] | null;
  reviews: ReviewComparison | null;
  findings_diff?: FindingsDiff[] | null;
  graph?: GraphDiff | null;
  model?: ModelDiff | null;
  findings: Finding[];
  notes: string[];
}

export interface FindingBrief { id: string; finding_class: string; severity: string; statement: string }
export interface FindingChange {
  change: 'new' | 'removed' | 'persisting' | 'severity_raised' | 'severity_lowered';
  basis: 'same_id' | 'same_class_and_evidence' | 'unmatched';
  baseline?: FindingBrief | null;
  current?: FindingBrief | null;
}
export interface FindingsDiff {
  side_index: number;
  new: FindingChange[];
  removed: FindingChange[];
  severity_changed: FindingChange[];
  persisting: FindingChange[];
  counts: Record<string, number>;
}
export interface GraphEdgeChange {
  source: string; target: string; change: 'added' | 'removed' | 'changed';
  kind_before?: string | null; kind_after?: string | null; weight_before?: number | null; weight_after?: number | null;
  count_before?: number | null; count_after?: number | null;
}
export interface GraphDiff {
  comparable: boolean; reason?: string | null; nodes_added: string[]; nodes_removed: string[]; edges: GraphEdgeChange[];
  counts: Record<string, number>; complete: boolean;
}
export interface ModelChange { path: string; change: 'added' | 'removed' | 'changed'; before?: string | null; after?: string | null }
export interface ModelDiff { comparable: boolean; reason?: string | null; changes: ModelChange[]; change_count: number; sections: Record<string, number> }
