/**
 * API data contracts, hand-mirrored from backend/app/models/{common,core}.py.
 *
 * Temporary: this file will be replaced by types generated from
 * shared/contracts/openapi.json (task P1-05). Keep every API type here so the
 * swap touches a single module. Pydantic `datetime` is an ISO-8601 string.
 */

// ---------------------------------------------------------------- errors
export interface ErrorBody {
  code: string;
  message: string;
  details?: unknown | null;
}

// ---------------------------------------------------------------- system
export interface HealthResponse {
  status: string;
  version: string;
  pid: number;
  uptime_seconds: number;
}

export interface SolverStatus {
  name: string;
  available: boolean;
  version: string | null;
  backends: string[];
  used_by: string[];
  reason: string | null;
}

export interface SystemInfo {
  version: string;
  python_version: string;
  platform: string;
  data_dir: string;
  started_at: string;
  solvers: SolverStatus[];
}

// ---------------------------------------------------------------- engines
export type EngineStatus = 'available' | 'partial' | 'planned';

export interface EngineInfo {
  id: string;
  number: number;
  name: string;
  description: string;
  status: EngineStatus;
  phase: number;
  capabilities: string[];
}

// ---------------------------------------------------------------- jobs
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export const TERMINAL_JOB_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>(['succeeded', 'failed', 'cancelled']);

export interface Job {
  id: string;
  kind: string;
  project_id: string | null;
  status: JobStatus;
  /** Fraction complete 0..1; null when indeterminate. */
  progress: number | null;
  message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested: boolean;
  result: unknown | null;
  error: ErrorBody | null;
}

/** Body of POST /jobs/selftest. Not in the Pydantic models; shape taken from the task brief. */
export interface SelftestRequest {
  steps: number;
  step_seconds: number;
}

// ---------------------------------------------------------------- projects
export const PROJECT_NAME_MAX = 120;
export const PROJECT_DESCRIPTION_MAX = 4000;

export interface ProjectCreate {
  name: string;
  description: string;
}

export interface ProjectUpdate {
  name?: string | null;
  description?: string | null;
  archived?: boolean | null;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  archived: boolean;
  created_at: string;
  updated_at: string;
  file_count: number;
}

/** Response of DELETE /projects/{id}. Not in the Pydantic models; shape taken from the task brief. */
export interface ProjectDeleteResult {
  status: string;
  trash_path_name: string;
}

// ---------------------------------------------------------------- settings
export type Theme = 'system' | 'dark' | 'light';

export interface AppSettings {
  theme: Theme;
  default_preview_rows: number;
  max_import_mb: number;
  random_seed_default: number;
}

export type AppSettingsUpdate = Partial<AppSettings>;

/** Validation bounds from AppSettings Field constraints. */
export const SETTINGS_BOUNDS = {
  default_preview_rows: { min: 10, max: 10_000 },
  max_import_mb: { min: 1, max: 10_000 },
  random_seed_default: { min: 0, max: Number.MAX_SAFE_INTEGER },
} as const;

// ---------------------------------------------------------------- audit
export interface AuditEvent {
  id: number;
  project_id: string;
  timestamp: string;
  actor: 'user' | 'system' | 'external_reviewer';
  action: string;
  target: string | null;
  details: Record<string, unknown>;
}

// ---------------------------------------------------------------- backups
export interface BackupInfo {
  backup_id: string;
  project_id: string;
  created_at: string;
  size_bytes: number;
  sha256: string;
}

// ---------------------------------------------------------------- files (Phase 2)
// Mirrored from backend/app/models/files.py.

export type FileFormat = 'xlsx' | 'xlsm' | 'csv' | 'tsv' | 'json' | 'ndjson' | 'parquet' | 'txt' | 'md' | 'xml' | 'docx' | 'pdf';

export type InferredType =
  | 'integer'
  | 'float'
  | 'boolean'
  | 'date'
  | 'datetime'
  | 'time'
  | 'duration'
  | 'string'
  | 'mixed'
  | 'empty';

export type DiagnosticLevel = 'info' | 'warning' | 'error';

export interface Diagnostic {
  level: DiagnosticLevel;
  code: string;
  message: string;
  location?: Record<string, unknown> | null;
}

export interface ColumnProfile {
  index: number;
  name: string;
  inferred_type: InferredType;
  type_counts: Record<string, number>;
  null_count: number;
  non_null_count: number;
  distinct_count?: number | null;
  sample_values: unknown[];
  formula_count: number;
}

export type TableKind = 'worksheet' | 'excel_table' | 'detected_region' | 'dataset';
export type TableDetection = 'exact' | 'heuristic';
export type SheetState = 'visible' | 'hidden' | 'veryHidden';
export type ValueSource = 'literal' | 'excel_cached' | 'mixed';

