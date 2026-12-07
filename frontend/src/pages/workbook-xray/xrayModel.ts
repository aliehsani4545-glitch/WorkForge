/**
 * Pure derivations over Workbook X-Ray records. Every derived number shown on
 * the page is computed here from the record; nothing is invented.
 */
import { XRAY_PARAM_BOUNDS, type AnalysisMode, type BrokenReferenceReason, type FormulaCell, type Job, type ProjectFile, type WorkbookFormulaDiff, type WorkbookXRay, type XRayRequest } from '@/api/types';

// ---------------------------------------------------------------- copy (verbatim honesty texts)
export const XRAY_HONESTY_TEXT = 'Static analysis of formula text. Formulas are not evaluated.';

export const POTENTIAL_PROBLEM_LABEL = 'Potential problem';

export const ANALYZABLE_EXTENSIONS = ['xlsx', 'xlsm'] as const;

// ---------------------------------------------------------------- files
export function fileExtension(file: Pick<ProjectFile, 'extension' | 'name'>): string {
  const ext = file.extension || file.name.slice(file.name.lastIndexOf('.'));
  return ext.replace(/^\./, '').toLowerCase();
}

export function isAnalyzable(file: Pick<ProjectFile, 'extension' | 'name'>): boolean {
  return (ANALYZABLE_EXTENSIONS as readonly string[]).includes(fileExtension(file));
}

/** Why a file cannot be analysed, or null when it can. */
export function analyzeDisabledReason(file: Pick<ProjectFile, 'extension' | 'name' | 'status'>): string | null {
  if (!isAnalyzable(file)) {
    const ext = fileExtension(file);
    return `X-Ray analyses Excel workbooks (.xlsx, .xlsm) only${ext ? `; .${ext} is not a workbook format it reads` : ''}.`;
  }
  if (file.status === 'missing') return 'The original file is missing at its granted location.';
  return null;
}

/** Analysable files first (stable by name within each group). */
export function sortFilesForXRay<T extends Pick<ProjectFile, 'extension' | 'name' | 'status'>>(files: readonly T[]): T[] {
  return [...files].sort((a, b) => {
    const da = analyzeDisabledReason(a) === null ? 0 : 1;
    const db = analyzeDisabledReason(b) === null ? 0 : 1;
    return da - db || a.name.localeCompare(b.name);
  });
}

// ---------------------------------------------------------------- A1 validation
export const MAX_EXCEL_COLUMN = 16_384; // XFD
export const MAX_EXCEL_ROW = 1_048_576;

