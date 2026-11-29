/** Pure helpers for the Scheduling Lab (parsing user text, labels, tones). Tested in isolation. */
import type { BadgeTone } from '@/components/ui';
import type { Job } from '@/api/types';
import type {
  DayRange,
  RiskSeverity,
  SchedEmployee,
  ScheduleModelBody,
  SchedulingProblem,
  SolveStatus,
} from '@/api/schedulingTypes';

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export function weekdayName(i: number): string {
  return WEEKDAYS[i] ?? String(i);
}

/** "a, b ,c" -> ["a","b","c"] (lower-cased tags when `tags` is true; empties dropped, de-duplicated). */
export function parseList(text: string, tags = false): string[] {
  const out: string[] = [];
  for (const raw of text.split(',')) {
    const v = tags ? raw.trim().toLowerCase().replace(/\s+/g, '_') : raw.trim();
    if (v && !out.includes(v)) out.push(v);
  }
  return out;
}

export function formatList(items: readonly string[] | null | undefined): string {
  return (items ?? []).join(', ');
}

/** Day numbers are shown 1-based to users and stored 0-based. "8-14, 21" -> [{7,13},{20,20}]. */
export function parseRanges(text: string): { ranges: DayRange[]; error: string | null } {
  const ranges: DayRange[] = [];
  for (const part of text.split(',').map((p) => p.trim()).filter(Boolean)) {
    const m = /^(\d+)\s*(?:-\s*(\d+))?$/.exec(part);
    if (!m) return { ranges, error: `"${part}" is not a day or a range like 8-14` };
    const a = Number(m[1]);
    const b = m[2] === undefined ? a : Number(m[2]);
    if (a < 1 || b < 1) return { ranges, error: 'Days start at 1' };
    ranges.push({ from_day: Math.min(a, b) - 1, to_day: Math.max(a, b) - 1 });
  }
  return { ranges, error: null };
}

export function formatRanges(ranges: readonly DayRange[]): string {
  return ranges.map((r) => (r.from_day === r.to_day ? `${r.from_day + 1}` : `${r.from_day + 1}-${r.to_day + 1}`)).join(', ');
}

/** Date of day index `d` from an ISO start date, as a UTC date (no time zone drift). */
export function dayDate(startIso: string, d: number): Date {
  const [y, m, day] = startIso.split('-').map(Number);
  return new Date(Date.UTC(y!, (m ?? 1) - 1, (day ?? 1) + d));
}

export function dayLabel(startIso: string, d: number): string {
  const dt = dayDate(startIso, d);
  const wd = (dt.getUTCDay() + 6) % 7;
  return `${weekdayName(wd)} ${String(dt.getUTCDate()).padStart(2, '0')}/${String(dt.getUTCMonth() + 1).padStart(2, '0')}`;
}

export function isWeekend(startIso: string, d: number, weekendDays: readonly number[]): boolean {
  return weekendDays.includes((dayDate(startIso, d).getUTCDay() + 6) % 7);
}

export function nextId(prefix: string, existing: readonly string[]): string {
  let i = existing.length + 1;
  while (existing.includes(`${prefix}${i}`)) i += 1;
  return `${prefix}${i}`;
}

export function newEmployee(existing: readonly SchedEmployee[]): SchedEmployee {
  const id = nextId('E', existing.map((e) => e.id));
  return { id, name: `Employee ${id.slice(1)}`, team: null, fte: 1, qualifications: [], absences: [], avoid_shift_ids: [], historical_load: 0 };
}

export function blankProblem(startIso: string): SchedulingProblem {
  return {
    name: 'New schedule',
    start_date: startIso,
    days: 28,
    shifts: [{ id: 'D', name: 'Day', start: '07:00', end: '15:00', workload_weight: 1, required_qualifications: [], tags: [] }],
    employees: [],
    demand: [{ shift_id: 'D', min_staff: 1, max_staff: null, weekdays: null, days: null }],
    rules: { min_rest_hours: 11, max_consecutive_days: 6, weekend_days: [5, 6] },
    fairness: { load_balance: 10, max_deviation: 5, weekend_balance: 3, tag_balance: {}, preferences: 2, stability: 0, overstaffing: 10, include_history: true },
    locks: [],
    baseline: null,
  };
}

export function bodyFromProblem(problem: SchedulingProblem): ScheduleModelBody {
  return { name: problem.name, problem, scenarios: [] };
}

export function scheduleRunIdFromJob(job: Job): string | null {
  const r = job.result as { run_id?: unknown } | null | undefined;
  return r && typeof r.run_id === 'string' ? r.run_id : null;
}

export const STATUS_TONE: Record<SolveStatus, BadgeTone> = {
  optimal: 'success',
  feasible: 'info',
  infeasible: 'danger',
  unknown: 'warning',
  cancelled: 'neutral',
};

export const SEVERITY_TONE: Record<RiskSeverity, BadgeTone> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: 'info',
  informational: 'neutral',
};

export function fmt(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return Number.isInteger(n) ? String(n) : n.toFixed(digits);
}