export interface TableInspection {
  table_id: string;
  name: string;
  kind: TableKind;
  detection: TableDetection;
  sheet?: string | null;
  sheet_state?: SheetState | null;
  range?: string | null;
  header_row?: number | null;
  row_count: number;
  column_count: number;
  columns: ColumnProfile[];
  duplicate_row_count: number;
  empty_row_count: number;
  preview: unknown[][];
  preview_truncated: boolean;
  value_source: ValueSource;
}

export interface DefinedName {
  name: string;
  value: string;
  scope?: string | null;
  hidden: boolean;
}

export interface WorkbookMetadata {
  sheet_names: string[];
  hidden_sheets: string[];
  very_hidden_sheets: string[];
  defined_names: DefinedName[];
  formula_cell_count: number;
  /** Formula cells with no stored result (unknown value). Cached empty text is not counted here. */
  formulas_without_cached_value: number;
  /** Formula cells whose cached result is empty text (a known value). null/absent: not determined (older inspections counted these as missing). */
  formulas_with_empty_text_result?: number | null;
  has_macros: boolean;
  external_link_count: number;
  merged_cell_range_count: number;
  data_validation_count: number;
  conditional_format_count: number;
  properties: Record<string, unknown>;
}

export interface FileInspection {
  format: FileFormat;
  file_name: string;
  size_bytes: number;
  sha256: string;
  encoding?: string | null;
  delimiter?: string | null;
  tables: TableInspection[];
  workbook?: WorkbookMetadata | null;
  /** Document formats only (txt, md, xml, docx, pdf). */
  document?: DocumentInspection | null;
  diagnostics: Diagnostic[];
  elapsed_ms: number;
  engine_version: string;
}

export interface DocumentHeading {
  level: number;
  text: string;
}

/** Text and structure of a document: counts and a capped preview only (the full text is never stored). */
export interface DocumentInspection {
  kind: 'text' | 'markdown' | 'xml' | 'docx' | 'pdf';
  extraction: 'complete' | 'partial' | 'none';
  char_count: number;
  word_count: number;
  line_count: number;
  paragraph_count: number;
  headings: DocumentHeading[];
  headings_truncated: boolean;
  table_count: number;
  page_count?: number | null;
  pages_with_text?: number | null;
  xml_root?: string | null;
  xml_element_counts: Record<string, number>;
  preview: string;
  preview_truncated: boolean;
}

export type ProjectFileStatus = 'attached' | 'inspected' | 'missing' | 'failed';

export interface ProjectFileAttach {
  grant_id: string;
}

export interface ProjectFile {
  id: string;
  project_id: string;
  grant_id: string;
  name: string;
  extension: string;
  size_bytes: number;
  sha256?: string | null;
  status: ProjectFileStatus;
  attached_at: string;
  last_inspected_at?: string | null;
  latest_inspection_id?: string | null;
}

export interface InspectRequest {
  preview_rows?: number | null;
}

export interface InspectionRecord {
  inspection_id: string;
  file_id: string;
  project_id: string;
  created_at: string;
  sha256: string;
  engine_version: string;
  changed_since_previous?: boolean | null;
  inspection: FileInspection;
}

/** Response of DELETE /projects/{pid}/files/{fid}. Not in the Pydantic models; shape taken from the task brief. */
export interface ProjectFileDetachResult {
  status: string;
}

/** `Job.result` of a succeeded file inspection job. Shape taken from the task brief. */
export interface InspectJobResult {
  inspection_id: string;
  file_id: string;
}

// ---------------------------------------------------------------- workbook x-ray (Phase 3)
// Mirrored from backend/app/models/xray.py. X-Ray analyses formula text statically;
// formulas are never evaluated.

export type ReferenceKind = 'cell' | 'range' | 'whole_column' | 'whole_row' | 'named' | 'structured' | 'external' | 'error';

export interface Reference {
  raw: string;
  kind: ReferenceKind;
  /** Target sheet; null means the formula's own sheet. */
  sheet?: string | null;
  /** Normalised A1 target without $, e.g. 'B4:F4'. */
  target?: string | null;
  external_workbook?: string | null;
}

export interface FormulaCell {
  sheet: string;
  cell: string;
  row: number;
  column: number;
  formula: string;
  /** Relative (R1C1-style) form used to compare formula patterns. */
  normalized: string;
  references: Reference[];
  functions: string[];
  is_volatile: boolean;
  has_dynamic_reference: boolean;
  has_error_literal: boolean;
}

export interface FormulaGroup {
  group_id: string;
  sheet: string;
  normalized: string;
  example_formula: string;
  orientation: 'row' | 'column' | 'single';
  range: string;
  cell_count: number;
}

