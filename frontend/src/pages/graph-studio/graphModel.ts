/** Small helpers shared by Graph Studio components. */
import type { AnalysisKind, NodeRef } from '@/api/graphTypes';

/** Categorical colours, readable on light and dark surfaces. Assigned by sorted kind order. */
const PALETTE = ['#2563eb', '#16a34a', '#d97706', '#9333ea', '#dc2626', '#0891b2', '#db2777', '#65a30d', '#64748b', '#ca8a04'];

export function kindColor(kind: string, kinds: readonly string[]): string {
  const i = kinds.indexOf(kind);
  return PALETTE[(i < 0 ? kinds.length : i) % PALETTE.length]!;
}

export function edgeKey(source: string, target: string): string {
  return `${source}\u0000${target}`;
}

/** Highlight sets for a sequence of nodes (path, cycle, chain). */
export function pathHighlight(nodes: readonly NodeRef[], closed = false): { nodes: string[]; edges: string[] } {
  const ids = nodes.map((n) => n.id);
  const edges: string[] = [];
  for (let i = 0; i + 1 < ids.length; i++) edges.push(edgeKey(ids[i]!, ids[i + 1]!));
  if (closed && ids.length > 0) edges.push(edgeKey(ids[ids.length - 1]!, ids[0]!));
  return { nodes: ids, edges };
}

export const ANALYSIS_LABELS: Record<AnalysisKind, string> = {
  components: 'Components',
  paths: 'Paths',
  centrality: 'Centrality',
  cycles: 'Cycles',
  communities: 'Communities',
  dependency: 'Dependency chain',
  longest_chain: 'Longest chain',
};

export function formatValue(v: number | string | boolean | null | undefined): string {
  if (v === null || v === undefined) return 'not computable';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toPrecision(4);
  return String(v);
}
