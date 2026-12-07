import { describe, expect, it } from 'vitest';
import contract from '@shared/contracts/xray-export-view.json';

import type { FormulaInconsistency } from '@/api/types';
import type { XRayGraphQuery } from '@/api/xrayTypes';
import { inconsistency } from '@/test/xrayFixtures';

import {
  ANOMALY_COLUMNS, ANOMALY_SEARCH_COLUMNS, anomalyView, countByClass, DEFAULT_ANOMALY_VIEW, orderedFindings, visibleFindings,
} from './anomalyModel';
import { boundedInt, splitByDirection } from './explorerModel';

function f(cell: string, over: Partial<FormulaInconsistency> = {}): FormulaInconsistency {
  const base = inconsistency({ cell, kind: 'formula_differs', anomaly_class: 'medium', difference: 'operator', position: 'interior', ...over });
  return { ...base, finding_key: `${base.sheet}${base.cell}${base.direction}`.toLowerCase().padEnd(24, '0').slice(0, 24) };
}

const findings = orderedFindings({
  inconsistencies: [
    f('C9', { anomaly_class: 'likely_intentional', position: 'end', difference: 'summary formula' }),
    f('C5', { anomaly_class: 'high', sheet: 'Zeta' }),
    f('C5', { anomaly_class: 'high', sheet: 'Alpha', direction: 'row' }),
    f('C10', { anomaly_class: null }),
  ],
  run_breaks: [f('C7', { kind: 'value_in_formula_run', anomaly_class: 'medium', formula: '', value_text: '0', difference: 'constant 0' })],
});

describe('orderedFindings', () => {
  it('lists every finding in the export document order: class, sheet, cell, direction; unclassified last', () => {
    expect(findings.map((x) => `${x.anomaly_class ?? '-'}:${x.sheet}!${x.cell}`)).toEqual([
      'high:Alpha!C5', 'high:Zeta!C5', 'medium:Data!C7', 'likely_intentional:Data!C9', '-:Data!C10',
    ]);
    expect(countByClass(findings)).toMatchObject({ high: 2, medium: 1, likely_intentional: 1, unclassified: 1, critical: 0 });
  });
});

describe('anomalyView', () => {
  it('uses only the column keys of the shared contract', () => {
    expect(ANOMALY_COLUMNS).toEqual(Object.keys(contract.fields));
    const v = anomalyView({ classes: ['high'], kind: 'formula_differs', search: ' c5 ', sort: { column: 'sheet', desc: true }, selected: ['k'], onlySelected: true });
    const used = [...(v.filters ?? []).map((x) => x.column), ...(v.sort ?? []).map((x) => x.column), ...(v.search_columns ?? []), v.key_column];
    for (const c of used) expect(ANOMALY_COLUMNS).toContain(c);
    expect(v).toMatchObject({
      table: contract.table, key_column: contract.key_column, search: 'c5', search_columns: ANOMALY_SEARCH_COLUMNS, row_keys: ['k'],
      filters: [{ column: 'class', op: 'in', values: ['high'] }, { column: 'kind', op: 'eq', value: 'formula_differs' }],
      sort: [{ column: 'sheet', desc: true }],
    });
    expect(v.description).toContain('Class: High');
    expect(v.description).toContain('Only 1 selected');
  });

  it('is unfiltered for the default state', () => {
    const v = anomalyView(DEFAULT_ANOMALY_VIEW);
    expect(v.filters).toEqual([]);
    expect(v.search).toBeUndefined();
    expect(v.row_keys).toBeUndefined();
    expect(v.sort).toBeUndefined();
    expect(v.description).toBe('All findings, default order');
  });
});

describe('visibleFindings', () => {
  it('filters by class, kind, search and selection, and sorts, as the export does', () => {
    const s = DEFAULT_ANOMALY_VIEW;
    expect(visibleFindings(findings, s)).toHaveLength(5);
    expect(visibleFindings(findings, { ...s, classes: ['high', 'medium'] }).map((x) => x.cell)).toEqual(['C5', 'C5', 'C7']);
    expect(visibleFindings(findings, { ...s, kind: 'value_in_formula_run' }).map((x) => x.cell)).toEqual(['C7']);
    expect(visibleFindings(findings, { ...s, search: 'SUMMARY' }).map((x) => x.cell)).toEqual(['C9']);
    expect(visibleFindings(findings, { ...s, search: 'zeta' }).map((x) => x.sheet)).toEqual(['Zeta']);
    const key = findings[2].finding_key!;
    expect(visibleFindings(findings, { ...s, selected: [key], onlySelected: true })).toEqual([findings[2]]);
    expect(visibleFindings(findings, { ...s, selected: [key], onlySelected: false })).toHaveLength(5);
    // Code-point order on cell text, missing positions last in both directions.
    expect(visibleFindings(findings, { ...s, sort: { column: 'cell', desc: false } }).map((x) => x.cell)).toEqual(['C10', 'C5', 'C5', 'C7', 'C9']);
    expect(visibleFindings(findings, { ...s, sort: { column: 'position', desc: true } }).map((x) => x.position)).toEqual(['interior', 'interior', 'interior', 'interior', 'end']);
  });
});

describe('explorer helpers', () => {
  const q: XRayGraphQuery = {
    center: 'S!B2', direction: 'both', depth: 2, truncated: false, limit: 200, complete: true, notes: [],
    nodes: [
      { id: 'S!B2', sheet: 'S', kind: 'formula', depth: 0 },
      { id: 'S!A1:A9', sheet: 'S', kind: 'range', depth: 1, cell_count: 9 },
      { id: 'S!A3', sheet: 'S', kind: 'formula', depth: 2 },
      { id: 'S!C2', sheet: 'S', kind: 'formula', depth: 1 },
      { id: 'T!D1', sheet: 'T', kind: 'formula', depth: 2 },
    ],
    edges: [
      { source: 'S!B2', target: 'S!A1:A9', kind: 'reads' },
      { source: 'S!A1:A9', target: 'S!A3', kind: 'contains' },
      { source: 'S!C2', target: 'S!B2', kind: 'reads' },
      { source: 'T!D1', target: 'S!C2', kind: 'reads' },
    ],
  };

  it('splits a neighbourhood into upstream (edges forward) and downstream (edges backward)', () => {
    const s = splitByDirection(q);
    expect(s.center?.id).toBe('S!B2');
    expect(s.upstream.map((n) => n.id)).toEqual(['S!A1:A9', 'S!A3']);
    expect(s.downstream.map((n) => n.id)).toEqual(['S!C2', 'T!D1']);
    expect(splitByDirection({ ...q, direction: 'upstream' }).downstream).toEqual([]);
  });

  it('accepts only whole numbers within bounds', () => {
    expect(boundedInt('3', 1, 6)).toBe(3);
    expect(boundedInt(' 6 ', 1, 6)).toBe(6);
    expect(boundedInt('7', 1, 6)).toBeNull();
    expect(boundedInt('2.5', 1, 6)).toBeNull();
    expect(boundedInt('', 1, 6)).toBeNull();
  });
});