export interface FormulaInconsistency {
  sheet: string;
  cell: string;
  formula: string;
  normalized: string;
  expected_normalized: string;
  expected_example_cell: string;
  expected_example_formula: string;
  direction: 'row' | 'column';
  region: string;
  matching_neighbors: number;
  differing_neighbors: number;
  finding_class: 'potential_problem';
  explanation: string;
  /** Stable key (includes both forms); used for approved exceptions. Null for records made before engine 2.0. */
  finding_key?: string | null;
  kind?: FindingKind;
  anomaly_class?: AnomalyClass | null;
  class_reason?: string | null;
  signals?: string[];
  difference?: string | null;
  position?: 'start' | 'interior' | 'end' | null;
  orthogonal_run?: number | null;
  value_kind?: string | null;
  value_text?: string | null;
}

export type AnomalyClass = 'critical' | 'high' | 'medium' | 'low' | 'informational' | 'likely_intentional';
export type FindingKind = 'formula_differs' | 'value_in_formula_run' | 'empty_in_formula_run';
export type AnalysisMode = 'fast' | 'deep';

export interface SheetSummary {
  name: string;
  state: SheetState;
  dimensions: string | null;
  formula_count: number;
  constant_cell_count: number;
  outgoing_reference_count: number;
  incoming_reference_count: number;
}

export interface SheetEdge {
  source_sheet: string;
  /** May be an external workbook label like '[1]Sheet1'. */
  target_sheet: string;
  reference_count: number;
  external: boolean;
}

export interface DependencyCycle {
  /** Qualified addresses 'Sheet!A1' forming a cycle, in order. */
  cells: string[];
}

export type BrokenReferenceReason = 'ref_error' | 'missing_sheet' | 'undefined_name' | 'external_reference' | 'out_of_bounds';

export interface BrokenReference {
  sheet: string;
  cell: string;
  formula: string;
  reason: BrokenReferenceReason;
  detail: string;
}

export interface NamedRangeCheck {
  name: string;
  value: string;
  scope: string | null;
  valid: boolean;
  reason?: string | null;
  referenced_by_count: number;
}

export interface DependencyGraphSummary {
  node_count: number;
  edge_count: number;
  formula_nodes: number;
  range_nodes: number;
  complete: boolean;
  incompleteness_reasons: string[];
}

export interface WorkbookXRay {
  file_name: string;
  sha256: string;
  sheets: SheetSummary[];
  formula_count: number;
  formulas: FormulaCell[];
  formulas_truncated: boolean;
  groups: FormulaGroup[];
  inconsistencies: FormulaInconsistency[];
  sheet_edges: SheetEdge[];
  dependency_graph: DependencyGraphSummary;
  cycles: DependencyCycle[];
  cycles_truncated: boolean;
  broken_references: BrokenReference[];
  named_ranges: NamedRangeCheck[];
  volatile_cell_count: number;
  dynamic_reference_cells: string[];
  function_usage: Record<string, number>;
  diagnostics: Diagnostic[];
  elapsed_ms: number;
  engine_version: string;
  excel_tables?: ExcelTableDef[] | null;
  /** Constants or empty cells inside formula runs (engine 2.0). */
  run_breaks?: FormulaInconsistency[];
  anomaly_summary?: AnomalySummary | null;
  analysis?: XRayAnalysisInfo | null;
  graph_coverage?: GraphCoverage | null;
  value_states?: ValueStateReport | null;
  architecture?: WorkbookArchitecture | null;
}

export interface ExcelTableDef {
  name: string;
  sheet: string;
  ref: string;
  columns: string[];
  header_rows: number;
  totals_rows: number;
}

export interface AnomalySummary {
  by_class: Record<string, number>;
  by_kind: Record<string, number>;
  unique_cells: number;
  by_sheet: Record<string, Record<string, number>>;
  note: string;
}

export interface XRayAnalysisInfo {
  mode: AnalysisMode;
  range_expansion_limit: number;
  max_expanded_cells: number;
  expanded_cells_used: number;
  budget_exhausted: boolean;
  priority_ranges: string[];
  priority_ranges_expanded: string[];
  priority_ranges_not_referenced: string[];
  max_cycles: number;
  cached_values_read: boolean;
  unknown_propagation: 'cell_level' | 'not_run';
  complete: boolean;
  incomplete_reasons: string[];
  step_seconds: Record<string, number>;
}

export interface RangeNodeInfo {
  node: string;
  sheet: string;
  range: string;
  cell_count: number;
  reason: 'above_range_limit' | 'budget_exhausted' | 'whole_column_or_row';
  referencing_formulas: number;
  formula_cells_inside: number;
}

export interface GraphCoverage {
  formula_dependencies_complete: boolean;
  formula_dependency_gaps: string[];
  cell_listing_complete: boolean;
  range_nodes_total: number;
  range_nodes: RangeNodeInfo[];
  range_nodes_truncated: boolean;
  explanation: string;
}

