/** Mirrors backend/app/models/exports.py (universal analysis export). */

export type ExportFormat = 'pdf' | 'xlsx' | 'csv' | 'json' | 'html' | 'png' | 'svg';
export type ExportMode = 'full' | 'view';
export type ExportModule =
  | 'workbook_xray' | 'data_studio' | 'rule_builder' | 'statistics_lab' | 'simulation_lab' | 'optimization_lab'
  | 'graph_studio' | 'scheduling_lab' | 'comparison_studio' | 'report_studio' | 'model_studio' | 'review_center';
export type SourceKind = 'xray' | 'result' | 'quality' | 'rule_run' | 'schedule_run' | 'review_findings' | 'report';
export type ScalarValue = string | number | boolean | null;

export interface ExportSource {
  kind: SourceKind;
  file_id?: string | null;
  table_id?: string | null;
  result_id?: string | null;
  run_id?: string | null;
  report_id?: string | null;
}

export type ViewOp = 'eq' | 'ne' | 'in' | 'contains' | 'gte' | 'lte' | 'is_null' | 'not_null';

export interface ViewFilter {
  column: string;
  op: ViewOp;
  value?: ScalarValue;
  values?: ScalarValue[] | null;
}

export interface ViewSort {
  column: string;
  desc?: boolean;
}

/** The on-screen state of one table: same rules in frontend/src/lib/exportView.ts and the backend. */
export interface ExportView {
  /** Id of the table in the export document. */
  table: string;
  filters?: ViewFilter[];
  search?: string | null;
  search_columns?: string[];
  sort?: ViewSort[];
  /** The on-screen selection (key column values); null or absent = no selection. */
  row_keys?: string[] | null;
  key_column?: string | null;
  columns?: string[] | null;
  /** How the screen describes the view (stated in the export). */
  description?: string;
}

export interface AnalysisExportRequest {
  module: ExportModule;
  source: ExportSource;
  mode?: ExportMode;
  format?: ExportFormat;
  view?: ExportView | null;
  chart_id?: string | null;
}

export interface AnalysisExportRecord {
  id: string;
  project_id: string;
  module: ExportModule;
  module_label: string;
  source: ExportSource;
  source_label: string;
  source_file_name: string | null;
  source_file_sha256: string | null;
  source_sha256: string;
  format: ExportFormat;
  mode: ExportMode;
  view: ExportView | null;
  settings: Record<string, unknown>;
  created_at: string;
  status: 'completed';
  file_name: string;
  suggested_file_name: string;
  media_type: string;
  size_bytes: number;
  output_sha256: string;
  analysis_complete: boolean;
  rows_exported: number | null;
  rows_total: number | null;
  warnings: number;
  notes: string[];
}

export interface ExportFormatInfo {
  format: ExportFormat;
  label: string;
  description: string;
  needs_chart: boolean;
}

export interface ExportCapabilities {
  modules: Record<string, string>;
  formats: ExportFormatInfo[];
  modes: Record<string, string>;
}

/** `Job.result` of a succeeded analysis.export job. */
export interface AnalysisExportJobResult {
  export_id: string;
  file_name: string;
  size_bytes: number;
}
