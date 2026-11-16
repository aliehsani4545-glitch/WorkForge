/**
 * Deterministic layout for the sheet-dependency diagram. Pure: no DOM
 * measurement, no randomness. Sheets sit on a circle in workbook order
 * (cycles need no special handling on a circle); external workbooks and
 * referenced-but-unknown sheets sit in a column to the right.
 */
import type { SheetEdge, SheetState, WorkbookXRay } from '@/api/types';

export type GraphNodeKind = 'sheet' | 'external' | 'missing';

export interface GraphNode {
  /** Namespaced by kind, e.g. 'sheet:Data', 'external:[1]Rates'. */
  id: string;
  kind: GraphNodeKind;
  label: string;
  state: SheetState | null;
  formulaCount: number | null;
  x: number;
  y: number;
  r: number;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  referenceCount: number;
  external: boolean;
  selfLoop: boolean;
  /** SVG path data. */
  path: string;
  /** Arrowhead polygon points at the target end. */
  arrow: string;
  labelX: number;
  labelY: number;
  strokeWidth: number;
}

export interface GraphLayout {
  nodes: GraphNode[];
  edges: GraphEdge[];
  width: number;
  height: number;
}

const MIN_R = 16;
const MAX_R = 30;
const MARGIN = 70;
const SIDE_GAP = 150;
const SIDE_STEP = 64;

export const sheetNodeId = (name: string) => `sheet:${name}`;

const round = (n: number) => Math.round(n * 10) / 10;

function nodeRadius(count: number, max: number): number {
  if (max <= 0) return MIN_R;
  return round(MIN_R + (MAX_R - MIN_R) * Math.sqrt(count / max));
}

/** Stable edge order independent of the order the backend returned them in. */
export function sortEdges(edges: readonly SheetEdge[]): SheetEdge[] {
  return [...edges].sort(
    (a, b) =>
      a.source_sheet.localeCompare(b.source_sheet) ||
      a.target_sheet.localeCompare(b.target_sheet) ||
      Number(a.external) - Number(b.external) ||
      a.reference_count - b.reference_count,
  );
}

function edgeTargetId(e: SheetEdge, sheetNames: ReadonlySet<string>): string {
  if (e.external) return `external:${e.target_sheet}`;
  if (sheetNames.has(e.target_sheet)) return sheetNodeId(e.target_sheet);
  return `missing:${e.target_sheet}`;
}

function edgeSourceId(e: SheetEdge, sheetNames: ReadonlySet<string>): string {
  return sheetNames.has(e.source_sheet) ? sheetNodeId(e.source_sheet) : `missing:${e.source_sheet}`;
}

