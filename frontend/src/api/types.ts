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

export interface SystemInfo {
  version: string;
  python_version: string;
  platform: string;
  data_dir: string;
  started_at: string;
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

export type FileFormat = 'xlsx' | 'xlsm' | 'csv' | 'tsv' | 'json' | 'ndjson' | 'parquet';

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
  formulas_without_cached_value: number;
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
  diagnostics: Diagnostic[];
  elapsed_ms: number;
  engine_version: string;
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
}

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
}

/** Validation bounds from XRayRequest Field constraints. */
export const XRAY_PARAM_BOUNDS = {
  max_formulas: { min: 0, max: 1_000_000, default: 100_000 },
  min_neighbors: { min: 1, max: 100, default: 2 },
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
