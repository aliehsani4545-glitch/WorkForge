/** Mirrors backend/app/models/comparison.py (Comparison Studio, Engine 10). */
import type { Direction, Finding, MetricBasis } from './resultsTypes';
import type { DatasetComparison, Diagnostic, ReviewComparison, TableRef, WorkbookFormulaDiff } from './types';

export type MetricValue = number | string | boolean | null;
export type Verdict = 'better' | 'worse' | 'same' | 'changed' | 'not_comparable' | 'not_computable';
export type ComparisonKind = 'results' | 'datasets' | 'workbooks' | 'schedules' | 'reviews';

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
export type ComparisonRequest =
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
  findings: Finding[];
  notes: string[];
}
