/** Mirrors backend/app/models/statistics.py (Statistics Lab, Engine 05). */
import type { Diagnostic, InferredType } from './types';

export type AnalysisType =
  | 'descriptive'
  | 'distribution'
  | 'frequency'
  | 'aggregate'
  | 'outliers'
  | 'correlation'
  | 'trend'
  | 'timeseries'
  | 'group_comparison'
  | 'missing'
  | 'quality_indicators'
  | 'hypothesis_test'
  | 'regression';

export type Aggregation = 'count' | 'mean' | 'median' | 'sum' | 'min' | 'max' | 'std';
export type Period = 'day' | 'week' | 'month' | 'quarter' | 'year';
export type HypothesisTestKind = 'one_sample' | 'paired' | 'chi_square' | 'normality';
export type DistributionName = 'norm' | 'lognorm' | 'expon' | 'gamma' | 'weibull_min' | 'uniform';

export interface StatisticsOptions {
  alpha: number;
  confidence: number;
  outlier_method: 'iqr' | 'mad' | 'zscore';
  outlier_threshold: number | null;
  correlation_method: 'pearson' | 'spearman' | 'kendall';
  multiple_comparison: 'holm' | 'fdr_bh' | 'bonferroni' | 'none';
  aggregations: Aggregation[];
  period: Period;
  period_aggregation: 'mean' | 'sum' | 'count' | 'median' | 'min' | 'max';
  distributions: DistributionName[];
  test: HypothesisTestKind;
  mu0: number;
  robust_se: boolean;
  bins: number | null;
  max_categories: number;
}

export interface StatisticsRequest {
  file_id: string;
  table_id: string;
  analysis: AnalysisType;
  variables: string[];
  group_by: string[];
  x_column: string | null;
  predictors: string[];
  options: StatisticsOptions;
}

export interface TableColumn {
  key: string;
  label: string;
  kind: 'text' | 'number' | 'integer' | 'p_value' | 'percent';
}

export interface ResultTable {
  id: string;
  title: string;
  columns: TableColumn[];
  rows: Array<Record<string, unknown>>;
  note: string | null;
}

export interface HistogramChartBin {
  lower: number;
  upper: number;
  count: number;
}

export interface BoxStats {
  label: string;
  n: number;
  q1: number | null;
  median: number | null;
  q3: number | null;
  whisker_low: number | null;
  whisker_high: number | null;
  mean: number | null;
  outliers: number[];
}

export interface Point {
  x: number;
  y: number;
}

export interface ChartSeries {
  name: string;
  points: Point[];
  style: 'line' | 'points' | 'dashed';
}

export interface Chart {
  id: string;
  kind: 'histogram' | 'box' | 'scatter' | 'line' | 'bar' | 'qq';
  title: string;
  x_label: string | null;
  y_label: string | null;
  bins: HistogramChartBin[] | null;
  boxes: BoxStats[] | null;
  series: ChartSeries[] | null;
  bars: Array<{ label: string; value: number | null }> | null;
  /** x values are epoch days (UTC). */
  x_is_time: boolean;
  note: string | null;
}

export type AssumptionStatus = 'met' | 'violated' | 'questionable' | 'not_checked';

export interface AssumptionCheck {
  assumption: string;
  status: AssumptionStatus;
  method: string | null;
  statistic: number | null;
  p_value: number | null;
  detail: string;
}

export interface TestResult {
  id: string;
  name: string;
  method: string;
  null_hypothesis: string;
  statistic_name: string;
  statistic: number | null;
  df: number | null;
  df2: number | null;
  p_value: number | null;
  p_adjusted: number | null;
  adjustment: string | null;
  alpha: number;
  significant: boolean | null;
  estimate_name: string | null;
  estimate: number | null;
  ci_low: number | null;
  ci_high: number | null;
  effect_size_name: string | null;
  effect_size: number | null;
  effect_size_magnitude: string | null;
  n: number;
  recommended: boolean;
  assumptions: AssumptionCheck[];
  interpretation: string;
}

export interface QualityContextFinding {
  category: string;
  severity: string;
  columns: string[];
  claim: string;
}

export interface QualityContext {
  available: boolean;
  quality_id: string | null;
  created_at: string | null;
  stale: boolean | null;
  row_count: number | null;
  relevant_findings: QualityContextFinding[];
  note: string;
}

export interface VariableSummary {
  name: string;
  role: string;
  inferred_type: InferredType;
  total: number;
  used: number;
  missing: number;
  non_numeric: number;
  non_finite: number;
}

export type ReportFindingClass = 'fact' | 'calculation' | 'assumption' | 'inference' | 'limitation';

export interface ReportFinding {
  id: string;
  finding_class: ReportFindingClass;
  severity: 'info' | 'low' | 'medium' | 'high' | 'critical';
  statement: string;
  columns: string[];
}

export interface ReportMetric {
  key: string;
  label: string;
  value: number | string | boolean | null;
  unit: string | null;
  basis: 'measured' | 'calculated' | 'estimated';
  group: string | null;
  note: string | null;
}

/** Payload of a `statistics` result in the results index. */
export interface StatisticsReport {
  analysis: AnalysisType;
  title: string;
  status: 'completed' | 'partial' | 'not_computable';
  status_explanation: string | null;
  summary: string;
  file_id: string;
  file_name: string;
  table_id: string;
  sha256: string;
  row_count: number;
  variables: VariableSummary[];
  request: StatisticsRequest;
  tables: ResultTable[];
  charts: Chart[];
  tests: TestResult[];
  metrics: ReportMetric[];
  findings: ReportFinding[];
  methodology: string[];
  quality_context: QualityContext;
  diagnostics: Diagnostic[];
  engine_version: string;
}

export interface StatColumn {
  name: string;
  inferred_type: InferredType;
  null_count: number;
  numeric_count: number;
  distinct_count: number;
}

export interface TableSchema {
  file_id: string;
  table_id: string;
  row_count: number;
  columns: StatColumn[];
  diagnostics: Diagnostic[];
}

/** Result of a finished statistics.run job. */
export interface StatisticsRunResult {
  result_id: string;
  status: string;
}
