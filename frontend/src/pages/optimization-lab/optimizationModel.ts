/** Pure helpers for the Optimization Lab page. */
import type { BadgeTone } from '@/components/ui';
import type { Job } from '@/api/types';
import type {
  AnalysisOptions,
  ConstraintDef,
  ObjectiveDef,
  OptimizationModel,
  QualityLabel,
  SolverSettings,
  VariableDef,
} from '@/api/optimizationTypes';

export const NAME_RE = /^[A-Za-z_][A-Za-z0-9_.-]{0,39}$/;

export function blankModel(): OptimizationModel {
  return {
    name: 'New model',
    description: '',
    sets: [],
    variables: [newVariable('x')],
    constraints: [],
    all_different: [],
    objectives: [],
    multi_objective: 'weighted_sum',
    lexicographic_tolerance: 0,
    penalty_priority: null,
  };
}

export function newVariable(name: string): VariableDef {
  return { name, label: null, kind: 'continuous', lower: 0, upper: null, index_sets: [] };
}

export function newConstraint(name: string, firstVar: string): ConstraintDef {
  return { name, label: null, group: null, terms: [{ var: firstVar, coef: 1 }], sense: 'le', rhs: 0, kind: 'hard', weight: 1, penalty: 'per_unit' };
}

export function newObjective(name: string, firstVar: string): ObjectiveDef {
  return { name, label: null, sense: 'minimize', terms: [{ var: firstVar, coef: 1 }], constant: 0, weight: 1, priority: 0 };
}

export function uniqueName(prefix: string, taken: readonly string[]): string {
  let i = taken.length + 1;
  while (taken.includes(`${prefix}${i}`)) i++;
  return `${prefix}${i}`;
}

/** Variable names after expanding indexed families (same rule as the backend). */
export function expandedNames(model: OptimizationModel): string[] {
  const sets = new Map(model.sets.map((s) => [s.name, s.members.map((m) => m.id)]));
  const out: string[] = [];
  for (const v of model.variables) {
    if (v.index_sets.length === 0) out.push(v.name);
    else if (v.index_sets.length === 1) for (const a of sets.get(v.index_sets[0]!) ?? []) out.push(`${v.name}[${a}]`);
    else for (const a of sets.get(v.index_sets[0]!) ?? []) for (const b of sets.get(v.index_sets[1]!) ?? []) out.push(`${v.name}[${a},${b}]`);
  }
  return out;
}

export const DEFAULT_SOLVER: SolverSettings = {
  backend: 'auto', time_limit_seconds: 10, deterministic: true, random_seed: 0, workers: 1, relative_gap: 0, mode: 'optimize',
};

export const DEFAULT_ANALYSIS: AnalysisOptions = {
  diagnose_infeasibility: true, conflict_time_limit_seconds: 10, max_conflict_constraints: 300, sensitivity: true,
  parametric: [], alternatives: 0, alternative_tolerance: 0, baseline: null, tradeoff: null,
};

/** Parses "name = value" lines into a baseline. Unknown names are left for the backend to report. */
export function parseBaseline(text: string): { values: Record<string, number> | null; error: string | null } {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length === 0) return { values: null, error: null };
  const values: Record<string, number> = {};
  for (const line of lines) {
    const m = /^([^=\s]+)\s*=\s*(\S+)$/.exec(line);
    if (!m) return { values: null, error: `Expected "name = value": ${line}` };
    const n = Number(m[2]);
    if (!Number.isFinite(n)) return { values: null, error: `Not a number: ${line}` };
    values[m[1]!] = n;
  }
  return { values, error: null };
}

export function parseNumberList(text: string): { values: number[]; error: string | null } {
  const parts = text.split(/[,;\s]+/).filter(Boolean);
  const values = parts.map(Number);
  if (values.some((v) => !Number.isFinite(v))) return { values: [], error: 'Use numbers separated by commas' };
  return { values, error: null };
}

export function optionalNumber(text: string): number | null {
  if (text.trim() === '') return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

export function fmt(v: number | null | undefined, digits = 6): string {
  if (v === null || v === undefined) return 'unknown';
  if (Number.isInteger(v)) return v.toLocaleString('en-US');
  return Number(v.toPrecision(digits)).toLocaleString('en-US', { maximumFractionDigits: 6 });
}

export function fmtGap(g: number | null | undefined): string {
  if (g === null || g === undefined) return 'unknown';
  return `${(g * 100).toFixed(g === 0 ? 0 : 3)} %`;
}

export const QUALITY_TONE: Record<QualityLabel, BadgeTone> = {
  optimal: 'success', approximate: 'info', feasible: 'info', heuristic: 'warning', infeasible: 'danger', unbounded: 'danger', no_solution: 'warning',
};

export const QUALITY_TEXT: Record<QualityLabel, string> = {
  optimal: 'proven optimal',
  approximate: 'approximate (within an allowed gap)',
  feasible: 'feasible, optimality not proven',
  heuristic: 'heuristic solution',
  infeasible: 'infeasible (proven)',
  unbounded: 'unbounded',
  no_solution: 'no solution found',
};

export function resultIdFromJob(job: Job): string | null {
  const r = job.result as { result_id?: unknown } | null | undefined;
  return r && typeof r.result_id === 'string' ? r.result_id : null;
}

export function senseSymbol(s: 'le' | 'ge' | 'eq'): string {
  return s === 'le' ? '≤' : s === 'ge' ? '≥' : '=';
}
