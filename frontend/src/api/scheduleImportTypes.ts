/** Schedule import contracts (mirror backend/app/models/schedule_import.py). */
import type { ShiftType } from './schedulingTypes';

export type ImportLayout = 'people_rows' | 'days_rows' | 'long_list';
export type ValueKind = 'shift' | 'absence' | 'off' | 'ignore' | 'unknown';
export type DecisionKind = Exclude<ValueKind, 'unknown'>;

export interface GridAxis {
  kind: 'dates' | 'day_numbers';
  index: number;
  first: number;
  last: number;
  start_date: string | null;
  end_date: string | null;
  source_days: number;
  span_days: number;
  weekdays_present: number[];
  gaps: number;
  duplicate_days: number;
  suggested_start: string | null;
}

export interface PersonCandidate {
  index: number;
  label: string;
  filled_cells: number;
  unknown_cells: number;
  empty_cells: number;
  suggested_include: boolean;
  note: string | null;
}

export interface ValueSuggestion {
  value: string;
  count: number;
  kind: ValueKind;
  confidence: number;
  needs_confirmation: boolean;
  reason: string;
  shift_name: string | null;
  start: string | null;
  end: string | null;
}

export interface GridCandidate {
  candidate_id: string;
  sheet: string;
  sheet_state: 'visible' | 'hidden' | 'veryHidden';
  layout: ImportLayout;
  axis: GridAxis;
  label_index: number;
  value_column: number | null;
  range: string;
  people: PersonCandidate[];
  values: ValueSuggestion[];
  values_truncated: boolean;
  empty_cells: number;
  unknown_cells: number;
  formula_cells: number;
  confidence: number;
  evidence: string[];
  uncertainties: string[];
}

export interface ScheduleImportProposal {
  file_id: string;
  file_name: string;
  sha256: string;
  candidates: GridCandidate[];
  warnings: string[];
  seconds: number;
}

export interface ValueDecision {
  value: string;
  kind: DecisionKind;
  shift_id: string | null;
  confirmed: boolean;
}

export interface PersonDecision {
  index: number;
  include: boolean;
  name?: string | null;
  fte: number;
  qualifications: string[];
}

export interface ScheduleImportRequest {
  sha256: string;
  candidate_id: string;
  model_name: string;
  start_date: string | null;
  start_date_confirmed: boolean;
  empty_means: 'off' | 'unknown';
  empty_confirmed: boolean;
  people: PersonDecision[];
  values: ValueDecision[];
  shifts: ShiftType[];
  shift_times_confirmed: boolean;
  derive_demand: boolean;
  absence_register?: AbsenceRegister | null;
}

/** A separate absence register in the same workbook: one row per absence. */
export interface AbsenceRegister {
  sheet: string;
  header_row: number;
  person_column: string;
  from_column: string;
  to_column: string | null;
  kind_column: string | null;
  kinds: string[] | null;
  confirmed: boolean;
}

export interface GridGeometry {
  axis_kind: 'dates' | 'day_numbers';
  axis_index: number;
  axis_first: number;
  axis_last: number;
  label_index: number;
  value_column: number | null;
  person_indexes: number[];
  employee_index: Record<string, number>;
}

export interface ImportProvenance {
  file_id: string;
  file_name: string;
  sha256: string;
  sheet: string;
  range: string;
  layout: ImportLayout;
  geometry?: GridGeometry | null;
  empty_means: 'off' | 'unknown';
  demand_derived: boolean;
  decisions: ValueDecision[];
}

export interface ScheduleImportReport {
  employees: number;
  days: number;
  source_days: number;
  days_not_in_source: number;
  assignments: number;
  absence_days: number;
  off_cells: number;
  ignored_cells: number;
  unknown_cells: number;
  demand_rows: number;
  warnings: string[];
  original_unchanged: boolean;
  absence_register?: Record<string, unknown> | null;
}

export interface AppliedImport {
  model_id: string;
  applied_at: string;
  candidate_id: string;
  report: ScheduleImportReport;
  provenance: ImportProvenance;
}

export interface ScheduleImportRecord {
  import_id: string;
  project_id: string;
  file_id: string;
  created_at: string;
  proposal: ScheduleImportProposal;
  applied: AppliedImport[];
}

export interface ScheduleImportResult {
  import_id: string;
  model_id: string;
  report: ScheduleImportReport;
  provenance: ImportProvenance;
}
