/**
 * The X-Ray anomalies table as the screen shows it and as "Export → Current view" sends it.
 *
 * Column keys come from shared/contracts/xray-export-view.json, which the export document uses too (a backend test
 * checks it). The screen computes its rows with lib/exportView.applyView over exactly those columns, so the rows on
 * screen and the rows in the exported file follow the same rules. Without a sort, both list findings in the export
 * document's order: class (most severe first), then sheet, cell and direction, by code point.
 */
import contract from '@shared/contracts/xray-export-view.json';

import type { ExportView, ViewFilter } from '@/api/exportTypes';
import type { AnomalyClass, FindingKind, FormulaInconsistency, WorkbookXRay } from '@/api/types';
import type { BadgeTone } from '@/components/ui';
import { applyView, type Cell } from '@/lib/exportView';

export const ANOMALY_TABLE: string = contract.table;
export const ANOMALY_KEY_COLUMN: string = contract.key_column;

/** View column → finding field, in the export document's order. */
export const ANOMALY_FIELDS = contract.fields as Record<AnomalyColumn, keyof FormulaInconsistency>;
export type AnomalyColumn = 'key' | 'class' | 'sheet' | 'cell' | 'direction' | 'kind' | 'difference' | 'position';
export const ANOMALY_COLUMNS = Object.keys(contract.fields) as AnomalyColumn[];

/** Columns the search box looks in (the same on screen and in the export). */
export const ANOMALY_SEARCH_COLUMNS: AnomalyColumn[] = ['sheet', 'cell', 'difference'];

export const CLASS_ORDER: readonly AnomalyClass[] = ['critical', 'high', 'medium', 'low', 'informational', 'likely_intentional'];

export const CLASS_LABEL: Record<AnomalyClass, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
  informational: 'Informational',
  likely_intentional: 'Likely intentional',
};

export const CLASS_TONE: Record<AnomalyClass, BadgeTone> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: 'info',
  informational: 'neutral',
  likely_intentional: 'success',
};

export const KIND_LABEL: Record<FindingKind, string> = {
  formula_differs: 'Formula differs',
  value_in_formula_run: 'Constant in a formula run',
  empty_in_formula_run: 'Empty cell in a formula run',
};

export interface AnomalyViewState {
  /** Classes shown; empty = every class. */
  classes: AnomalyClass[];
  kind: FindingKind | 'all';
  search: string;
  sort: { column: AnomalyColumn; desc: boolean } | null;
  /** Finding keys the user ticked (for approving exceptions, or to export only them). */
  selected: string[];
  onlySelected: boolean;
}

export const DEFAULT_ANOMALY_VIEW: AnomalyViewState = { classes: [], kind: 'all', search: '', sort: null, selected: [], onlySelected: false };

/** All findings (formula inconsistencies, then run breaks) in the export document's default order. */
export function orderedFindings(x: Pick<WorkbookXRay, 'inconsistencies' | 'run_breaks'>): FormulaInconsistency[] {
  const rank = (c: AnomalyClass | null | undefined) => {
    const i = c ? CLASS_ORDER.indexOf(c) : -1;
    return i < 0 ? 9 : i;
  };
  const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
  return [...x.inconsistencies, ...(x.run_breaks ?? [])].sort(
    (a, b) => rank(a.anomaly_class) - rank(b.anomaly_class) || cmp(a.sheet, b.sheet) || cmp(a.cell, b.cell) || cmp(a.direction, b.direction),
  );
}

function rowOf(f: FormulaInconsistency): Cell[] {
  return ANOMALY_COLUMNS.map((c) => {
    const v = f[ANOMALY_FIELDS[c]];
    return v === undefined ? null : (v as Cell);
  });
}

function describe(s: AnomalyViewState): string {
  const parts: string[] = [];
  if (s.classes.length) parts.push(`Class: ${s.classes.map((c) => CLASS_LABEL[c]).join(', ')}`);
  if (s.kind !== 'all') parts.push(`Kind: ${KIND_LABEL[s.kind]}`);
  if (s.search.trim()) parts.push(`Search (sheet, cell, difference): "${s.search.trim()}"`);
  if (s.onlySelected) parts.push(`Only ${s.selected.length} selected finding(s)`);
  if (s.sort) parts.push(`Sorted by ${s.sort.column} ${s.sort.desc ? 'descending' : 'ascending'}`);
  return parts.length ? parts.join('; ') : 'All findings, default order';
}

/** The declarative view for the on-screen state (sent as the export's current view). */
export function anomalyView(s: AnomalyViewState): ExportView {
  const filters: ViewFilter[] = [];
  if (s.classes.length) filters.push({ column: 'class', op: 'in', values: [...s.classes] });
  if (s.kind !== 'all') filters.push({ column: 'kind', op: 'eq', value: s.kind });
  const view: ExportView = { table: ANOMALY_TABLE, key_column: ANOMALY_KEY_COLUMN, filters, description: describe(s) };
  const search = s.search.trim();
  if (search) {
    view.search = search;
    view.search_columns = [...ANOMALY_SEARCH_COLUMNS];
  }
  if (s.onlySelected) view.row_keys = [...s.selected];
  if (s.sort) view.sort = [{ column: s.sort.column, desc: s.sort.desc }];
  return view;
}

/** The findings the screen shows for this state, computed with the same rules as the export. */
export function visibleFindings(findings: readonly FormulaInconsistency[], s: AnomalyViewState): FormulaInconsistency[] {
  const cols = [...ANOMALY_COLUMNS, '__i'];
  const rows = findings.map((f, i) => [...rowOf(f), i]);
  const out = applyView(cols, rows, anomalyView(s));
  const ix = cols.indexOf('__i');
  return out.rows.map((r) => findings[r[ix] as number]);
}

export function countByClass(findings: readonly FormulaInconsistency[]): Record<AnomalyClass | 'unclassified', number> {
  const out = { critical: 0, high: 0, medium: 0, low: 0, informational: 0, likely_intentional: 0, unclassified: 0 };
  for (const f of findings) out[f.anomaly_class ?? 'unclassified'] += 1;
  return out;
}
