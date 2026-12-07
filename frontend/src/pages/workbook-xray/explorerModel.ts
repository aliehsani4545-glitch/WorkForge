/**
 * Dependency explorer helpers. A graph query returns nodes and edges around one cell or range; it never returns the
 * whole workbook graph. Edges point from the reader to what is read ("reads") and from a range to a formula cell
 * inside it ("contains"), so following edges forward walks upstream (precedents) and backward walks downstream.
 */
import type { XRayGraphNode, XRayGraphQuery } from '@/api/xrayTypes';

export const EXPLORER_DEPTH = { min: 1, max: 6, default: 2 } as const;
export const EXPLORER_LIMIT = { min: 1, max: 2000, default: 200 } as const;
export const RANGE_PAGE = 200;

function walk(q: XRayGraphQuery, forward: boolean): XRayGraphNode[] {
  const byId = new Map(q.nodes.map((n) => [n.id, n]));
  const next = new Map<string, string[]>();
  for (const e of q.edges) {
    const [from, to] = forward ? [e.source, e.target] : [e.target, e.source];
    const list = next.get(from);
    if (list) list.push(to);
    else next.set(from, [to]);
  }
  const seen = new Set([q.center]);
  const out: XRayGraphNode[] = [];
  let frontier = [q.center];
  while (frontier.length) {
    const nxt: string[] = [];
    for (const id of frontier) {
      for (const t of next.get(id) ?? []) {
        if (seen.has(t)) continue;
        seen.add(t);
        const n = byId.get(t);
        if (n) out.push(n);
        nxt.push(t);
      }
    }
    frontier = nxt;
  }
  return out.sort((a, b) => a.depth - b.depth);
}

/** Nodes upstream (what the centre reads, transitively) and downstream (what reads the centre). */
export function splitByDirection(q: XRayGraphQuery): { center: XRayGraphNode | undefined; upstream: XRayGraphNode[]; downstream: XRayGraphNode[] } {
  return {
    center: q.nodes.find((n) => n.id === q.center),
    upstream: q.direction === 'downstream' ? [] : walk(q, true),
    downstream: q.direction === 'upstream' ? [] : walk(q, false),
  };
}

/** Parses a whole number within bounds, or returns null. */
export function boundedInt(text: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(text.trim())) return null;
  const n = Number(text.trim());
  return n >= min && n <= max ? n : null;
}

/** Labels for value states the dependency index reports (formula cached values, constant kinds, empty cells). */
export const VALUE_STATE_LABEL: Record<string, string> = {
  cached_number: 'cached number',
  cached_zero: 'cached zero',
  cached_text: 'cached text',
  cached_empty_text: 'cached empty text',
  cached_bool: 'cached boolean',
  cached_error: 'cached error value',
  missing_cache: 'no cached value (unknown, not 0)',
  not_read: 'cached values not read',
  number: 'number',
  zero: 'zero',
  text: 'text',
  empty_text: 'empty text',
  bool: 'boolean',
  error: 'error value',
  date: 'date',
  empty: 'empty cell',
};
