/** Mirrors backend/app/models/simulation.py (Simulation Lab, engine 6). */

// ---------------------------------------------------------------- expression tree
export type Expr =
  | { type: 'const'; value: number }
  | { type: 'var'; name: string }
  | { type: 'binary'; op: '+' | '-' | '*' | '/' | '^'; left: Expr; right: Expr }
  | { type: 'neg'; arg: Expr }
  | { type: 'func'; name: FuncName; args: Expr[] }
  | { type: 'compare'; op: CompareOp; left: Expr; right: Expr }
  | { type: 'logic'; op: 'and' | 'or' | 'not'; args: Expr[] }
  | { type: 'if'; condition: Expr; then: Expr; otherwise: Expr };

export type FuncName = 'min' | 'max' | 'sum' | 'abs' | 'round' | 'floor' | 'ceil' | 'sqrt';
export type CompareOp = 'lt' | 'le' | 'gt' | 'ge' | 'eq' | 'ne';

// ---------------------------------------------------------------- distributions
export type Distribution =
  | { kind: 'fixed'; value: number }
  | { kind: 'uniform'; low: number; high: number }
  | { kind: 'triangular'; low: number; mode: number; high: number }
  | { kind: 'normal'; mean: number; sd: number }
  | { kind: 'lognormal'; mean: number; sd: number }
  | { kind: 'exponential'; mean: number }
  | { kind: 'discrete'; values: number[]; weights: number[] }
  | { kind: 'empirical'; file_id: string; table_id: string; column: string };

export type DistributionKind = Distribution['kind'];
export type Direction = 'higher_is_better' | 'lower_is_better' | 'neutral';

// ---------------------------------------------------------------- parametric model
export interface InputVariable {
  name: string;
  label: string;
  unit?: string | null;
  distribution: Distribution;
  base?: number | null;
  low?: number | null;
  high?: number | null;
}

export interface OutputVariable {
  name: string;
  label: string;
  unit?: string | null;
  expression: Expr;
  direction: Direction;
  threshold?: number | null;
  threshold_side: 'above' | 'below';
}

export interface VariableOverride {
  variable: string;
  mode: 'set' | 'scale' | 'shift';
  value: number;
}

export interface SimScenario {
  id: string;
  name: string;
  kind: 'custom' | 'stress' | 'best' | 'worst';
  overrides: VariableOverride[];
}

export interface SweepSpec {
  variable: string;
  start: number;
  stop: number;
  steps: number;
}

export interface ParametricSettings {
  mode: 'deterministic' | 'monte_carlo';
  runs: number;
  seed: number;
  sensitivity: boolean;
  extremes: boolean;
  primary_output?: string | null;
  sweep?: SweepSpec | null;
}

export interface ParametricModel {
  kind: 'parametric';
  variables: InputVariable[];
  outputs: OutputVariable[];
  scenarios: SimScenario[];
  settings: ParametricSettings;
  assumptions: string[];
}

// ---------------------------------------------------------------- staffing model
export interface Unavailability {
  employee_id: string;
  from_day: number;
  to_day: number;
}

export interface StaffingScenario {
  id: string;
  name: string;
  absence_rate: number;
  mean_absence_days: number;
  demand_change_percent: number;
  demand_change_staff: number;
  demand_shift_ids: string[];
  unavailable: Unavailability[];
}

export interface StaffingModel {
  kind: 'staffing';
  run_id: string;
  schedule_scenario_id?: string | null;
  scenarios: StaffingScenario[];
  replacement: 'none' | 'reassign_idle';
  runs: number;
  seed: number;
}

// ---------------------------------------------------------------- queue model
export interface RatePeriod {
  start: number;
  end: number;
  rate: number;
}

export type Arrivals = { kind: 'interarrival'; distribution: Distribution } | { kind: 'rate_schedule'; periods: RatePeriod[] };

export interface JobClass {
  name: string;
  share: number;
  priority: number;
  service: Distribution;
}

export interface CapacityWindow {
  start: number;
  end: number;
  servers: number;
}

export interface QueueScenario {
  id: string;
  name: string;
  arrival_rate_factor: number;
  service_time_factor: number;
  server_delta: number;
  extra_windows: CapacityWindow[];
}

export interface QueueModel {
  kind: 'queue';
  time_unit: string;
  horizon: number;
  arrivals: Arrivals;
  classes: JobClass[];
  servers: number;
  capacity_windows: CapacityWindow[];
  scenarios: QueueScenario[];
  replications: number;
  seed: number;
  time_points: number;
}

export type ModelDefinition = ParametricModel | StaffingModel | QueueModel;
export type ModelKind = ModelDefinition['kind'];

