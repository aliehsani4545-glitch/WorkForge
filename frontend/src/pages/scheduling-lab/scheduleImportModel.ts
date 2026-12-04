/**
 * Pure state for the schedule-import mapping: the user's decisions for one grid candidate,
 * what is still unresolved, and the request sent to the backend. Suggestions are never
 * applied silently: uncertain values start unconfirmed and unknown values start undecided.
 */
import type {
  DecisionKind,
  GridCandidate,
  ScheduleImportRequest,
} from '@/api/scheduleImportTypes';
import type { ShiftType } from '@/api/schedulingTypes';

export interface ValueChoice {
  kind: DecisionKind | null;
  shiftId: string | null;
  confirmed: boolean;
}

export interface ImportDraft {
  candidateId: string;
  modelName: string;
  startDate: string;
  startDateConfirmed: boolean;
  emptyMeans: 'off' | 'unknown';
  emptyConfirmed: boolean;
  include: Record<number, boolean>;
  values: Record<string, ValueChoice>;
  shifts: ShiftType[];
  shiftTimesConfirmed: boolean;
  deriveDemand: boolean;
  register: RegisterDraft;
}

export interface RegisterDraft {
  enabled: boolean;
  sheet: string;
  headerRow: string;
  person: string;
  from: string;
  to: string;
  kind: string;
  kinds: string;
  confirmed: boolean;
}

export const EMPTY_REGISTER: RegisterDraft = { enabled: false, sheet: '', headerRow: '1', person: '', from: '', to: '', kind: '', kinds: '', confirmed: false };

const IDENT = /^[A-Za-z0-9_.-]{1,64}$/;
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;
const MAX_SHIFTS = 24;

