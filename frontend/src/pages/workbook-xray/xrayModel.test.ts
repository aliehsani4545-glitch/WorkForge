import { describe, expect, it } from 'vitest';

import type { Job } from '@/api/types';
import { projectFile } from '@/test/fileFixtures';
import { formulaDiff, xray } from '@/test/xrayFixtures';

import {
  EMPTY_FORMULA_FILTER,
  analyzeDisabledReason,
  diffFromJob,
  filterFormulas,
  isAnalyzable,
  overviewCounts,
  parseXRayOptions,
  sortFilesForXRay,
  sortedFunctionUsage,
  triState,
  validateA1,
} from './xrayModel';

describe('validateA1', () => {
  it.each([
    ['G24', 'G24'],
    ['g24', 'G24'],
    ['$B$4', 'B4'],
    [' xfd1048576 ', 'XFD1048576'],
    ['A1', 'A1'],
  ])('accepts %s as %s', (input, cell) => {
    expect(validateA1(input)).toEqual({ ok: true, cell });
  });

  it.each(['', 'A0', 'XFE1', 'A1048577', 'A1:B2', 'Sheet1!A1', '1A', 'ABCD1', 'A 1', 'R1C1'])('rejects %j', (input) => {
    expect(validateA1(input).ok).toBe(false);
  });
});

describe('files', () => {
  it('treats only xlsx/xlsm as analysable, case-insensitively', () => {
    expect(isAnalyzable(projectFile({ name: 'a.xlsx', extension: '.xlsx' }))).toBe(true);
    expect(isAnalyzable(projectFile({ name: 'a.XLSM', extension: '.XLSM' }))).toBe(true);
    expect(isAnalyzable(projectFile({ name: 'a.csv', extension: '.csv' }))).toBe(false);
    expect(analyzeDisabledReason(projectFile({ name: 'a.csv', extension: '.csv' }))).toMatch(/xlsx, \.xlsm/);
    expect(analyzeDisabledReason(projectFile({ name: 'a.xlsx', extension: '.xlsx', status: 'missing' }))).toMatch(/missing/);
    expect(analyzeDisabledReason(projectFile({ name: 'a.xlsx', extension: '.xlsx' }))).toBeNull();
  });

  it('sorts analysable files first, then by name', () => {
    const files = [
      projectFile({ id: '1', name: 'z.csv', extension: '.csv' }),
      projectFile({ id: '2', name: 'b.xlsx', extension: '.xlsx' }),
      projectFile({ id: '3', name: 'a.xlsm', extension: '.xlsm' }),
    ];
    expect(sortFilesForXRay(files).map((f) => f.id)).toEqual(['3', '2', '1']);
  });
});

describe('derivations', () => {
  it('computes overview counts from the record', () => {
    const c = Object.fromEntries(overviewCounts(xray()).map((o) => [o.key, o.value]));
    expect(c).toEqual({ formulas: 7, sheets: 3, inconsistencies: 1, cycles: 1, broken: 1, volatile: 2, dynamic: 1, external: 1 });
  });

  it('filters formulas by query, sheet and flags', () => {
    const f = xray().formulas;
    expect(filterFormulas(f, EMPTY_FORMULA_FILTER)).toHaveLength(5);
    expect(filterFormulas(f, { ...EMPTY_FORMULA_FILTER, query: 'indirect' }).map((c) => c.cell)).toEqual(['B2']);
    expect(filterFormulas(f, { ...EMPTY_FORMULA_FILTER, sheet: 'Calc' })).toHaveLength(2);
    expect(filterFormulas(f, { ...EMPTY_FORMULA_FILTER, volatile: true, dynamic: true }).map((c) => c.cell)).toEqual(['B2']);
    expect(filterFormulas(f, { ...EMPTY_FORMULA_FILTER, error: true })).toHaveLength(0);
  });

  it('sorts function usage by count desc then name', () => {
    expect(sortedFunctionUsage({ NOW: 1, INDIRECT: 1, SUM: 4 })).toEqual([
      { name: 'SUM', count: 4 },
      { name: 'INDIRECT', count: 1 },
      { name: 'NOW', count: 1 },
    ]);
  });

  it('renders tri-state flags with n/a for null', () => {
    expect([triState(true), triState(false), triState(null), triState(undefined)]).toEqual(['Yes', 'No', 'n/a', 'n/a']);
  });

  it('validates options against XRayRequest bounds', () => {
    expect(parseXRayOptions({ minNeighbors: '2', maxFormulas: '100000' })).toEqual({ ok: true, request: { min_neighbors: 2, max_formulas: 100000, mode: 'deep', priority_ranges: [] } });
    const bad = parseXRayOptions({ minNeighbors: '0', maxFormulas: '2000000' });
    expect(bad.ok).toBe(false);
    if (!bad.ok) {
      expect(bad.errors.minNeighbors).toBeTruthy();
      expect(bad.errors.maxFormulas).toBeTruthy();
    }
    expect(parseXRayOptions({ minNeighbors: '1.5', maxFormulas: '0' }).ok).toBe(false);
  });

  it('narrows a diff job result and rejects other shapes', () => {
    const job = { result: formulaDiff() } as unknown as Job;
    expect(diffFromJob(job)?.changes).toHaveLength(3);
    expect(diffFromJob({ result: { xray_id: 'x' } } as unknown as Job)).toBeNull();
    expect(diffFromJob(null)).toBeNull();
  });
});
