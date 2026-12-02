/** Simulation Lab helpers: formatting (unknown stays visible as n/a, never 0), defaults and an example model. */
import type {
  Distribution,
  DistributionKind,
  ParametricModel,
  QueueModel,
  StaffingModel,
  StaffingScenario,
} from '@/api/simulationTypes';
import type { Job } from '@/api/types';

import { parseFormula } from './formula';

export function fmt(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'n/a';
  if (v !== 0 && (Math.abs(v) >= 1e6 || Math.abs(v) < 1e-3)) return v.toExponential(2);
  return Number(v.toPrecision(digits)).toLocaleString(undefined, { maximumFractionDigits: 6 });
}

export function pct(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'n/a';
  return `${(v * 100).toFixed(1)} %`;
}

export const DIST_OPTIONS: ReadonlyArray<{ value: DistributionKind; label: string }> = [
  { value: 'fixed', label: 'Fixed value' },
  { value: 'uniform', label: 'Uniform' },
  { value: 'triangular', label: 'Triangular' },
  { value: 'normal', label: 'Normal' },
  { value: 'lognormal', label: 'Lognormal' },
  { value: 'exponential', label: 'Exponential' },
  { value: 'discrete', label: 'Discrete' },
  { value: 'empirical', label: 'Empirical (table column)' },
];

/** A new distribution of `kind`, centred on `centre` where that makes sense. */
export function defaultDistribution(kind: DistributionKind, centre = 10): Distribution {
  const c = centre === 0 ? 1 : centre;
  switch (kind) {
    case 'fixed':
      return { kind, value: centre };
    case 'uniform':
      return { kind, low: c * 0.8, high: c * 1.2 };
    case 'triangular':
      return { kind, low: c * 0.8, mode: c, high: c * 1.3 };
    case 'normal':
      return { kind, mean: c, sd: Math.abs(c) * 0.1 };
    case 'lognormal':
      return { kind, mean: Math.abs(c), sd: Math.abs(c) * 0.25 };
    case 'exponential':
      return { kind, mean: Math.abs(c) };
    case 'discrete':
      return { kind, values: [c * 0.9, c, c * 1.1], weights: [1, 2, 1] };
    case 'empirical':
      return { kind, file_id: '', table_id: '', column: '' };
  }
}

export function centreOf(d: Distribution): number {
  switch (d.kind) {
    case 'fixed':
      return d.value;
    case 'uniform':
      return (d.low + d.high) / 2;
    case 'triangular':
      return d.mode;
    case 'normal':
    case 'lognormal':
    case 'exponential':
      return d.mean;
    case 'discrete':
      return d.values[0] ?? 0;
    case 'empirical':
      return 10;
  }
}

export function parseNumberList(text: string): number[] | null {
  const parts = text.split(/[,;\s]+/).filter(Boolean);
  const nums = parts.map(Number);
  return parts.length > 0 && nums.every(Number.isFinite) ? nums : null;
}

export function exampleParametric(): ParametricModel {
  return {
    kind: 'parametric',
    variables: [
      { name: 'demand', label: 'Cases per day', unit: 'cases', distribution: { kind: 'triangular', low: 80, mode: 100, high: 140 } },
      { name: 'minutes', label: 'Handling time per case', unit: 'min', distribution: { kind: 'lognormal', mean: 30, sd: 6 } },
      { name: 'staff', label: 'Staff on duty', unit: 'people', distribution: { kind: 'discrete', values: [6, 7, 8], weights: [1, 3, 1] } },
      { name: 'hours', label: 'Productive hours per person', unit: 'h', distribution: { kind: 'fixed', value: 6.5 } },
    ],
    outputs: [
      { name: 'workload', label: 'Workload', unit: 'h', expression: parseFormula('demand * minutes / 60'), direction: 'neutral', threshold: null, threshold_side: 'above' },
      { name: 'utilisation', label: 'Utilisation', unit: 'share', expression: parseFormula('workload / (staff * hours)'), direction: 'lower_is_better', threshold: 1, threshold_side: 'above' },
      { name: 'overtime', label: 'Hours beyond capacity', unit: 'h', expression: parseFormula('max(0, workload - staff * hours)'), direction: 'lower_is_better', threshold: null, threshold_side: 'above' },
    ],
    scenarios: [
      { id: 'demand_up', name: 'Demand +20 %', kind: 'stress', overrides: [{ variable: 'demand', mode: 'scale', value: 1.2 }] },
      { id: 'staff_down', name: 'One person fewer', kind: 'stress', overrides: [{ variable: 'staff', mode: 'shift', value: -1 }] },
      {
        id: 'combined', name: 'Demand +20 %, one fewer, cases 10 % longer', kind: 'stress',
        overrides: [{ variable: 'demand', mode: 'scale', value: 1.2 }, { variable: 'staff', mode: 'shift', value: -1 }, { variable: 'minutes', mode: 'scale', value: 1.1 }],
      },
    ],
    settings: { mode: 'monte_carlo', runs: 5000, seed: 42, sensitivity: true, extremes: true, primary_output: 'utilisation', sweep: null },
    assumptions: ['Synthetic example: values are illustrative, not measured.'],
  };
}

