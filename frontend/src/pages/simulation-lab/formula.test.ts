import { describe, expect, it } from 'vitest';

import { checkFormula, parseFormula, references, renderFormula } from './formula';

describe('formula parser', () => {
  it('builds a typed tree with precedence and associativity', () => {
    expect(parseFormula('a + b * 2')).toEqual({
      type: 'binary', op: '+', left: { type: 'var', name: 'a' },
      right: { type: 'binary', op: '*', left: { type: 'var', name: 'b' }, right: { type: 'const', value: 2 } },
    });
    expect(parseFormula('a - b - c')).toEqual({
      type: 'binary', op: '-', left: { type: 'binary', op: '-', left: { type: 'var', name: 'a' }, right: { type: 'var', name: 'b' } },
      right: { type: 'var', name: 'c' },
    });
    expect(parseFormula('-x ^ 2')).toEqual({ type: 'neg', arg: { type: 'binary', op: '^', left: { type: 'var', name: 'x' }, right: { type: 'const', value: 2 } } });
  });

  it('parses functions, comparisons, if and logic', () => {
    const e = parseFormula('if(and(x > 0, y <= 3), max(x, y, 1.5), 0)');
    expect(e.type).toBe('if');
    expect(renderFormula(e)).toBe('if(and(x > 0, y <= 3), max(x, y, 1.5), 0)');
    expect([...references(e)].sort()).toEqual(['x', 'y']);
  });

  it('round-trips through the renderer (same rendering as the backend)', () => {
    for (const text of ['(x + 1) * (2 - (x - 1))', 'ceil(hours_needed / hours_per_person) - staff', '(-x) ^ 2', 'a / (b * c)', '1e-3 * x']) {
      const once = renderFormula(parseFormula(text));
      expect(renderFormula(parseFormula(once))).toBe(once);
    }
    expect(renderFormula(parseFormula('(x + 1) * (2 - (x - 1))'))).toBe('(x + 1) * (2 - (x - 1))');
  });

  it('reports errors with positions and never evaluates text', () => {
    expect(checkFormula('a +', ['a']).error).toContain('Unexpected end');
    expect(checkFormula('a + b', ['a']).error).toBe('Unknown name(s): b (use inputs or earlier outputs)');
    expect(checkFormula('alert(1)', []).error).toContain("Unknown function 'alert'");
    expect(checkFormula('a; b', ['a', 'b']).error).toContain("Unexpected character ';'");
    expect(checkFormula('abs(1, 2)', []).error).toContain('exactly one argument');
    expect(checkFormula('', []).error).toContain('empty');
  });
});
