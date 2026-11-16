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
