/** Formatting helpers for Comparison Studio. Unknown values are shown as such, never as 0. */
import type { ComparisonKind, MetricValue, Verdict } from '@/api/comparisonTypes';
import type { BadgeTone } from '@/components/ui';

export const KIND_LABELS: Record<ComparisonKind, string> = {
  results: 'Results',
  datasets: 'Datasets',
  workbooks: 'Workbooks',
  schedules: 'Schedules',
  reviews: 'Reviews',
  graphs: 'Graphs',
  models: 'Models',
};

export const VERDICT_LABELS: Record<Verdict, string> = {
  better: 'better',
  worse: 'worse',
  same: 'same',
  changed: 'changed',
  not_comparable: 'not comparable',
  not_computable: 'not computable',
};

export function verdictTone(v: Verdict): BadgeTone {
  switch (v) {
    case 'better':
      return 'success';
    case 'worse':
      return 'danger';
    case 'same':
      return 'neutral';
    case 'changed':
      return 'info';
    default:
      return 'warning';
  }
}

export function fmtNumber(n: number): string {
  if (!Number.isFinite(n)) return String(n);
  if (Number.isInteger(n)) return n.toLocaleString('en-US');
  return Number(n.toPrecision(6)).toString();
}

/** A metric value; `present=false` means the side has no such metric. */
export function fmtValue(v: MetricValue, present = true): string {
  if (!present) return 'missing';
  if (v === null) return 'not computable';
  if (typeof v === 'number') return fmtNumber(v);
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return v;
}

export function fmtDiff(n: number | null): string {
  if (n === null) return '–';
  return `${n > 0 ? '+' : ''}${fmtNumber(n)}`;
}

export function fmtRel(n: number | null): string {
  if (n === null) return '–';
  const pct = n * 100;
  return `${pct > 0 ? '+' : ''}${Number(pct.toPrecision(4)).toString()}%`;
}

export const FINDING_CLASS_ORDER = ['fact', 'calculation', 'inference', 'assumption', 'unverified', 'recommendation', 'limitation'] as const;

export const FINDING_CLASS_LABELS: Record<string, string> = {
  fact: 'Facts',
  calculation: 'Calculations',
  inference: 'Inferences',
  assumption: 'Assumptions',
  unverified: 'Unverified',
  recommendation: 'Recommendations',
  limitation: 'Limitations',
};
