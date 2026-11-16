import { describe, expect, it } from 'vitest';

import { xray } from '@/test/xrayFixtures';

import { layoutSheetGraph, nodeStats, sheetNodeId } from './sheetGraphLayout';

describe('layoutSheetGraph', () => {
  it('creates one node per sheet plus one per distinct external target, and one edge per sheet edge', () => {
    const x = xray();
    const l = layoutSheetGraph(x);
    expect(l.nodes.filter((n) => n.kind === 'sheet').map((n) => n.label)).toEqual(['Data', 'Calc', 'Secret']);
    expect(l.nodes.filter((n) => n.kind === 'external').map((n) => n.label)).toEqual(['[1]Rates']);
    expect(l.edges).toHaveLength(x.sheet_edges.length);
  });

  it('is deterministic: same input gives identical output, independent of edge order', () => {
    const x = xray();
    const a = layoutSheetGraph(x);
    const b = layoutSheetGraph(xray());
    expect(b).toEqual(a);
    const reversed = layoutSheetGraph({ ...x, sheet_edges: [...x.sheet_edges].reverse() });
    expect(reversed).toEqual(a);
    for (const n of a.nodes) {
      expect(Number.isFinite(n.x) && Number.isFinite(n.y)).toBe(true);
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.x).toBeLessThanOrEqual(a.width);
      expect(n.y).toBeGreaterThanOrEqual(0);
      expect(n.y).toBeLessThanOrEqual(a.height);
    }
  });

  it('keeps self-loops and unknown target sheets as edges with their own nodes', () => {
    const l = layoutSheetGraph({
      sheets: xray().sheets,
      sheet_edges: [
        { source_sheet: 'Data', target_sheet: 'Data', reference_count: 4, external: false },
        { source_sheet: 'Data', target_sheet: 'Ghost', reference_count: 1, external: false },
      ],
    });
    expect(l.edges).toHaveLength(2);
    expect(l.edges.some((e) => e.selfLoop)).toBe(true);
    expect(l.nodes.find((n) => n.id === 'missing:Ghost')?.kind).toBe('missing');
  });

  it('scales stroke width with reference count and curves bidirectional pairs', () => {
    const l = layoutSheetGraph(xray());
    const dc = l.edges.find((e) => e.source === sheetNodeId('Data') && e.target === sheetNodeId('Calc'))!;
    const cd = l.edges.find((e) => e.source === sheetNodeId('Calc') && e.target === sheetNodeId('Data'))!;
    expect(cd.strokeWidth).toBeGreaterThan(dc.strokeWidth);
    expect(dc.path).toContain('Q');
    expect(cd.path).toContain('Q');
  });

  it('handles a workbook with no sheets', () => {
    const l = layoutSheetGraph({ sheets: [], sheet_edges: [] });
    expect(l.nodes).toEqual([]);
    expect(l.edges).toEqual([]);
  });

  it('computes incoming/outgoing stats from edges', () => {
    const l = layoutSheetGraph(xray());
    expect(nodeStats(l, sheetNodeId('Data'))).toEqual({ outgoingEdges: 2, incomingEdges: 1, outgoingReferences: 3, incomingReferences: 3 });
  });
});