// ---------------------------------------------------------------- saved models and runs
export interface SimulationModelBody {
  name: string;
  description: string;
  definition: ModelDefinition;
}

export interface SimulationModel extends SimulationModelBody {
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface SimulationModelSummary {
  id: string;
  name: string;
  kind: ModelKind;
  version: number;
  updated_at: string;
}

export interface SimulationRunRequest {
  name: string;
  model_id?: string | null;
  model_version?: number | null;
  definition: ModelDefinition;
}

export interface NumericColumn {
  name: string;
  numeric_values: number;
  total_rows: number;
  mean: number | null;
  minimum: number | null;
  maximum: number | null;
}

// ---------------------------------------------------------------- result payloads
export interface Histogram {
  edges: number[];
  counts: number[];
}

export interface Stats {
  n: number;
  undefined: number;
  mean: number | null;
  sd: number | null;
  p5: number | null;
  p50: number | null;
  p95: number | null;
  minimum: number | null;
  maximum: number | null;
  threshold_share: number | null;
}

export interface OutputSummary {
  output: string;
  deterministic: number | null;
  stats: Stats | null;
  histogram: Histogram | null;
}

export interface ScenarioOutcome {
  scenario_id: string;
  name: string;
  kind: 'base' | 'custom' | 'stress' | 'best' | 'worst';
  overrides: VariableOverride[];
  outputs: OutputSummary[];
}

export interface TornadoBar {
  variable: string;
  low_input: number;
  high_input: number;
  output_at_low: number | null;
  output_at_high: number | null;
  swing: number | null;
}

export interface SweepPoint {
  value: number;
  deterministic: number | null;
  p5: number | null;
  p50: number | null;
  p95: number | null;
  mean: number | null;
}

export interface VariableInfo {
  name: string;
  label: string;
  unit: string | null;
  distribution: string;
  base: number;
  low: number;
  high: number;
  source_rows: number | null;
}

export interface ParametricResult {
  kind: 'parametric';
  mode: 'deterministic' | 'monte_carlo';
  runs: number;
  seed: number;
  primary_output: string;
  variables: VariableInfo[];
  formulas: Record<string, string>;
  scenarios: ScenarioOutcome[];
  tornado: TornadoBar[] | null;
  sweep: { variable: string; output: string; points: SweepPoint[] } | null;
}

export interface ShortStats {
  mean: number | null;
  sd: number | null;
  p5: number | null;
  p50: number | null;
  p95: number | null;
  maximum: number | null;
}

export interface StaffingCell {
  day: number;
  shift_id: string;
  required: number;
  scheduled: number;
  mean_shortfall: number;
  share_runs_short: number;
}

export interface StaffingDay {
  day: number;
  required: number;
  mean_uncovered: number;
  p5: number;
  p50: number;
  p95: number;
}

export interface StaffingOutcome {
  scenario_id: string;
  name: string;
  parameters: StaffingScenario;
  deterministic_uncovered: number;
  uncovered_slots: ShortStats;
  short_cells: ShortStats;
  absences: ShortStats;
  replacements: ShortStats;
  share_runs_with_shortfall: number;
  histogram: Histogram;
  by_day: StaffingDay[];
  worst_cells: StaffingCell[];
  validated_samples: number;
  validator_rule_violations: number;
}

export interface StaffingResult {
  kind: 'staffing';
  run_id: string;
  problem_name: string;
  problem_fingerprint: string;
  schedule_scenario_id: string | null;
  days: number;
  start_date: string;
  shifts: string[];
  employees: number;
  scheduled_assignments: number;
  required_slots: number;
  baseline_shortfall_slots: number;
  runs: number;
  seed: number;
  replacement: string;
  outcomes: StaffingOutcome[];
}

export interface QueueKpi {
  key: string;
  label: string;
  unit: string | null;
  stats: ShortStats;
  undefined: number;
}

export interface QueueTimePoint {
  time: number;
  backlog_p5: number;
  backlog_p50: number;
  backlog_p95: number;
  backlog_mean: number;
  servers: number;
  utilisation_mean: number | null;
}

export interface QueueOutcome {
  scenario_id: string;
  name: string;
  parameters: QueueScenario | null;
  kpis: QueueKpi[];
  over_time: QueueTimePoint[];
  wait_histogram: Histogram;
  class_waits: Record<string, ShortStats>;
}

export interface QueueResult {
  kind: 'queue';
  time_unit: string;
  horizon: number;
  replications: number;
  seed: number;
  outcomes: QueueOutcome[];
}

export type SimulationPayload = ParametricResult | StaffingResult | QueueResult;
