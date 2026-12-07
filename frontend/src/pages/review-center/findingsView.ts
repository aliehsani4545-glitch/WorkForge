/**
 * The findings tab's filters as an export "current view". The tab filters on the server (list_findings: exact match
 * on status, severity, category, reviewer, round and import); the view sends the same conditions as `eq` filters on
 * the columns pinned in shared/contracts/review-findings-export-view.json, so the export holds the findings the tab
 * lists, in the same order (a backend test checks both).
 */
import contract from '@shared/contracts/review-findings-export-view.json';

import type { ExportView, ViewFilter } from '@/api/exportTypes';

export interface FindingsFilterState {
  status: string;
  severity: string;
  category: string;
  provider: string;
  round: string;
}

type Column = keyof typeof contract.fields;

const LABEL: Record<Exclude<Column, 'id'>, string> = {
  import: 'Import',
  provider: 'Reviewer',
  round: 'Round',
  category: 'Category',
  severity: 'Severity',
  status: 'Status',
};

export function findingsView(filters: FindingsFilterState, importId: string): ExportView {
  const pairs: Array<[Exclude<Column, 'id'>, string]> = [
    ['status', filters.status], ['severity', filters.severity], ['category', filters.category],
    ['provider', filters.provider], ['round', filters.round], ['import', importId],
  ];
  const used = pairs.filter(([, v]) => v !== '');
  const view_filters: ViewFilter[] = used.map(([column, value]) => ({ column, op: 'eq', value }));
  return {
    table: contract.table,
    key_column: contract.key_column,
    filters: view_filters,
    description: used.length ? used.map(([c, v]) => `${LABEL[c]}: ${v}`).join('; ') : 'All findings',
  };
}