export interface ValueStateReport {
  cached_values_read: boolean;
  formula_cells: Record<string, number>;
  constant_cells: Record<string, number>;
  missing_cache_cells: string[];
  missing_cache_total: number;
  depends_on_unknown: number;
  depends_on_unknown_by_sheet: Record<string, number>;
  /** Cached formula values that may be stale: the formula reads a formula without a cached value (at most 5,000; absent in older records). */
  depends_on_unknown_cells?: string[];
  referenced_empty_cells: number;
  referenced_empty_examples: string[];
  propagation_complete: boolean;
  explanation: string;
}

/** 'hidden_support' only appears in records made before visibility became the separate `hidden_support` flag. */
export type SheetRole =
  | 'input' | 'configuration' | 'central_calculation' | 'intermediate_calculation' | 'output'
  | 'log_history' | 'documentation' | 'isolated' | 'hidden_support';

export interface SheetArchitecture {
  name: string;
  state: SheetState;
  role: SheetRole;
  /** null/absent in records made before roles had a confidence. */
  confidence?: 'high' | 'medium' | 'low' | null;
  hidden_support?: boolean;
  name_hint?: string | null;
  alternatives?: string[];
  evidence: string[];
  layer: number;
  formula_count: number;
  constant_count: number;
  precedent_sheets: string[];
  dependent_sheets: string[];
  betweenness: number;
  articulation_point: boolean;
}

export interface Bottleneck {
  kind: 'sheet' | 'cell' | 'range';
  ref: string;
  metric: string;
  value: number;
  explanation: string;
}

export interface WorkbookArchitecture {
  sheets: SheetArchitecture[];
  bottlenecks: Bottleneck[];
  layers: string[][];
  sheet_cycles: string[][];
  disclaimer: string;
  /** How roles and confidence are derived; empty in older records. */
  method?: string;
}

export interface FormulaPatternComparison {
  sheet: string;
  cell: string;
  exists: boolean;
  formula: string | null;
  normalized: string | null;
  column_run: string[];
  row_run: string[];
  column_majority_normalized?: string | null;
  column_majority_count: number;
  row_majority_normalized?: string | null;
  row_majority_count: number;
  differs_from_column_majority?: boolean | null;
  differs_from_row_majority?: boolean | null;
  flagged_inconsistency?: FormulaInconsistency | null;
  /** [{cell, formula, normalized}] neighbours used as evidence (max 20). */
  comparable_cells: Array<Record<string, string>>;
}

export interface FormulaChange {
  sheet: string;
  cell: string;
  left: string | null;
  right: string | null;
  pattern_changed: boolean;
}

export interface WorkbookFormulaDiff {
  left_file: string;
  right_file: string;
  left_sha256: string;
  right_sha256: string;
  sheets_added: string[];
  sheets_removed: string[];
  formulas_added: number;
  formulas_removed: number;
  formulas_changed: number;
  changes: FormulaChange[];
  changes_truncated: boolean;
  diagnostics: Diagnostic[];
}

export interface XRayRequest {
  max_formulas?: number;
  min_neighbors?: number;
  /** fast: smaller expansion budget, no cell-level unknown propagation (marked incomplete); deep: full analysis. */
  mode?: AnalysisMode;
  /** Ranges ('Sheet!A1:B20') to expand into cells first (at most 50). */
  priority_ranges?: string[];
}

/** Validation bounds from XRayRequest Field constraints. */
export const XRAY_PARAM_BOUNDS = {
  max_formulas: { min: 0, max: 1_000_000, default: 100_000 },
  min_neighbors: { min: 1, max: 100, default: 2 },
  priority_ranges: { max: 50, maxLength: 300 },
} as const;

export interface XRayRecord {
  xray_id: string;
  file_id: string;
  project_id: string;
  created_at: string;
  sha256: string;
  parameters: Required<XRayRequest>;
  xray: WorkbookXRay;
}

export interface XRayDiffRequest {
  left_file_id: string;
  right_file_id: string;
}

/** `Job.result` of a succeeded X-Ray analysis job. Shape taken from the task brief. */
export interface XRayJobResult {
  xray_id: string;
  file_id: string;
}

// ---------------------------------------------------------------- data intelligence (Phase 4)
// Mirrored from backend/app/models/data_quality.py. Heuristic checks (outliers,
// category variants, drift) are potential problems, never proof of an error.

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export interface NumericSummary {
  count: number;
  mean: number | null;
  /** Sample standard deviation (ddof=1); null when count < 2. */
  std: number | null;
  min: number | null;
  p25: number | null;
  median: number | null;
  p75: number | null;
  max: number | null;
  skewness: number | null;
  kurtosis: number | null;
  zero_count: number;
  negative_count: number;
  non_finite_count: number;
}

export interface HistogramBin {
  lower: number;
  upper: number;
  count: number;
}

export interface CategoryCount {
  value: string;
  count: number;
}

export interface ColumnQuality {
  name: string;
  inferred_type: InferredType;
  row_count: number;
  null_count: number;
  null_fraction: number;
  distinct_count: number;
  /** distinct_count / non-null count (0 when no values). */
  unique_fraction: number;
  numeric?: NumericSummary | null;
  histogram?: HistogramBin[] | null;
  top_values?: CategoryCount[] | null;
  min_length?: number | null;
  max_length?: number | null;
  date_min?: string | null;
  date_max?: string | null;
}

