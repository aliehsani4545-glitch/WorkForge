/** Mirrors backend/app/models/optimization.py (Optimization Lab contracts). */

export type VarKind = 'continuous' | 'integer' | 'binary';
export type Sense = 'le' | 'ge' | 'eq';
export type ObjSense = 'minimize' | 'maximize';

export interface SetMember {
  id: string;
  label?: string | null;
}
export interface IndexSet {
  name: string;
  label?: string | null;
  members: SetMember[];
}
export interface VariableDef {
  name: string;
  label?: string | null;
  kind: VarKind;
  /** null = unbounded. */
  lower: number | null;
  upper: number | null;
  index_sets: string[];
}
export interface Term {
  var: string;
  coef: number;
}
export interface ConstraintDef {
  name: string;
  label?: string | null;
  group?: string | null;
  terms: Term[];
  sense: Sense;
  rhs: number;
  kind: 'hard' | 'soft';
  weight: number;
  penalty: 'per_unit' | 'per_violation';
}
export interface AllDifferentDef {
  name: string;
  vars: string[];
}
export interface ObjectiveDef {
  name: string;
  label?: string | null;
  sense: ObjSense;
  terms: Term[];
  constant: number;
  weight: number;
  priority: number;
}
export interface OptimizationModel {
  name: string;
  description: string;
  sets: IndexSet[];
  variables: VariableDef[];
  constraints: ConstraintDef[];
  all_different: AllDifferentDef[];
  objectives: ObjectiveDef[];
  multi_objective: 'weighted_sum' | 'lexicographic';
  lexicographic_tolerance: number;
  penalty_priority: number | null;
}

export type Backend = 'auto' | 'cp_sat' | 'glop' | 'pdlp' | 'scip' | 'cbc' | 'highs';
export interface SolverSettings {
  backend: Backend;
  time_limit_seconds: number;
  deterministic: boolean;
  random_seed: number;
  workers: number;
  relative_gap: number;
  mode: 'optimize' | 'first_feasible';
}
export interface ParametricStudy {
  target: 'rhs' | 'objective_coef' | 'lower_bound' | 'upper_bound';
  constraint?: string | null;
  objective?: string | null;
  var?: string | null;
  values: number[];
}
export interface AnalysisOptions {
  diagnose_infeasibility: boolean;
  conflict_time_limit_seconds: number;
  max_conflict_constraints: number;
  sensitivity: boolean;
  parametric: ParametricStudy[];
  alternatives: number;
  alternative_tolerance: number;
  baseline: Record<string, number> | null;
  tradeoff?: TradeoffStudy | null;
}
export interface TradeoffStudy { primary: string; secondary: string; points: number }
export interface TradeoffPoint {
  index: number; secondary_limit: number | null; status: string; primary: number | null; secondary: number | null;
  proven_optimal: boolean; verified: boolean; dominated: boolean;
}
export interface TradeoffResult {
  primary: string; secondary: string; primary_sense: 'minimize' | 'maximize'; secondary_sense: 'minimize' | 'maximize';
  points: TradeoffPoint[]; notes: string[];
}
export interface OptimizeRequest {
  model: OptimizationModel;
  solver: SolverSettings;
  analysis: AnalysisOptions;
  model_id?: string | null;
  model_version?: number | null;
}

export type SolveStatus = 'optimal' | 'feasible' | 'infeasible' | 'unbounded' | 'unknown';
export type QualityLabel = 'optimal' | 'approximate' | 'feasible' | 'heuristic' | 'infeasible' | 'unbounded' | 'no_solution';

