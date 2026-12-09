/**
 * Pure derivations over File Intelligence records. Everything shown as a
 * derived number in the File Explorer is computed here from the record.
 */
import type {
  ColumnProfile,
  Diagnostic,
  DiagnosticLevel,
  FileInspection,
  InferredType,
  ProjectFile,
  ProjectFileStatus,
  SheetState,
  TableInspection,
} from '@/api/types';
import type { BadgeTone } from '@/components/ui';

// ---------------------------------------------------------------- copy (verbatim honesty texts)
export const HONESTY_TEXT = {
  excelCached:
    'Formula results shown are values cached by Excel at last save. WorkForge does not recalculate Excel formulas.',
  macros: 'This workbook contains macros. Macros are never executed.',
  heuristic:
    'Header and region detection is heuristic: WorkForge inferred where the header row and data region are. Verify column names and ranges before relying on them.',
  missingCached: (n: number, emptyText: number | null = 0) =>
    `${n.toLocaleString()} formula ${n === 1 ? 'cell has' : 'cells have'} no cached value (for example, the file was never opened and saved in Excel). ` +
    'Those cells appear as null here; WorkForge does not calculate them.' +
    (emptyText === null
      ? ' This inspection was made before WorkForge told formulas that return empty text apart from missing values, so the number may include them. Re-inspect the file to separate them.'
      : emptyText > 0
        ? ` ${emptyText.toLocaleString()} other formula ${emptyText === 1 ? 'cell returns' : 'cells return'} empty text: a known value, not counted as missing.`
        : ''),
} as const;

export const SUPPORTED_FORMATS_NOTE = 'Supported: XLSX, XLSM, CSV, TSV, JSON / JSON Lines, Parquet; documents TXT, Markdown, XML, DOCX and PDF (inspected, not loaded as tables). Legacy .xls is planned.';

// ---------------------------------------------------------------- honesty flags
export interface HonestyFlags {
  excelCached: boolean;
  missingCachedCount: number;
  /** Formulas returning empty text; null when the inspection predates the split (then included in missingCachedCount). */
  emptyTextCount: number | null;
  hasMacros: boolean;
  heuristic: boolean;
}

export function honestyFlags(inspection: FileInspection): HonestyFlags {
  return {
    excelCached: inspection.tables.some((t) => t.value_source === 'excel_cached' || t.value_source === 'mixed'),
    missingCachedCount: inspection.workbook?.formulas_without_cached_value ?? 0,
    emptyTextCount: inspection.workbook ? (inspection.workbook.formulas_with_empty_text_result ?? null) : 0,
    hasMacros: inspection.workbook?.has_macros === true,
    heuristic: inspection.tables.some((t) => t.detection === 'heuristic'),
  };
}

// ---------------------------------------------------------------- status / labels
export const FILE_STATUS_TONE: Record<ProjectFileStatus, BadgeTone> = {
  attached: 'neutral',
  inspected: 'success',
  missing: 'warning',
  failed: 'danger',
};

export function fileStatusTone(status: ProjectFileStatus): BadgeTone {
  return FILE_STATUS_TONE[status] ?? 'neutral';
}

/** "Re-inspect" whenever an earlier inspection exists (a failed file may still have one). */
export function inspectActionLabel(file: Pick<ProjectFile, 'latest_inspection_id'>): 'Inspect' | 'Re-inspect' {
  return file.latest_inspection_id ? 'Re-inspect' : 'Inspect';
}

export const SHEET_STATE_TONE: Record<SheetState, BadgeTone> = {
  visible: 'neutral',
  hidden: 'warning',
  veryHidden: 'danger',
};

export function sheetState(name: string, hidden: readonly string[], veryHidden: readonly string[]): SheetState {
  if (veryHidden.includes(name)) return 'veryHidden';
  if (hidden.includes(name)) return 'hidden';
  return 'visible';
}

export const TYPE_TONE: Record<InferredType, BadgeTone> = {
  integer: 'info',
  float: 'info',
  boolean: 'accent',
  date: 'accent',
  datetime: 'accent',
  time: 'accent',
  duration: 'accent',
  string: 'neutral',
  mixed: 'warning',
  empty: 'neutral',
};

// ---------------------------------------------------------------- numbers
/** Null share of the table's data rows, 0..100; null when the table has no rows. */
export function nullPercent(column: Pick<ColumnProfile, 'null_count'>, table: Pick<TableInspection, 'row_count'>): number | null {
  if (table.row_count <= 0) return null;
  return (column.null_count / table.row_count) * 100;
}

export function formatPercent(pct: number | null): string {
  if (pct === null || !Number.isFinite(pct)) return '—';
  if (pct === 0) return '0%';
  if (pct === 100) return '100%';
  if (pct < 0.1) return '<0.1%';
  if (pct > 99.9) return '>99.9%';
  return `${pct.toFixed(1)}%`;
}

export function formatElapsedMs(ms: number): string {
  if (!Number.isFinite(ms)) return '—';
  if (ms < 1000) return `${ms.toFixed(ms < 10 ? 1 : 0)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

/** type_counts as "integer 12 · string 3", largest first. */
export function formatTypeCounts(counts: Record<string, number>): string {
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([k, v]) => `${k} ${v.toLocaleString()}`)
    .join(' · ');
}

// ---------------------------------------------------------------- values
/** Renders a JSON-safe cell value as text. `null`/`undefined` return null (caller shows a muted marker). */
export function cellText(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function describeDelimiter(d: string): string {
  switch (d) {
    case '\t':
      return 'Tab (\\t)';
    case ',':
      return 'Comma (,)';
    case ';':
      return 'Semicolon (;)';
    case '|':
      return 'Pipe (|)';
    case ' ':
      return 'Space';
    default:
      return JSON.stringify(d);
  }
}

export function formatLocation(location: Record<string, unknown> | null | undefined): string | null {
  if (!location) return null;
  const parts = Object.entries(location).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : cellText(v) ?? 'null'}`);
  return parts.length ? parts.join(', ') : null;
}

// ---------------------------------------------------------------- diagnostics
export const DIAGNOSTIC_LEVELS: readonly DiagnosticLevel[] = ['error', 'warning', 'info'];

export function groupDiagnostics(diags: readonly Diagnostic[]): Record<DiagnosticLevel, Diagnostic[]> {
  const out: Record<DiagnosticLevel, Diagnostic[]> = { error: [], warning: [], info: [] };
  for (const d of diags) (out[d.level] ?? out.info).push(d);
  return out;
}
