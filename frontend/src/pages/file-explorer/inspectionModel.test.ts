import { describe, expect, it } from 'vitest';

import { csvInspection, table, xlsxInspection } from '@/test/fileFixtures';

import {
  fileStatusTone,
  formatPercent,
  formatTypeCounts,
  groupDiagnostics,
  honestyFlags,
  inspectActionLabel,
  nullPercent,
  sheetState,
} from './inspectionModel';

describe('fileStatusTone', () => {
  it('maps every status to a badge tone', () => {
    expect(fileStatusTone('attached')).toBe('neutral');
    expect(fileStatusTone('inspected')).toBe('success');
    expect(fileStatusTone('missing')).toBe('warning');
    expect(fileStatusTone('failed')).toBe('danger');
  });
});

describe('inspectActionLabel', () => {
  it('is Inspect without a previous inspection and Re-inspect with one', () => {
    expect(inspectActionLabel({ latest_inspection_id: null })).toBe('Inspect');
    expect(inspectActionLabel({ latest_inspection_id: undefined })).toBe('Inspect');
    expect(inspectActionLabel({ latest_inspection_id: 'ins_1' })).toBe('Re-inspect');
  });
});

describe('nullPercent', () => {
  it('divides null_count by the table row count', () => {
    expect(nullPercent({ null_count: 2 }, { row_count: 8 })).toBe(25);
    expect(nullPercent({ null_count: 1 }, { row_count: 3 })).toBeCloseTo(33.333, 2);
    expect(nullPercent({ null_count: 0 }, { row_count: 10 })).toBe(0);
  });

  it('is null for a table without rows (no invented number)', () => {
    expect(nullPercent({ null_count: 0 }, { row_count: 0 })).toBeNull();
  });

  it('formats percentages without rounding to misleading extremes', () => {
    expect(formatPercent(25)).toBe('25.0%');
    expect(formatPercent(100 / 3)).toBe('33.3%');
    expect(formatPercent(0)).toBe('0%');
    expect(formatPercent(100)).toBe('100%');
    expect(formatPercent(0.01)).toBe('<0.1%');
    expect(formatPercent(99.99)).toBe('>99.9%');
    expect(formatPercent(null)).toBe('—');
  });
});

describe('honestyFlags', () => {
  it('raises nothing Excel-specific for a plain CSV', () => {
    const f = honestyFlags(csvInspection());
    expect(f.excelCached).toBe(false);
    expect(f.missingCachedCount).toBe(0);
    expect(f.hasMacros).toBe(false);
    expect(f.heuristic).toBe(true); // delimited header detection is heuristic
  });

  it('detects cached Excel values, missing cached values and macros', () => {
    const f = honestyFlags(
      xlsxInspection({ tables: [table({ value_source: 'mixed', detection: 'exact' })] }, { formulas_without_cached_value: 4, has_macros: true }),
    );
    expect(f.excelCached).toBe(true);
    expect(f.missingCachedCount).toBe(4);
    expect(f.hasMacros).toBe(true);
    expect(f.heuristic).toBe(false);
  });
});

describe('misc helpers', () => {
  it('derives sheet state from workbook lists', () => {
    expect(sheetState('A', ['A'], [])).toBe('hidden');
    expect(sheetState('A', ['A'], ['A'])).toBe('veryHidden');
    expect(sheetState('B', ['A'], [])).toBe('visible');
  });

  it('formats type counts largest first', () => {
    expect(formatTypeCounts({ string: 2, integer: 10 })).toBe('integer 10 · string 2');
  });

  it('groups diagnostics by level', () => {
    const g = groupDiagnostics([
      { level: 'info', code: 'a', message: 'a' },
      { level: 'error', code: 'b', message: 'b' },
      { level: 'info', code: 'c', message: 'c' },
    ]);
    expect(g.error.map((d) => d.code)).toEqual(['b']);
    expect(g.warning).toEqual([]);
    expect(g.info.map((d) => d.code)).toEqual(['a', 'c']);
  });
});
