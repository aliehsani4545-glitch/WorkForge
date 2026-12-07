import { describe, expect, it } from 'vitest';
import fixture from '@shared/fixtures/export-view-parity.json';

import type { ExportView } from '@/api/exportTypes';

import { applyView, cellText, isFiltered, ViewColumnError, type Cell } from './exportView';

interface ParityCase {
  name: string;
  view: ExportView;
  columns?: string[];
  keys?: string[];
  first_row?: Cell[];
  error?: string;
}

const cases = fixture.cases as unknown as ParityCase[];
const rows = fixture.rows as unknown as Cell[][];

describe('applyView matches the backend on the shared parity fixture', () => {
  it.each(cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    if (c.error) {
      expect(() => applyView(fixture.columns, rows, c.view, fixture.key_column)).toThrow(ViewColumnError);
      expect(() => applyView(fixture.columns, rows, c.view, fixture.key_column)).toThrow(c.error);
      return;
    }
    const out = applyView(fixture.columns, rows, c.view, fixture.key_column);
    expect(out.columns).toEqual(c.columns ?? fixture.columns);
    const k = out.columns.indexOf(fixture.key_column);
    expect(out.rows.map((r) => r[k])).toEqual(c.keys);
    if (c.first_row) expect(out.rows[0]).toEqual(c.first_row);
  });

  it('covers every case in the fixture', () => {
    expect(cases.length).toBeGreaterThanOrEqual(20);
  });
});

describe('cellText', () => {
  it('prints numbers as the backend compares them', () => {
    expect([30.0, 1e-7, 1e21, 0.1, -3, 1e300, true, null].map((v) => cellText(v))).toEqual(['30', '1e-7', '1e+21', '0.1', '-3', '1e+300', 'true', '']);
  });
});

describe('isFiltered', () => {
  it('is true for filters, search or a selection only', () => {
    expect(isFiltered({ table: 't' })).toBe(false);
    expect(isFiltered({ table: 't', sort: [{ column: 'a' }], columns: ['a'] })).toBe(false);
    expect(isFiltered({ table: 't', search: 'x' })).toBe(true);
    expect(isFiltered({ table: 't', row_keys: [] })).toBe(true);
    expect(isFiltered({ table: 't', filters: [{ column: 'a', op: 'is_null' }] })).toBe(true);
  });
});