export type OutlierMethodName = 'iqr' | 'mad';

export interface OutlierMethod {
  method: OutlierMethodName;
  threshold: number;
}

export interface ColumnOutliers {
  column: string;
  method: OutlierMethod;
  lower_bound: number | null;
  upper_bound: number | null;
  outlier_count: number;
  outlier_row_indices: number[];
  indices_truncated: boolean;
  example_values: number[];
}

export interface DuplicateGroup {
  key: Record<string, unknown>;
  row_indices: number[];
  count: number;
}

export interface DuplicateReport {
  key_columns: string[];
  duplicate_row_count: number;
  group_count: number;
  groups: DuplicateGroup[];
  groups_truncated: boolean;
}

export interface MissingPattern {
  columns_missing: string[];
  row_count: number;
}

export type CorrelationMethod = 'pearson' | 'spearman';

export interface CorrelationMatrix {
  method: CorrelationMethod;
  columns: string[];
  /** Symmetric; null when undefined (constant column or < 3 pairs). */
  matrix: Array<Array<number | null>>;
  pair_counts: number[][];
}

export interface CategoryVariantGroup {
  column: string;
  normalized: string;
  variants: CategoryCount[];
}

export type FindingCategory =
  | 'missing_values'
  | 'duplicates'
  | 'outliers'
  | 'category_inconsistency'
  | 'constant_column'
  | 'high_cardinality'
  | 'type_mixture'
  | 'drift'
  | 'other';

export type FindingClass = 'confirmed' | 'potential_problem' | 'heuristic';

export interface QualityFinding {
  finding_id: string;
  category: FindingCategory;
  severity: Severity;
  finding_class: FindingClass;
  columns: string[];
  claim: string;
  method: string;
  evidence: Record<string, unknown>;
}

export interface DataQualityReport {
  table_id: string;
  row_count: number;
  column_count: number;
  columns: ColumnQuality[];
  missing_patterns: MissingPattern[];
  complete_row_count: number;
  duplicates: DuplicateReport;
  outliers: ColumnOutliers[];
  correlations: CorrelationMatrix[];
  category_variants: CategoryVariantGroup[];
  findings: QualityFinding[];
  thresholds: Record<string, unknown>;
  diagnostics: Diagnostic[];
  elapsed_ms: number;
  engine_version: string;
}

export interface DataQualityRequest {
  table_id: string;
  duplicate_key_columns?: string[];
  outlier_method?: OutlierMethodName;
  /** > 0; null = engine default (1.5 for IQR, 3.5 for MAD). */
  outlier_threshold?: number | null;
  correlation_methods?: CorrelationMethod[];
  /** 0..1, default 0.05 */
  missing_warn_fraction?: number;
  /** 0..1, default 0.30 */
  missing_high_fraction?: number;
}

export interface ColumnDrift {
  column: string;
  kind: 'numeric' | 'categorical';
  test: 'ks_2samp' | 'chi2_contingency' | 'none';
  statistic: number | null;
  p_value: number | null;
  /** Population Stability Index on baseline-quantile bins (numeric). */
  psi?: number | null;
  baseline_summary: Record<string, unknown>;
  current_summary: Record<string, unknown>;
  note?: string | null;
}

export interface DatasetComparison {
  baseline_table: string;
  current_table: string;
  baseline_rows: number;
  current_rows: number;
  columns_added: string[];
  columns_removed: string[];
  type_changes: Array<Record<string, string>>;
  drift: ColumnDrift[];
  alpha: number;
  findings: QualityFinding[];
  diagnostics: Diagnostic[];
}

export interface TableRef {
  file_id: string;
  table_id: string;
}

export interface DataQualityRecord {
  quality_id: string;
  project_id: string;
  file_id: string;
  table_id: string;
  created_at: string;
  sha256: string;
  /** Stored request (Pydantic dump: every field present). */
  request: Required<Omit<DataQualityRequest, 'outlier_threshold'>> & { outlier_threshold: number | null };
  report: DataQualityReport;
}

export interface DatasetCompareRequest {
  baseline: TableRef;
  current: TableRef;
  /** 0 < alpha < 1, default 0.05. */
  alpha?: number;
}

/** `Job.result` of a succeeded quality job. Shape taken from the task brief. */
export interface QualityJobResult {
  quality_id: string;
  file_id: string;
  table_id: string;
}

// ---------------------------------------------------------------- rule engine (Phase 5)
// Mirrored from backend/app/models/rules.py. Rules are a typed expression tree;
// they are never evaluated as code.

export type ScalarValue = string | number | boolean | null;

export interface ColumnRef {
  type: 'column';
  name: string;
}

