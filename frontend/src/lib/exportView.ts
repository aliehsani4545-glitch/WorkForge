/**
 * The "current view" rules, identical to backend/app/engines/export/view.py. A screen computes the rows it shows
 * with `applyView`, and sends the same `ExportView` when the user exports the current view, so the screen and the
 * exported file cannot show different rows. Both implementations are tested against
 * shared/fixtures/export-view-parity.json.
 *
 * - filters combine with AND; eq / ne / in compare the cell text (case-sensitive); contains is a case-insensitive
 *   substring; gte / lte are numeric (non-numeric or missing never match); is_null / not_null treat '' as missing.
 * - search: case-insensitive substring over search_columns (all columns when empty).
 * - row_keys: only rows whose key column text is listed (the on-screen selection).
 * - sort: stable, last key first; missing values last in both directions; numbers numerically, other values by
 *   code point (not locale order).
 * - columns: only these, in this order.
 */
import type { ExportView, ScalarValue, ViewFilter } from '@/api/exportTypes';

export type Cell = ScalarValue | undefined;

export class ViewColumnError extends Error {
  constructor(public readonly column: string) {
    super(`Unknown column in the view: ${column}`);
  }
}

/** Text used for comparison (numbers as JavaScript prints them, booleans as true/false, null as ''). */
export function cellText(value: Cell): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  return String(value);
}

function num(value: Cell): number | null {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  if (typeof value === 'number') return value;
  const t = value.trim();
  if (t === '') return null;
  // Python's float() accepts these spellings; Number() does not reject partial junk the same way, so be strict.
  if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t) && !/^[+-]?(inf|infinity|nan)$/i.test(t)) return null;
  const lower = t.toLowerCase().replace(/^\+/, '');
  if (lower === 'inf' || lower === 'infinity') return Infinity;
  if (lower === '-inf' || lower === '-infinity') return -Infinity;
  if (lower.endsWith('nan')) return NaN;
  return Number(t);
}

function isMissing(value: Cell): boolean {
  return value === null || value === undefined || cellText(value) === '';
}

function matches(f: ViewFilter, value: Cell): boolean {
  const text = cellText(value);
  switch (f.op) {
    case 'eq':
      return text === cellText(f.value ?? null);
    case 'ne':
      return text !== cellText(f.value ?? null);
    case 'in':
      return (f.values ?? []).some((v) => cellText(v) === text);
    case 'contains':
      return text.toLowerCase().includes(cellText(f.value ?? null).toLowerCase());
    case 'gte':
    case 'lte': {
      const a = num(value);
      const b = num(f.value ?? null);
      if (a === null || b === null) return false;
      return f.op === 'gte' ? a >= b : a <= b;
    }
    case 'is_null':
      return isMissing(value);
    case 'not_null':
      return !isMissing(value);
    default:
      return false;
  }
}

function compareText(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

export interface ViewResult {
  columns: string[];
  rows: Cell[][];
}

/** Applies filters, search, selection, sort and column choice; throws ViewColumnError for an unknown column. */
export function applyView(columns: readonly string[], rows: readonly (readonly Cell[])[], view: ExportView,
  keyColumn?: string | null): ViewResult {
  const ix = new Map(columns.map((c, i) => [c, i]));
  const col = (name: string): number => {
    const i = ix.get(name);
    if (i === undefined) throw new ViewColumnError(name);
    return i;
  };
  const filters = view.filters ?? [];
  const sorts = view.sort ?? [];
  filters.forEach((f) => col(f.column));
  sorts.forEach((s) => col(s.column));
  let out: (readonly Cell[])[] = [...rows];
  for (const f of filters) {
    const i = col(f.column);
    out = out.filter((r) => matches(f, r[i]));
  }
  if (view.search) {
    const needle = view.search.toLowerCase();
    const searchCols = (view.search_columns ?? []).filter((c) => ix.has(c)).map((c) => ix.get(c)!);
    const idx = searchCols.length ? searchCols : columns.map((_c, i) => i);
    out = out.filter((r) => idx.some((i) => cellText(r[i]).toLowerCase().includes(needle)));
  }
  const key = view.key_column ?? keyColumn ?? null;
  if (view.row_keys !== undefined && view.row_keys !== null) {
    if (key === null) throw new ViewColumnError('key_column');
    const ki = col(key);
    const wanted = new Set(view.row_keys);
    out = out.filter((r) => wanted.has(cellText(r[ki])));
  }
  for (const s of [...sorts].reverse()) {
    const i = col(s.column);
    const present = out.filter((r) => !isMissing(r[i]));
    const missing = out.filter((r) => isMissing(r[i]));
    const numeric = present.every((r) => num(r[i]) !== null);
    const sign = s.desc ? -1 : 1;
    // Array.prototype.sort is stable; equal keys keep their order in both directions (as Python's sort does).
    present.sort((a, b) => sign * (numeric ? (num(a[i])! - num(b[i])!) || 0 : compareText(cellText(a[i]), cellText(b[i]))));
    out = [...present, ...missing];
  }
  if (view.columns && view.columns.length) {
    const sel = view.columns.map(col);
    return { columns: [...view.columns], rows: out.map((r) => sel.map((i) => r[i] ?? null)) };
  }
  return { columns: [...columns], rows: out.map((r) => [...r]) };
}

/** True when the view narrows the rows (filters, search or a selection), i.e. an export of it is filtered. */
export function isFiltered(view: ExportView): boolean {
  return Boolean((view.filters && view.filters.length) || view.search || (view.row_keys !== undefined && view.row_keys !== null));
}
