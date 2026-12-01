/** Change-impact analysis of a scheduling model (mirrors backend app/models/schedule_impact.py). */
import type { RiskItem, ScenarioChange } from './schedulingTypes';

export type ImpactBasis = 'model' | 'derived_from_demand' | 'solved_run' | 'workbook';

export interface ScheduleImpactRequest {
  changes: ScenarioChange[];
  run_id?: string | null;
  include_workbook?: boolean;
}

export type QualStatus = 'ok' | 'no_reserve' | 'none' | 'unused';

export interface QualificationCoverage {
  qualification: string;
  shifts: string[];
  peak_daily_need: number;
  holders_before: number;
  holders_after: number;
  status_before: QualStatus;
  status_after: QualStatus;
  teams_after: Record<string, number>;
}

export interface CompositionImpact {
  employees_before: number;
  employees_after: number;
  teams: { team: string | null; before: number; after: number }[];
  qualifications: QualificationCoverage[];
  changed_qualifications: string[];
}

export interface ShiftCapacity {
  shift_id: string;
  required_before: number;
  required_after: number;
  eligible_person_days_before: number;
  eligible_person_days_after: number;
  tight_cells_before: number;
  tight_cells_after: number;
  impossible_cells_before: number;
  impossible_cells_after: number;
}

export interface CapacityImpact {
  basis: ImpactBasis;
  required_shifts_before: number;
  required_shifts_after: number;
  capacity_before: number;
  capacity_after: number;
  available_person_days_before: number;
  available_person_days_after: number;
  utilisation_before: number | null;
  utilisation_after: number | null;
  tight_cells_before: number;
  tight_cells_after: number;
  impossible_cells_before: number;
  impossible_cells_after: number;
  daily_capacity_conflicts_before: number;
  daily_capacity_conflicts_after: number;
  shifts: ShiftCapacity[];
}

export interface RotationItem {
  key: string;
  label: string;
  slots_before: number;
  slots_after: number;
  eligible_people_before: number;
  eligible_people_after: number;
  eligible_fte_before: number;
  eligible_fte_after: number;
  per_fte_per_4_weeks_before: number | null;
  per_fte_per_4_weeks_after: number | null;
  interval_weeks_before: number | null;
  interval_weeks_after: number | null;
}

export interface PersonFairness {
  employee_id: string;
  status: 'unchanged' | 'changed' | 'added' | 'removed';
  fte_before: number | null;
  fte_after: number | null;
  share_before: number | null;
  share_after: number | null;
  demand_target_before: number | null;
  demand_target_after: number | null;
  run_load?: number | null;
  run_deviation_before?: number | null;
  run_deviation_after?: number | null;
}

export interface FairnessImpact {
  basis: ImpactBasis[];
  demand_workload_before: number;
  demand_workload_after: number;
  target_per_fte_before: number | null;
  target_per_fte_after: number | null;
  run_id: string | null;
  run_note: string | null;
  largest_shift_in_target: number | null;
  persons: PersonFairness[];
}

export type DependentKind =
  | 'range_ends_at_last_person' | 'range_extends_past_block' | 'partial_block' | 'whole_lines'
  | 'per_person_family' | 'specific_person' | 'indirect';

export interface FormulaDependent {
  kind: DependentKind;
  sheet: string;
  formula_cells: number;
  families: number;
  person_lines_read: number;
  example_cell: string;
  example_formula: string;
  counts_people: boolean;
  level: number;
  affects: ('add_employee' | 'remove_employee' | 'absence')[];
  explanation: string;
}

export interface WorkbookImpact {
  basis: ImpactBasis;
  status: 'analysed' | 'not_available' | 'skipped';
  reason?: string | null;
  file_id?: string | null;
  file_name?: string | null;
  sha256?: string | null;
  sheet?: string | null;
  layout?: string | null;
  person_block?: string | null;
  person_lines: number;
  last_person_line?: number | null;
  formulas_scanned: number;
  dependents: FormulaDependent[];
  removed_lines: Record<string, number>;
  reads_of_removed_lines: number;
  seconds: number;
  notes: string[];
}

export interface ScheduleImpactReport {
  model_name: string;
  changes: ScenarioChange[];
  applied_warnings: string[];
  composition: CompositionImpact;
  capacity: CapacityImpact;
  rotation: { basis: ImpactBasis; explanation: string; items: RotationItem[] };
  fairness: FairnessImpact;
  workbook: WorkbookImpact;
  risks: RiskItem[];
  summary: string[];
}

export interface ScheduleImpactRecord {
  impact_id: string;
  project_id: string;
  model_id: string;
  created_at: string;
  problem_fingerprint: string;
  request: ScheduleImpactRequest;
  report: ScheduleImpactReport;
}

export interface ScheduleFileLink {
  model_id: string;
  model_name: string;
  model_version: number;
  sheet: string;
  range: string;
  layout: string;
  imported_sha256: string;
  latest_inspection_sha256: string | null;
  latest_inspection_at: string | null;
  status: 'unchanged' | 'changed' | 'not_inspected';
}