export function blankParametric(): ParametricModel {
  return {
    kind: 'parametric',
    variables: [{ name: 'x', label: '', unit: null, distribution: { kind: 'normal', mean: 10, sd: 1 } }],
    outputs: [{ name: 'y', label: '', unit: null, expression: parseFormula('x * 2'), direction: 'neutral', threshold: null, threshold_side: 'above' }],
    scenarios: [],
    settings: { mode: 'monte_carlo', runs: 5000, seed: 42, sensitivity: true, extremes: true, primary_output: null, sweep: null },
    assumptions: [],
  };
}

export function staffingScenario(id: string, name: string, patch: Partial<StaffingScenario> = {}): StaffingScenario {
  return { id, name, absence_rate: 0.05, mean_absence_days: 1, demand_change_percent: 0, demand_change_staff: 0, demand_shift_ids: [], unavailable: [], ...patch };
}

export function defaultStaffing(runId: string): StaffingModel {
  return {
    kind: 'staffing',
    run_id: runId,
    schedule_scenario_id: null,
    scenarios: [
      staffingScenario('base', 'Usual absence (5 %)'),
      staffingScenario('high_absence', 'High absence (12 %, 3-day spells)', { absence_rate: 0.12, mean_absence_days: 3 }),
      staffingScenario('combined', 'High absence and demand +1', { absence_rate: 0.12, mean_absence_days: 3, demand_change_staff: 1 }),
    ],
    replacement: 'reassign_idle',
    runs: 500,
    seed: 42,
  };
}

export function exampleQueue(): QueueModel {
  return {
    kind: 'queue',
    time_unit: 'minutes',
    horizon: 480,
    arrivals: { kind: 'rate_schedule', periods: [{ start: 0, end: 240, rate: 1.0 }, { start: 240, end: 480, rate: 0.7 }] },
    classes: [
      { name: 'urgent', share: 1, priority: 0, service: { kind: 'exponential', mean: 4 } },
      { name: 'routine', share: 4, priority: 5, service: { kind: 'triangular', low: 2, mode: 4, high: 9 } },
    ],
    servers: 5,
    capacity_windows: [{ start: 180, end: 240, servers: 3 }],
    scenarios: [
      { id: 'slower', name: 'Process 25 % longer', arrival_rate_factor: 1, service_time_factor: 1.25, server_delta: 0, extra_windows: [] },
      { id: 'one_down', name: 'One server unavailable all day', arrival_rate_factor: 1, service_time_factor: 1, server_delta: -1, extra_windows: [] },
      { id: 'combined', name: 'Busier, slower and one down', arrival_rate_factor: 1.15, service_time_factor: 1.25, server_delta: -1, extra_windows: [] },
    ],
    replications: 200,
    seed: 42,
    time_points: 48,
  };
}

export function resultIdFromJob(job: Job): string | null {
  const r = job.result as { result_id?: unknown } | null | undefined;
  return r && typeof r.result_id === 'string' ? r.result_id : null;
}

/** Lower-case scenario id from a name (pattern ^[a-z][a-z0-9_]{0,23}$). */
export function scenarioId(name: string, taken: readonly string[]): string {
  let id = name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^[^a-z]+/, '').slice(0, 20) || 'scenario';
  const stem = id;
  let i = 2;
  while (taken.includes(id) || ['base', 'best', 'worst'].includes(id)) id = `${stem.slice(0, 20)}_${i++}`;
  return id;
}
