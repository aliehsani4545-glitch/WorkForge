import { describe, expect, it } from 'vitest';
import contract from '@shared/contracts/review-findings-export-view.json';

import { applyView } from '@/lib/exportView';

import { findingsView } from './findingsView';

const NONE = { status: '', severity: '', category: '', provider: '', round: '' };

describe('findingsView', () => {
  it('sends the tab filters as exact-match filters on the pinned columns', () => {
    const v = findingsView({ ...NONE, severity: 'high', round: '2' }, 'RIM-1');
    expect(v).toEqual({
      table: contract.table, key_column: contract.key_column,
      filters: [{ column: 'severity', op: 'eq', value: 'high' }, { column: 'round', op: 'eq', value: '2' }, { column: 'import', op: 'eq', value: 'RIM-1' }],
      description: 'Severity: high; Round: 2; Import: RIM-1',
    });
    for (const f of v.filters ?? []) expect(Object.keys(contract.fields)).toContain(f.column);
  });

  it('selects the rows the server-side filter would (exact match, numbers by their text)', () => {
    const cols = Object.keys(contract.fields);
    const row = (id: string, severity: string | null, round: number) => cols.map((c) => ({ id, import: 'RIM-1', provider: 'Claude', round, category: 'risk', severity, status: 'pending' } as Record<string, unknown>)[c] as string | number | null);
    const rows = [row('a', 'high', 1), row('b', 'High', 2), row('c', null, 2), row('d', 'high', 2)];
    const out = applyView(cols, rows, findingsView({ ...NONE, severity: 'high', round: '2' }, ''));
    expect(out.rows.map((r) => r[0])).toEqual(['d']);
    expect(findingsView(NONE, '')).toMatchObject({ filters: [], description: 'All findings' });
  });
});