export type LiteralValueType = 'auto' | 'string' | 'number' | 'boolean' | 'date' | 'datetime' | 'time';

export interface LiteralNode {
  type: 'literal';
  value: ScalarValue | ScalarValue[];
  value_type?: LiteralValueType;
}

export type FunctionName =
  | 'abs'
  | 'length'
  | 'lower'
  | 'upper'
  | 'trim'
  | 'year'
  | 'month'
  | 'day'
  | 'weekday'
  | 'hour'
  | 'minute'
  | 'date'
  | 'days_between'
  | 'hours_between'
  | 'coalesce'
  | 'round';

export interface FunctionCall {
  type: 'function';
  name: FunctionName;
  /** Max 4. */
  args: Expr[];
}

export type ArithmeticOp = '+' | '-' | '*' | '/';

export interface Arithmetic {
  type: 'arithmetic';
  op: ArithmeticOp;
  left: Expr;
  right: Expr;
}

export type CompareOp =
  | 'eq'
  | 'ne'
  | 'lt'
  | 'le'
  | 'gt'
  | 'ge'
  | 'in'
  | 'not_in'
  | 'between'
  | 'is_null'
  | 'not_null'
  | 'matches'
  | 'contains'
  | 'starts_with'
  | 'ends_with';

export interface Comparison {
  type: 'compare';
  op: CompareOp;
  left: Expr;
  /** Omitted for is_null/not_null. */
  right?: Expr | null;
  /** Upper bound for 'between' (inclusive). */
  upper?: Expr | null;
  case_sensitive?: boolean;
}

export type LogicalOp = 'and' | 'or' | 'not';

export interface Logical {
  type: 'logical';
  op: LogicalOp;
  /** 1..50 */
  args: Expr[];
}

export type Expr = ColumnRef | LiteralNode | FunctionCall | Arithmetic | Comparison | Logical;

export interface TableBinding {
  file_id: string;
  table_id: string;
}

export interface RowRule {
  kind: 'row';
  when?: Expr | null;
  condition: Expr;
}

export type AggregateFn = 'count' | 'sum' | 'mean' | 'min' | 'max' | 'distinct_count';
export type AggregateOp = 'eq' | 'ne' | 'lt' | 'le' | 'gt' | 'ge';

export interface AggregateRule {
  kind: 'aggregate';
  /** Row filter applied before grouping. */
  when?: Expr | null;
  group_by?: string[];
  aggregate: AggregateFn;
  /** Required except for count. */
  column?: string | null;
  op: AggregateOp;
  value: number;
}

export interface UniqueRule {
  kind: 'unique';
  columns: string[];
  ignore_nulls?: boolean;
}

export interface ReferenceRule {
  kind: 'reference';
  columns: string[];
  reference: TableBinding;
  reference_columns: string[];
}

export type RuleBody = RowRule | AggregateRule | UniqueRule | ReferenceRule;
export type RuleKind = RuleBody['kind'];
export type ConstraintKind = 'hard' | 'soft';

export interface RuleCreate {
  name: string;
  description?: string;
  binding: TableBinding;
  constraint?: ConstraintKind;
  priority?: number;
  severity?: Severity;
  weight?: number;
  enabled?: boolean;
  tags?: string[];
  body: RuleBody;
}

export interface RuleUpdate {
  name?: string | null;
  description?: string | null;
  binding?: TableBinding | null;
  constraint?: ConstraintKind | null;
  priority?: number | null;
  severity?: Severity | null;
  weight?: number | null;
  enabled?: boolean | null;
  tags?: string[] | null;
  body?: RuleBody | null;
}

export interface Rule extends Required<Omit<RuleCreate, 'body'>> {
  body: RuleBody;
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
  explanation: string;
}

/** Field bounds from backend/app/models/rules.py (and the compiler's function arity table). */
export const RULE_BOUNDS = {
  name: { min: 1, max: 200 },
  description: { max: 4000 },
  priority: { min: 0, max: 10_000, default: 100 },
  tags: { max: 20 },
  logicalArgs: { min: 1, max: 50 },
  functionArgs: { max: 4 },
  groupBy: { max: 10 },
  uniqueColumns: { min: 1, max: 10 },
  referenceColumns: { min: 1, max: 5 },
  columnName: { min: 1, max: 255 },
} as const;

export interface Violation {
  row_index: number | null;
  group?: Record<string, unknown> | null;
  values: Record<string, unknown>;
}

export type RuleResultStatus = 'passed' | 'violated' | 'error' | 'skipped';

export interface RuleResult {
  rule_id: string;
  rule_version: number;
  rule_name: string;
  constraint: ConstraintKind;
  severity: string;
  status: RuleResultStatus;
  evaluated_count: number;
  violation_count: number;
  penalty: number;
  violations: Violation[];
  violations_truncated: boolean;
  explanation: string;
  /** {code, message} when status=error. */
  error?: Record<string, unknown> | null;
  elapsed_ms: number;
}

