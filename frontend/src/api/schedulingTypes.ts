/**
 * Scheduling contracts, hand-mirrored from backend/app/models/scheduling.py and
 * backend/app/storage/schedule_store.py (see ADR-006 amendment: generation is planned).
 */

export interface ShiftType {
  id: string;
  name: string;
  start: string;
  end: string;
  workload_weight: number;
  required_qualifications: string[];
  tags: string[];
}

export interface DayRange {
  from_day: number;
  to_day: number;
}

export interface SchedEmployee {
  id: string;
  name: string;
  team?: string | null;
  fte: number;
  qualifications: string[];
  absences: DayRange[];
  min_shifts?: number | null;
  max_shifts?: number | null;
  max_consecutive_days?: number | null;
  avoid_shift_ids: string[];
  historical_load: number;
}

export interface Demand {
  shift_id: string;
  min_staff: number;
  max_staff?: number | null;
  weekdays?: number[] | null;
  days?: number[] | null;
}

export interface SchedAssignment {
  employee_id: string;
  day: number;
  shift_id: string;
}

export interface SchedLock {
  employee_id: string;
  day: number;
  shift_id?: string | null;
}

export interface SchedulingRules {
  min_rest_hours: number;
  max_consecutive_days: number;
  weekend_days: number[];
}

export interface FairnessPolicy {
  load_balance: number;
  max_deviation: number;
  weekend_balance: number;
  tag_balance: Record<string, number>;
  preferences: number;
  stability: number;
  overstaffing: number;
  include_history: boolean;
}

export interface SchedulingProblem {
  name: string;
  start_date: string;
  days: number;
  shifts: ShiftType[];
  employees: SchedEmployee[];
  demand: Demand[];
  rules: SchedulingRules;
  fairness: FairnessPolicy;
  locks: SchedLock[];
  baseline?: SchedAssignment[] | null;
}

export type ScenarioChange =
  | { kind: 'absence'; employee_id: string; from_day: number; to_day: number }
  | { kind: 'remove_employee'; employee_id: string }
  | { kind: 'add_employee'; employee: SchedEmployee }
  | { kind: 'demand_delta'; shift_id?: string | null; delta: number }
  | { kind: 'set_fte'; employee_id: string; fte: number };

export interface SchedScenario {
  id: string;
  name: string;
  changes: ScenarioChange[];
}

export interface SolverOptions {
  time_limit_seconds: number;
  random_seed: number;
  workers: number;
}

export type SolveStatus = 'optimal' | 'feasible' | 'infeasible' | 'unknown' | 'cancelled';
export type RiskSeverity = 'critical' | 'high' | 'medium' | 'low' | 'informational';

export interface SchedConflict {
  code: string;
  message: string;
  source: 'precheck' | 'solver_core';
  day?: number | null;
  shift_id?: string | null;
  employee_id?: string | null;
}

export interface HardViolation {
  code: string;
  message: string;
  employee_id?: string | null;
  day?: number | null;
  shift_id?: string | null;
}

export interface CoverageCell {
  day: number;
  shift_id: string;
  required: number;
  maximum: number | null;
  assigned: number;
  eligible: number;
}

export interface EmployeeMetrics {
  employee_id: string;
  name: string;
  team: string | null;
  fte: number;
  available_days: number;
  shifts: number;
  hours: number;
  weighted_load: number;
  historical_load: number;
  target_load: number;
  deviation: number;
  weekend_shifts: number;
  weekend_target: number;
  tag_counts: Record<string, number>;
  avoided_assignments: number;
  longest_run: number;
  changed_from_baseline: number | null;
}

export interface FairnessSummary {
  total_weighted_load: number;
  mean_abs_deviation: number;
  max_abs_deviation: number;
  load_per_fte_gap: number;
  gini: number;
  weekend_gap: number;
  tag_gaps: Record<string, number>;
  preference_violations: number;
  changes_from_baseline: number | null;
}

export interface RiskItem {
  id: string;
  category: 'feasibility' | 'capacity' | 'fairness' | 'dependency' | 'resilience' | 'data';
  severity: RiskSeverity;
  kind: 'existing_defect' | 'potential_risk';
  title: string;
  description: string;
  evidence: string[];
  mitigation: string;
  affected: string[];
}

export type OptimisationQuality = "proven_optimal" | "optimised" | "partially_optimised" | "not_optimised";

export interface OptimisationPhase {
  name: "construction" | "feasibility_search" | "local_search" | "cp_sat_polish";
  seconds: number;
  objective?: number | null;
  outcome: string;
}

export interface OptimisationReport {
  quality: OptimisationQuality;
  objective: number | null;
  lower_bound: number | null;
  gap_percent: number | null;
  construction_objective?: number | null;
  phases: OptimisationPhase[];
  deterministic: boolean;
  explanation: string;
}

export interface ScheduleResult {
  status: SolveStatus;
  status_explanation: string;
  objective: number | null;
  best_bound: number | null;
  wall_time_seconds: number;
  assignments: SchedAssignment[];
  employees: EmployeeMetrics[];
  fairness: FairnessSummary | null;
  coverage_shortfalls: CoverageCell[];
  tight_cells: number;
  conflicts: SchedConflict[];
  hard_violations: HardViolation[];
  risks: RiskItem[];
  notes: string[];
  optimisation?: OptimisationReport | null;
}

export interface ResilienceEntry {
  employee_id: string;
  name: string;
  feasible_without: boolean | null;
  status: SolveStatus;
}

export interface ScenarioResult {
  scenario_id: string;
  name: string;
  changes: ScenarioChange[];
  warnings: string[];
  result: ScheduleResult;
}

export interface ScheduleRunRequest {
  problem: SchedulingProblem;
  scenarios: SchedScenario[];
  solver: SolverOptions;
  analyze_resilience: boolean;
}

export interface ScheduleRun {
  id: string;
  project_id: string;
  created_at: string;
  problem_name: string;
  problem_fingerprint: string;
  request: ScheduleRunRequest;
  baseline: ScheduleResult;
  scenarios: ScenarioResult[];
  resilience: ResilienceEntry[] | null;
}

export interface ScheduleRunSummary {
  id: string;
  created_at: string;
  problem_name: string;
  problem_fingerprint: string;
  status: SolveStatus;
  scenario_count: number;
  max_abs_deviation: number | null;
}

export interface PrecheckReport {
  conflicts: SchedConflict[];
  total_required_shifts: number;
  total_available_shift_capacity: number;
  tight_cells: number;
  risks: RiskItem[];
}

export interface ScheduleModelBody {
  name: string;
  problem: SchedulingProblem;
  scenarios: SchedScenario[];
}

export interface ScheduleModel extends ScheduleModelBody {
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
  /** Set when imported from a workbook; read-only. */
  source?: import('./scheduleImportTypes').ImportProvenance | null;
}

export interface ScheduleModelSummary {
  id: string;
  name: string;
  version: number;
  updated_at: string;
  employees: number;
  shifts: number;
  days: number;
}