export interface Quality {
  label: QualityLabel;
  proven_optimal: boolean;
  optimality_proven: boolean;
  approximate: boolean;
  heuristic: boolean;
  time_limited: boolean;
  feasibility_verified: boolean;
}
export interface ObjectiveValue {
  name: string;
  label: string | null;
  sense: ObjSense;
  weight: number;
  priority: number;
  value: number | null;
}
export interface StageReport {
  priority: number;
  objectives: string[];
  includes_penalty: boolean;
  status: string;
  objective: number | null;
  best_bound: number | null;
  gap: number | null;
  seconds: number;
  time_limited: boolean;
  backend: string;
}
export interface VariableValue {
  name: string;
  label: string | null;
  kind: string;
  value: number | null;
  lower: number | null;
  upper: number | null;
  reduced_cost?: number | null;
  at_bound?: 'lower' | 'upper' | null;
}
export interface ConstraintReport {
  name: string;
  label: string | null;
  group: string | null;
  kind: 'hard' | 'soft';
  sense: Sense;
  rhs: number;
  activity: number | null;
  slack: number | null;
  binding: boolean;
  violation: number;
  penalty: number;
  dual?: number | null;
}
export interface Verification {
  feasible: boolean;
  tolerance: number;
  max_hard_violation: number;
  bound_violations: string[];
  integrality_violations: string[];
  hard_violations: string[];
  objective_recomputed: number | null;
  notes: string[];
}
export interface ConflictReport {
  method: string;
  constraints: string[];
  minimal: boolean;
  elastic: { name: string; relaxation: number }[];
  elastic_total?: number | null;
  elastic_status?: string | null;
  notes: string[];
}
export interface SensitivityReport {
  available: boolean;
  reason: string;
  convention?: string | null;
}
export interface ParametricResult {
  study: ParametricStudy;
  base_value: number | null;
  points: { value: number; status: string; label: string; objective: number | null; best_bound: number | null }[];
}
export interface AlternativeSolution {
  rank: number;
  objective: number | null;
  label: string;
  changed: { var: string; main: number | null; alternative: number | null }[];
  values: Record<string, number>;
}
export interface BaselineEvaluation {
  feasible: boolean | null;
  missing_vars: string[];
  unknown_vars: string[];
  bound_violations: string[];
  integrality_violations: string[];
  constraints: { name: string; kind: 'hard' | 'soft'; activity: number | null; violation: number | null; penalty: number | null }[];
  hard_violation_count: number | null;
  soft_penalty: number | null;
  objectives: ObjectiveValue[];
  combined_objective: number | null;
  optimized_combined_objective: number | null;
  improvement: number | null;
  changed_vars: number | null;
}
export interface ModelSummary {
  variables: number;
  continuous: number;
  integer: number;
  binary: number;
  hard_constraints: number;
  soft_constraints: number;
  all_different: number;
  objectives: number;
  multi_objective: string;
  problem_class: 'LP' | 'MIP' | 'IP' | 'CSP';
}
export interface Explanation {
  optimized: string;
  constraints: string;
  solver: string;
  proof: string;
  limitations: string[];
}
export interface OptimizationResultPayload {
  model_name: string;
  model_fingerprint: string;
  status: SolveStatus;
  status_explanation: string;
  quality: Quality;
  objective_sense: ObjSense | null;
  objective: number | null;
  best_bound: number | null;
  gap: number | null;
  soft_penalty: number | null;
  objectives: ObjectiveValue[];
  stages: StageReport[];
  backend: string;
  backend_reason: string;
  deterministic: boolean;
  solve_seconds: number;
  summary: ModelSummary;
  variables: VariableValue[];
  constraints: ConstraintReport[];
  verification: Verification | null;
  conflict: ConflictReport | null;
  sensitivity: SensitivityReport;
  parametric: ParametricResult[];
  alternatives: AlternativeSolution[];
  alternatives_note: string | null;
  baseline: BaselineEvaluation | null;
  tradeoff?: TradeoffResult | null;
  explanation: Explanation;
  notes: string[];
  engine_version: string;
}

export interface OptimizationModelBody {
  name: string;
  model: OptimizationModel;
  source?: string | null;
}
export interface SavedOptimizationModel extends OptimizationModelBody {
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
}
export interface SavedOptimizationModelSummary {
  id: string;
  name: string;
  version: number;
  updated_at: string;
  variables: number;
  constraints: number;
  objectives: number;
}
export interface ExampleModel {
  id: string;
  title: string;
  description: string;
  known_optimum: number | null;
  model: OptimizationModel;
}
export interface ValidateResponse {
  summary: ModelSummary;
  backend: string;
  backend_name: string;
  reason: string;
}

export interface TableRef {
  file_id: string;
  table_id: string;
}
export type TemplateRequest =
  | { template: 'assignment'; table: TableRef; row_label_column?: string | null; cost_columns?: string[]; sense?: ObjSense; tasks_per_row?: number; row_coverage?: 'exactly' | 'at_most'; column_coverage?: 'exactly' | 'at_most' }
  | { template: 'allocation'; demand_table: TableRef; demand_id_column: string; demand_amount_column: string; demand_penalty_column?: string | null; capacity_table: TableRef; resource_id_column: string; capacity_column: string; unit_cost_column?: string | null; expansion_cost_column?: string | null; fixed_cost_column?: string | null; max_open_resources?: number | null; unmet_demand?: 'soft' | 'hard'; default_unmet_penalty?: number; integer_allocation?: boolean }
  | { template: 'workload'; table: TableRef; task_id_column?: string | null; effort_column: string; workers: { id: string; label?: string | null; capacity: number }[]; enforce_capacity?: boolean }
  | { template: 'schedule_capacity'; schedule_model_id: string; work_days_per_week?: number | null; cost?: 'headcount' | 'weighted_hours' }
  | { template: 'selection'; table: TableRef; row_label_column?: string | null; value_column: string; budgets?: [string, number][]; min_selected?: number | null; max_selected?: number | null; use_rules?: boolean; rule_ids?: string[] };

export interface RuleMapping {
  rule_id: string;
  rule_name: string;
  mapped: boolean;
  reason: string;
  constraints: string[];
}
export interface TemplateResult {
  model: OptimizationModel;
  source: string;
  notes: string[];
  rule_mappings: RuleMapping[];
  inputs: Record<string, string>[];
}