export interface RuleRunRequest {
  /** Empty = all enabled rules. */
  rule_ids?: string[];
}

export interface RuleRun {
  run_id: string;
  project_id: string;
  created_at: string;
  /** Ordered by priority, then name (server order). */
  results: RuleResult[];
  hard_violations: number;
  soft_penalty: number;
  rules_passed: number;
  rules_violated: number;
  rules_errored: number;
  /** file_id -> sha256 of the data evaluated. */
  data_fingerprints: Record<string, string>;
}

/** GET /projects/{pid}/rules/runs item (RuleRunSummary in backend/app/api/rules.py). */
export interface RuleRunSummary {
  run_id: string;
  created_at: string;
  hard_violations: number;
  soft_penalty: number;
  rules_passed: number;
  rules_violated: number;
  rules_errored: number;
}

/** Response of DELETE /projects/{pid}/rules/{rule_id} (RuleDeleted in backend/app/api/rules.py). */
export interface RuleDeleted {
  status: 'deleted';
}

export interface RuleTemplate {
  template_id: string;
  name: string;
  description: string;
  parameters_schema: Record<string, unknown>;
  example: RuleCreate;
}

/** `Job.result` of a succeeded rule run job. Shape taken from the task brief. */
export interface RuleRunJobResult {
  run_id: string;
}

// ---------------------------------------------------------------- review center (Phase 6)
// Mirrored from backend/app/models/reviews.py and backend/app/storage/reviews_store.py.
// Imported review content is untrusted data: render it as plain text only.

export type VerificationStatus =
  | 'CONFIRMED'
  | 'CONTRADICTED'
  | 'PARTIALLY_CONFIRMED'
  | 'NOT_VERIFIABLE'
  | 'REQUIRES_HUMAN_REVIEW'
  | 'PENDING';

export type ExportMode = 'full_file' | 'selected_worksheets' | 'selected_tables' | 'metadata_only' | 'anonymized' | 'findings_only';

export type ExportFormat = 'json' | 'markdown' | 'zip';

export interface MethodDescriptor {
  method_id: string;
  version: string;
  title: string;
  description: string;
  parameters_schema: Record<string, unknown>;
  applicable_categories: string[];
  status: 'available' | 'planned';
}

export interface ReviewExportRequest {
  mode: ExportMode;
  format: ExportFormat;
  /** Sources to describe. Empty means no sources (never "all files"). */
  project_file_ids: string[];
  include_sheets: string[];
  include_tables: string[];
  max_rows_per_table: number;
  anonymize_columns: string[];
  questions: string[];
  /** Scheduling models whose current results are included (employee names withheld). */
  schedule_model_ids?: string[];
  /** Stored results to include (provenance, metrics, findings); the case's pinned results are added. */
  result_ids?: string[];
  /** Analytical case the package is built for; its version is pinned. */
  case_id?: string | null;
  case_version?: number | null;
  /** Saved optimization models to include (not allowed in anonymized and findings_only modes). */
  optimization_model_ids?: string[];
  /** Must be true for the export job; preview accepts false. */
  user_confirmed_contents: boolean;
}

export const REVIEW_EXPORT_BOUNDS = { max_rows_per_table: { min: 0, max: 100_000 }, questions: { max: 100 } } as const;

export interface ReviewExportPreview {
  mode: ExportMode;
  included: string[];
  excluded: string[];
  privacy_notice: string;
  estimated_size_bytes: number;
}

export interface ReviewExport {
  review_id: string;
  project_id: string;
  round: number;
  created_at: string;
  mode: ExportMode;
  format: ExportFormat;
  file_name: string;
  sha256: string;
  size_bytes: number;
}

/** A stored export (review package or verification response). Its export id is `review_id`. */
export interface ReviewExportRecord extends ReviewExport {
  document_type: 'review_package' | 'verification_response';
  related_import_id: string | null;
  source_file_ids: string[];
  source_hashes: Record<string, string>;
  included: string[];
  excluded: string[];
}

export interface RejectedFinding {
  index: number;
  finding_id: string | null;
  errors: string[];
}

export interface IgnoredMember {
  member: string;
  reason: string;
}

export interface ReviewImport {
  import_id: string;
  project_id: string;
  review_id: string;
  linked_export: boolean;
  reviewer_provider: string;
  reviewer: Record<string, unknown>;
  round: number;
  protocol_version: string;
  imported_at: string;
  raw_sha256: string;
  raw_file_name: string;
  finding_count: number;
  rejected_findings: RejectedFinding[];
  warnings: string[];
  project_mismatch_accepted: boolean;
  has_markdown_report: boolean;
}

/** POST /reviews/imports and GET /reviews/imports/{id} (backend/app/storage/review_loop.py). */
export interface ReviewImportDetail extends ReviewImport {
  kind: 'structured' | 'markdown_only';
  linked_export_id?: string | null;
  /** Reviewer's markdown report, verbatim. Untrusted: render as plain text only. */
  markdown_text?: string | null;
  ignored_members: IgnoredMember[];
}