export function columnLettersToNumber(letters: string): number {
  let n = 0;
  for (const ch of letters.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

export type A1Validation = { ok: true; cell: string } | { ok: false; error: string };

/**
 * Validates a single-cell A1 address (optionally with $ anchors) inside Excel's
 * grid and returns it normalised (upper-case, no $). Ranges and sheet-qualified
 * addresses are rejected: the sheet is chosen separately.
 */
export function validateA1(input: string): A1Validation {
  const raw = input.trim();
  if (!raw) return { ok: false, error: 'Enter a cell address such as G24.' };
  if (raw.includes('!')) return { ok: false, error: 'Enter the cell only; choose the sheet from the list.' };
  if (raw.includes(':')) return { ok: false, error: 'Enter a single cell, not a range.' };
  const m = /^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$/.exec(raw);
  if (!m) return { ok: false, error: 'Not a valid A1 cell address (e.g. G24).' };
  const col = columnLettersToNumber(m[1]!);
  const row = Number(m[2]);
  if (col < 1 || col > MAX_EXCEL_COLUMN) return { ok: false, error: 'Column is beyond XFD, the last Excel column.' };
  if (row < 1 || row > MAX_EXCEL_ROW) return { ok: false, error: `Row must be between 1 and ${MAX_EXCEL_ROW.toLocaleString()}.` };
  return { ok: true, cell: `${m[1]!.toUpperCase()}${row}` };
}

// ---------------------------------------------------------------- overview
export interface OverviewCount {
  key: string;
  label: string;
  value: number;
  /** Non-zero values deserve attention. */
  attention: boolean;
}

export function overviewCounts(x: WorkbookXRay): OverviewCount[] {
  const externalEdges = x.sheet_edges.filter((e) => e.external).length;
  return [
    { key: 'formulas', label: 'Formulas', value: x.formula_count, attention: false },
    { key: 'sheets', label: 'Sheets', value: x.sheets.length, attention: false },
    { key: 'inconsistencies', label: 'Inconsistencies', value: x.inconsistencies.length, attention: true },
    { key: 'cycles', label: 'Cycles', value: x.cycles.length, attention: true },
    { key: 'broken', label: 'Broken references', value: x.broken_references.length, attention: true },
    { key: 'volatile', label: 'Volatile cells', value: x.volatile_cell_count, attention: true },
    { key: 'dynamic', label: 'Dynamic-reference cells', value: x.dynamic_reference_cells.length, attention: true },
    { key: 'external', label: 'External edges', value: externalEdges, attention: true },
  ];
}

// ---------------------------------------------------------------- formulas filter
export interface FormulaFilter {
  query: string;
  sheet: string; // '' = all
  volatile: boolean;
  dynamic: boolean;
  error: boolean;
}

export const EMPTY_FORMULA_FILTER: FormulaFilter = { query: '', sheet: '', volatile: false, dynamic: false, error: false };

/** Flags combine with AND; the query matches sheet, cell, formula, normalised form and function names. */
export function filterFormulas(formulas: readonly FormulaCell[], f: FormulaFilter): FormulaCell[] {
  const q = f.query.trim().toLowerCase();
  return formulas.filter((c) => {
    if (f.sheet && c.sheet !== f.sheet) return false;
    if (f.volatile && !c.is_volatile) return false;
    if (f.dynamic && !c.has_dynamic_reference) return false;
    if (f.error && !c.has_error_literal) return false;
    if (!q) return true;
    return (
      c.cell.toLowerCase().includes(q) ||
      c.sheet.toLowerCase().includes(q) ||
      c.formula.toLowerCase().includes(q) ||
      c.normalized.toLowerCase().includes(q) ||
      c.functions.some((fn) => fn.toLowerCase().includes(q))
    );
  });
}

// ---------------------------------------------------------------- function usage
export function sortedFunctionUsage(usage: Record<string, number>): Array<{ name: string; count: number }> {
  return Object.entries(usage)
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

// ---------------------------------------------------------------- labels
export const BROKEN_REASON_LABEL: Record<BrokenReferenceReason, string> = {
  ref_error: '#REF! error',
  missing_sheet: 'Missing sheet',
  undefined_name: 'Undefined name',
  external_reference: 'External reference',
  out_of_bounds: 'Out of bounds',
};

export function triState(v: boolean | null | undefined): 'Yes' | 'No' | 'n/a' {
  if (v === true) return 'Yes';
  if (v === false) return 'No';
  return 'n/a';
}

// ---------------------------------------------------------------- jobs
/** Narrow a diff job's `result` to a WorkbookFormulaDiff, or null when it has a different shape. */
export function diffFromJob(job: Job | null | undefined): WorkbookFormulaDiff | null {
  const r = job?.result;
  if (!r || typeof r !== 'object') return null;
  const o = r as Partial<WorkbookFormulaDiff>;
  if (!Array.isArray(o.changes) || !Array.isArray(o.sheets_added) || !Array.isArray(o.sheets_removed)) return null;
  if (typeof o.left_file !== 'string' || typeof o.right_file !== 'string') return null;
  return { diagnostics: [], changes_truncated: false, ...o } as WorkbookFormulaDiff;
}

// ---------------------------------------------------------------- render caps
export const ROW_PAGE = 200;

// ---------------------------------------------------------------- analysis options
export interface XRayOptionsDraft {
  minNeighbors: string;
  maxFormulas: string;
  /** Fast or Deep analysis (chosen by the user; Deep is the default). */
  mode?: AnalysisMode;
  /** One range per line, e.g. 'Data!A1:B200'; expanded into cells before other ranges. */
  priorityRanges?: string;
}

export const DEFAULT_OPTIONS_DRAFT: XRayOptionsDraft = {
  minNeighbors: String(XRAY_PARAM_BOUNDS.min_neighbors.default),
  maxFormulas: String(XRAY_PARAM_BOUNDS.max_formulas.default),
  mode: 'deep',
  priorityRanges: '',
};

export function isDefaultDraft(d: XRayOptionsDraft): boolean {
  return d.minNeighbors === DEFAULT_OPTIONS_DRAFT.minNeighbors && d.maxFormulas === DEFAULT_OPTIONS_DRAFT.maxFormulas
    && (d.mode ?? 'deep') === 'deep' && (d.priorityRanges ?? '').trim() === '';
}

/** Priority ranges from the text area: one per line, blank lines ignored. */
export function parsePriorityRanges(raw: string | undefined): string[] | string {
  const lines = (raw ?? '').split(/\r?\n/).map((l) => l.trim()).filter((l) => l !== '');
  if (lines.length > XRAY_PARAM_BOUNDS.priority_ranges.max) return `At most ${XRAY_PARAM_BOUNDS.priority_ranges.max} ranges.`;
  const bad = lines.find((l) => l.length < 3 || l.length > XRAY_PARAM_BOUNDS.priority_ranges.maxLength || !l.includes('!'));
  if (bad !== undefined) return `'${bad.slice(0, 40)}' is not a range like Sheet!A1:B20.`;
  return lines;
}

export type OptionsParse =
  | { ok: true; request: Required<XRayRequest> }
  | { ok: false; errors: Partial<Record<keyof XRayOptionsDraft, string>> };

function parseBoundedInt(raw: string, min: number, max: number): number | string {
  const t = raw.trim();
  if (!/^\d+$/.test(t)) return `Enter a whole number from ${min.toLocaleString()} to ${max.toLocaleString()}.`;
  const n = Number(t);
  if (n < min || n > max) return `Must be between ${min.toLocaleString()} and ${max.toLocaleString()}.`;
  return n;
}

/** Validates the options form against XRayRequest's Field bounds. */
export function parseXRayOptions(d: XRayOptionsDraft): OptionsParse {
  const mn = parseBoundedInt(d.minNeighbors, XRAY_PARAM_BOUNDS.min_neighbors.min, XRAY_PARAM_BOUNDS.min_neighbors.max);
  const mf = parseBoundedInt(d.maxFormulas, XRAY_PARAM_BOUNDS.max_formulas.min, XRAY_PARAM_BOUNDS.max_formulas.max);
  const errors: Partial<Record<keyof XRayOptionsDraft, string>> = {};
  const pr = parsePriorityRanges(d.priorityRanges);
  if (typeof mn === 'string') errors.minNeighbors = mn;
  if (typeof mf === 'string') errors.maxFormulas = mf;
  if (typeof pr === 'string') errors.priorityRanges = pr;
  if (typeof mn === 'number' && typeof mf === 'number' && typeof pr !== 'string') {
    return { ok: true, request: { min_neighbors: mn, max_formulas: mf, mode: d.mode ?? 'deep', priority_ranges: pr } };
  }
  return { ok: false, errors };
}