export function layoutSheetGraph(x: Pick<WorkbookXRay, 'sheets' | 'sheet_edges'>): GraphLayout {
  const sheetNames = new Set(x.sheets.map((s) => s.name));
  const edgesIn = sortEdges(x.sheet_edges);
  const maxFormulas = Math.max(0, ...x.sheets.map((s) => s.formula_count));

  // Side nodes (external workbooks, then unknown sheets), sorted by label.
  const side = new Map<string, { kind: GraphNodeKind; label: string }>();
  for (const e of edgesIn) {
    for (const id of [edgeSourceId(e, sheetNames), edgeTargetId(e, sheetNames)]) {
      if (id.startsWith('sheet:') || side.has(id)) continue;
      const kind: GraphNodeKind = id.startsWith('external:') ? 'external' : 'missing';
      side.set(id, { kind, label: id.slice(id.indexOf(':') + 1) });
    }
  }
  const sideNodes = [...side.entries()].sort(
    ([, a], [, b]) => (a.kind === b.kind ? a.label.localeCompare(b.label) : a.kind === 'external' ? -1 : 1),
  );

  // Circle radius grows with the number of sheets so nodes do not overlap.
  const n = x.sheets.length;
  const R = n <= 1 ? 0 : Math.max(110, (n * (2 * MAX_R + 34)) / (2 * Math.PI));
  const cx = MARGIN + R + MAX_R;
  const circleH = 2 * (R + MAX_R + MARGIN);
  const sideH = sideNodes.length * SIDE_STEP + 2 * MARGIN;
  const height = round(Math.max(circleH, sideH, 200));
  const cy = height / 2;

  const nodes: GraphNode[] = x.sheets.map((s, i) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(1, n);
    return {
      id: sheetNodeId(s.name),
      kind: 'sheet',
      label: s.name,
      state: s.state,
      formulaCount: s.formula_count,
      x: round(cx + R * Math.cos(angle)),
      y: round(cy + R * Math.sin(angle)),
      r: nodeRadius(s.formula_count, maxFormulas),
    };
  });

  const sideX = round(cx + R + MAX_R + SIDE_GAP);
  const sideTop = cy - ((sideNodes.length - 1) * SIDE_STEP) / 2;
  sideNodes.forEach(([id, meta], i) => {
    nodes.push({ id, kind: meta.kind, label: meta.label, state: null, formulaCount: null, x: sideX, y: round(sideTop + i * SIDE_STEP), r: MIN_R });
  });
  const width = round(sideNodes.length > 0 ? sideX + 150 : cx + R + MAX_R + MARGIN + 60);

  const byId = new Map(nodes.map((nd) => [nd.id, nd]));
  const maxRefs = Math.max(1, ...edgesIn.map((e) => e.reference_count));
  const pairs = new Set(edgesIn.map((e) => `${edgeSourceId(e, sheetNames)}->${edgeTargetId(e, sheetNames)}`));

  const edges: GraphEdge[] = edgesIn.map((e, i) => {
    const sId = edgeSourceId(e, sheetNames);
    const tId = edgeTargetId(e, sheetNames);
    const s = byId.get(sId)!;
    const t = byId.get(tId)!;
    const strokeWidth = round(1.25 + 3.75 * (Math.log1p(e.reference_count) / Math.log1p(maxRefs)));
    const base = { id: `${i}:${sId}->${tId}`, source: sId, target: tId, referenceCount: e.reference_count, external: e.external, strokeWidth };

    if (sId === tId) {
      // Self-loop: a small teardrop above-outside the node.
      const dx = s.x - cx;
      const dy = s.y - cy;
      const len = Math.hypot(dx, dy);
      const ux = len > 0 ? dx / len : 0;
      const uy = len > 0 ? dy / len : -1;
      const px = -uy;
      const py = ux;
      const a1x = s.x + s.r * (ux * 0.7 + px * 0.7);
      const a1y = s.y + s.r * (uy * 0.7 + py * 0.7);
      const a2x = s.x + s.r * (ux * 0.7 - px * 0.7);
      const a2y = s.y + s.r * (uy * 0.7 - py * 0.7);
      const far = s.r + 34;
      const c1x = s.x + ux * far + px * 26;
      const c1y = s.y + uy * far + py * 26;
      const c2x = s.x + ux * far - px * 26;
      const c2y = s.y + uy * far - py * 26;
      return {
        ...base,
        selfLoop: true,
        path: `M${round(a1x)},${round(a1y)} C${round(c1x)},${round(c1y)} ${round(c2x)},${round(c2y)} ${round(a2x)},${round(a2y)}`,
        arrow: arrowHead(a2x, a2y, a2x - c2x, a2y - c2y),
        labelX: round(s.x + ux * (far - 4)),
        labelY: round(s.y + uy * (far - 4)),
      };
    }

    // Curve bidirectional pairs apart; straight otherwise.
    const reverse = pairs.has(`${tId}->${sId}`);
    const dx = t.x - s.x;
    const dy = t.y - s.y;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const bend = reverse ? 24 : 0;
    const mx = (s.x + t.x) / 2 - uy * bend;
    const my = (s.y + t.y) / 2 + ux * bend;
    // Start/end on node boundaries, aimed at the control point.
    const sdx = mx - s.x;
    const sdy = my - s.y;
    const sl = Math.hypot(sdx, sdy) || 1;
    const tdx = t.x - mx;
    const tdy = t.y - my;
    const tl = Math.hypot(tdx, tdy) || 1;
    const x1 = s.x + (sdx / sl) * s.r;
    const y1 = s.y + (sdy / sl) * s.r;
    const x2 = t.x - (tdx / tl) * (t.r + 2);
    const y2 = t.y - (tdy / tl) * (t.r + 2);
    const path = reverse
      ? `M${round(x1)},${round(y1)} Q${round(mx)},${round(my)} ${round(x2)},${round(y2)}`
      : `M${round(x1)},${round(y1)} L${round(x2)},${round(y2)}`;
    // Label at the curve's midpoint (t = 0.5 of the quadratic).
    const lx = reverse ? 0.25 * x1 + 0.5 * mx + 0.25 * x2 : (x1 + x2) / 2;
    const ly = reverse ? 0.25 * y1 + 0.5 * my + 0.25 * y2 : (y1 + y2) / 2;
    return {
      ...base,
      selfLoop: false,
      path,
      arrow: arrowHead(x2, y2, reverse ? x2 - mx : dx, reverse ? y2 - my : dy),
      labelX: round(lx),
      labelY: round(ly),
    };
  });

  return { nodes, edges, width, height };
}

/** Triangle with its tip at (x, y) pointing along direction (dx, dy). */
function arrowHead(x: number, y: number, dx: number, dy: number): string {
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const size = 8;
  const bx = x - ux * size;
  const by = y - uy * size;
  const px = -uy * (size / 2);
  const py = ux * (size / 2);
  return `${round(x)},${round(y)} ${round(bx + px)},${round(by + py)} ${round(bx - px)},${round(by - py)}`;
}

export interface NodeStats {
  incomingEdges: number;
  outgoingEdges: number;
  incomingReferences: number;
  outgoingReferences: number;
}

/** Counts from the diagram's own edges (self-loops count in both directions). */
export function nodeStats(layout: GraphLayout, nodeId: string): NodeStats {
  const out = layout.edges.filter((e) => e.source === nodeId);
  const inc = layout.edges.filter((e) => e.target === nodeId);
  return {
    outgoingEdges: out.length,
    incomingEdges: inc.length,
    outgoingReferences: out.reduce((a, e) => a + e.referenceCount, 0),
    incomingReferences: inc.reduce((a, e) => a + e.referenceCount, 0),
  };
}