export function shiftIdFor(name: string, taken: Set<string>): string {
  const base = name.toLowerCase().replace(/[^a-z0-9_.-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40) || 'shift';
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}_${n}`;
  taken.add(id);
  return id;
}

/** Initial decisions from the suggestions. One shift per suggested shift value (merged by times). */
export function initialDraft(c: GridCandidate, fileName: string): ImportDraft {
  const taken = new Set<string>();
  const shifts: ShiftType[] = [];
  const byKey = new Map<string, string>();
  const values: Record<string, ValueChoice> = {};
  for (const v of c.values) {
    if (v.kind === 'shift') {
      const key = v.start && v.end ? `${v.start}-${v.end}` : `name:${v.shift_name ?? v.value}`;
      let id = byKey.get(key);
      if (!id && shifts.length < MAX_SHIFTS) {
        const name = v.shift_name || v.value;
        id = shiftIdFor(name, taken);
        byKey.set(key, id);
        shifts.push({ id, name: name.slice(0, 100), start: v.start ?? '', end: v.end ?? '', workload_weight: 1, required_qualifications: [], tags: [] });
      }
      values[v.value] = { kind: 'shift', shiftId: id ?? null, confirmed: !v.needs_confirmation };
    } else if (v.kind === 'unknown') {
      values[v.value] = { kind: null, shiftId: null, confirmed: false };
    } else {
      values[v.value] = { kind: v.kind, shiftId: null, confirmed: !v.needs_confirmation };
    }
  }
  const include: Record<number, boolean> = {};
  for (const p of c.people) include[p.index] = p.suggested_include;
  return {
    candidateId: c.candidate_id,
    modelName: `${fileName.replace(/\.(xlsx|xlsm)$/i, '')} – ${c.sheet}`.slice(0, 200),
    startDate: c.axis.start_date ?? c.axis.suggested_start ?? '',
    startDateConfirmed: false,
    emptyMeans: 'off',
    emptyConfirmed: false,
    include,
    values,
    shifts,
    shiftTimesConfirmed: false,
    deriveDemand: false,
    register: EMPTY_REGISTER,
  };
}

export function includedEmptyCells(c: GridCandidate, d: ImportDraft): number {
  return c.people.reduce((n, p) => n + (d.include[p.index] ? p.empty_cells : 0), 0);
}

/** Everything that still blocks "Create model", in plain words. Empty = ready. */
export function unresolved(c: GridCandidate, d: ImportDraft): string[] {
  const out: string[] = [];
  if (c.values_truncated) out.push('The grid has too many distinct values to map');
  const undecided = c.values.filter((v) => !d.values[v.value]?.kind).length;
  if (undecided) out.push(`${undecided} value(s) have no meaning yet`);
  const unconfirmed = c.values.filter((v) => v.needs_confirmation && d.values[v.value]?.kind && !d.values[v.value]?.confirmed).length;
  if (unconfirmed) out.push(`${unconfirmed} uncertain value(s) are not confirmed`);
  const ids = new Set(d.shifts.map((s) => s.id));
  if (c.values.some((v) => d.values[v.value]?.kind === 'shift' && !ids.has(d.values[v.value]?.shiftId ?? ''))) out.push('A shift value has no shift chosen');
  if (!c.values.some((v) => d.values[v.value]?.kind === 'shift')) out.push('At least one value must be a shift');
  if (d.shifts.length > MAX_SHIFTS) out.push(`At most ${MAX_SHIFTS} shifts`);
  if (new Set(d.shifts.map((s) => s.id)).size !== d.shifts.length) out.push('Shift ids must be unique');
  for (const s of d.shifts) {
    if (!IDENT.test(s.id) || !s.name.trim()) out.push(`Shift "${s.name || s.id}" needs a valid id and name`);
    if (!CLOCK.test(s.start) || !CLOCK.test(s.end)) out.push(`Shift "${s.name || s.id}" needs start and end times (HH:MM)`);
  }
  if (d.shifts.length && !d.shiftTimesConfirmed) out.push('Confirm the shift times');
  if (includedEmptyCells(c, d) && !d.emptyConfirmed) out.push('Confirm what an empty cell means');
  if (c.axis.kind === 'day_numbers' && (!d.startDate || !d.startDateConfirmed)) out.push('Give and confirm the start date');
  if (!Object.values(d.include).some(Boolean)) out.push('Include at least one person');
  if (!d.modelName.trim()) out.push('Name the model');
  const r = d.register;
  if (r.enabled) {
    const row = Number(r.headerRow);
    if (!r.sheet.trim() || !r.person.trim() || !r.from.trim()) out.push('Give the absence register sheet, person column and from column');
    if (!Number.isInteger(row) || row < 1 || row > 1000) out.push('The absence register heading row must be a whole number from 1 to 1000');
    if (!r.confirmed) out.push('Confirm the absence register mapping');
  }
  return out;
}

export function toRequest(c: GridCandidate, sha256: string, d: ImportDraft): ScheduleImportRequest {
  return {
    sha256,
    candidate_id: c.candidate_id,
    model_name: d.modelName.trim(),
    start_date: c.axis.kind === 'day_numbers' ? d.startDate || null : null,
    start_date_confirmed: d.startDateConfirmed,
    empty_means: d.emptyMeans,
    empty_confirmed: d.emptyConfirmed,
    people: c.people.map((p) => ({ index: p.index, include: !!d.include[p.index], fte: 1, qualifications: [] })),
    values: c.values.map((v) => {
      const ch = d.values[v.value];
      return { value: v.value, kind: ch.kind!, shift_id: ch.kind === 'shift' ? ch.shiftId : null, confirmed: ch.confirmed };
    }),
    shifts: d.shifts,
    shift_times_confirmed: d.shiftTimesConfirmed,
    derive_demand: d.deriveDemand,
    absence_register: d.register.enabled ? {
      sheet: d.register.sheet.trim(),
      header_row: Number(d.register.headerRow),
      person_column: d.register.person.trim(),
      from_column: d.register.from.trim(),
      to_column: d.register.to.trim() || null,
      kind_column: d.register.kind.trim() || null,
      kinds: d.register.kinds.trim() ? d.register.kinds.split(',').map((k) => k.trim()).filter(Boolean) : null,
      confirmed: d.register.confirmed,
    } : null,
  };
}