/** GET /reviews/compare (review_protocol/compare.py): two alternative analyses side by side. */
export interface FindingRef {
  key: string;
  finding_id: string;
  claim: string;
  category: string | null;
  severity: string | null;
  status: VerificationStatus;
}

export interface FindingPair {
  a: FindingRef;
  b: FindingRef;
  basis: 'same_location' | 'same_method' | 'similar_wording';
  similarity?: number | null;
  status: 'agreement' | 'conflict' | 'severity_differs' | 'unresolved';
  explanation: string;
}

export interface ReviewComparison {
  import_a: string;
  import_b: string;
  provider_a: string | null;
  provider_b: string | null;
  pairs: FindingPair[];
  only_in_a: FindingRef[];
  only_in_b: FindingRef[];
  counts: Record<string, number>;
  limitations: string[];
}

/** Body of POST /reviews/imports (review_loop.ReviewImportRequest). */
export interface ReviewImportRequest {
  grant_id: string;
  accept_project_mismatch: boolean;
  attach_to_review_id: string | null;
}

/** GET /reviews/imports/{id}/raw (review_loop.ReviewRawContent). */
export interface ReviewImportRaw {
  media_type: string;
  text: string | null;
  size_bytes: number;
  sha256: string;
}

export interface Finding {
  id: string;
  import_id: string;
  finding_id: string;
  origin: 'external' | 'internal';
  reviewer_provider: string | null;
  round: number;
  category: string | null;
  severity: string | null;
  finding_type: string | null;
  confidence: string | null;
  /** Verbatim reviewer wording (untrusted). */
  claim: string;
  location: Record<string, unknown>;
  evidence: unknown[];
  reasoning?: string | null;
  suggested_method?: string | null;
  suggested_parameters: Record<string, unknown>;
  requires_human_review?: boolean | null;
  independently_verifiable?: boolean | null;
  raw: Record<string, unknown>;
  current_status: VerificationStatus;
  latest_verification_id?: string | null;
}

export interface EvidenceItem {
  description: string;
  location?: Record<string, unknown> | null;
  values?: unknown;
}

export interface VerificationRecord {
  verification_id: string;
  finding_key: string;
  finding_id: string;
  method_id: string | null;
  method_version: string | null;
  parameters: Record<string, unknown>;
  tested_proposition: string | null;
  status: VerificationStatus;
  status_reason: string;
  criteria?: Record<string, unknown> | null;
  evidence: EvidenceItem[];
  calculation_details: Record<string, unknown>;
  data_references: Record<string, unknown>[];
  limitations: string[];
  additional_requirements: string[];
  decided_by: 'system' | 'user';
  created_at: string;
}

export interface VerifyRequest {
  method_id?: string | null;
  parameters?: Record<string, unknown> | null;
}

export type DecisionKind = 'accept' | 'reject' | 'defer' | 'assign_method' | 'override_status' | 'note';

export interface UserDecision {
  decision_id: string;
  finding_key: string;
  decision: DecisionKind;
  payload: Record<string, unknown>;
  note?: string | null;
  created_at: string;
}

export interface UserDecisionCreate {
  decision: DecisionKind;
  payload: Record<string, unknown>;
  note?: string | null;
}

export const DECISION_NOTE_MAX = 5000;

/** GET /reviews/findings/{key} (review_loop.FindingDetail); lists are oldest first. */
export interface FindingDetail {
  finding: Finding;
  verifications: VerificationRecord[];
  decisions: UserDecision[];
}

export interface FindingFilters {
  status?: VerificationStatus | '';
  severity?: string;
  category?: string;
  provider?: string;
  round?: number | '';
  import_id?: string;
}

/** `Job.result` of verify-all (review_loop: {import_id, verified, by_status}). */
export interface VerifyAllResult {
  verified: number;
  by_status: Partial<Record<VerificationStatus, number>>;
}

/** Body of POST /reviews/imports/{id}/verification-response (empty finding_keys = every verified finding). */
export interface VerificationResponseRequest {
  format: ExportFormat;
  finding_keys: string[];
}

export type ReviewHistoryType = 'export' | 'import' | 'verification' | 'decision' | 'verification_response';

/** GET /reviews/history item (review_loop.ReviewHistoryEvent), chronological. */
export interface ReviewHistoryEvent {
  type: ReviewHistoryType;
  id: string;
  round: number | null;
  created_at: string;
  summary: Record<string, unknown>;
}

/** GET /reviews/internal-findings item (review_loop.InternalFinding). */
export interface InternalFinding {
  finding_id: string;
  engine: string;
  category: string;
  severity: string;
  finding_class: string;
  location: Record<string, unknown>;
  claim: string;
  evidence: unknown[];
  method?: string | null;
  source_id?: string | null;
}
