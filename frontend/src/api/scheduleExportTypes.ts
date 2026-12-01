/** Schedule export contracts (mirror backend/app/models/schedule_export.py). */
import type { FeaturePreservation } from './structureTypes';

export type ExportMode = 'new_workbook' | 'write_back';

export interface ScheduleExportRequest {
  run_id: string;
  result: string;
  mode: ExportMode;
  model_id?: string | null;
  accept_losses?: boolean;
  blocked_export_id?: string | null;
}

export interface WritebackPlan {
  sheet: string;
  sheet_state: string;
  range: string;
  target_cells: number;
  cells_to_change: number;
  cells_unchanged: number;
  formula_cells_skipped: number;
  absence_cells_kept: number;
  ignored_cells_kept: number;
  unwritable_cells: number;
  unwritable_reasons: string[];
  employees_not_in_workbook: string[];
  employees_without_result: string[];
  shift_codes: Record<string, string>;
  off_code: string | null;
  notes: string[];
}

export interface ExportValidation {
  reopened: boolean;
  sheets: string[];
  cells_checked: number;
  mismatches: number;
  mismatch_examples: string[];
  independent_cells_checked: number;
  independent_mismatches: number;
  independent_examples: string[];
  ok: boolean;
}

export interface ScheduleExportRecord {
  export_id: string;
  project_id: string;
  run_id: string;
  result: string;
  mode: ExportMode;
  created_at: string;
  status: 'written' | 'blocked';
  file_name: string | null;
  sha256: string | null;
  size_bytes: number | null;
  model_id?: string | null;
  accepted_losses_of?: string | null;
  source_file_id?: string | null;
  source_sha256?: string | null;
  plan?: WritebackPlan | null;
  preservation?: FeaturePreservation | null;
  validation?: ExportValidation | null;
  original_unchanged?: boolean | null;
  recalculate_on_open?: boolean | null;
  warnings: string[];
  summary: string;
}
