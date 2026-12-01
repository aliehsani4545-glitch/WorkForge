import { Maximize2, ZoomIn, ZoomOut } from 'lucide-react';
import { useMemo, useRef, useState, type PointerEvent, type WheelEvent } from 'react';

import type { GraphView } from '@/api/graphTypes';
import { Button } from '@/components/ui';

import { edgeKey, kindColor } from './graphModel';

const W = 1000;
const H = 640;
const PAD = 40;
const LABEL_LIMIT = 80;

export interface GraphCanvasProps {
  view: GraphView;
  selected: string | null;
  highlightNodes: ReadonlySet<string>;
  highlightEdges: ReadonlySet<string>;
  onSelect: (id: string) => void;
}

/** SVG rendering of a server-computed layout: pan (drag), zoom (wheel or buttons), click to select. */
export function GraphCanvas({ view, selected, highlightNodes, highlightEdges, onSelect }: GraphCanvasProps) {
  const [t, setT] = useState({ k: 1, x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; tx: number; ty: number; moved: boolean } | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const kinds = useMemo(() => Object.keys(view.kinds).sort(), [view.kinds]);
  const pos = useMemo(() => {
    const m = new Map<string, { x: number; y: number }>();
    for (const n of view.nodes) m.set(n.id, { x: PAD + n.x * (W - 2 * PAD), y: PAD + n.y * (H - 2 * PAD) });
    return m;
  }, [view.nodes]);
  const maxDeg = Math.max(1, ...view.nodes.map((n) => n.degree));
  const showAllLabels = view.nodes.length <= LABEL_LIMIT;

  const scale = () => {
    const r = svgRef.current?.getBoundingClientRect();
    return r && r.width > 0 ? W / r.width : 1;
  };
  const zoom = (f: number) => setT((p) => {
    const k = Math.min(8, Math.max(0.2, p.k * f));
    // Zoom around the centre of the view.
    return { k, x: W / 2 - ((W / 2 - p.x) * k) / p.k, y: H / 2 - ((H / 2 - p.y) * k) / p.k };
  });
  const onWheel = (e: WheelEvent) => zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15);
  const onDown = (e: PointerEvent) => {
    drag.current = { x: e.clientX, y: e.clientY, tx: t.x, ty: t.y, moved: false };
  };
  const onMove = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const s = scale();
    const dx = (e.clientX - d.x) * s;
    const dy = (e.clientY - d.y) * s;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (d.moved) setT((p) => ({ ...p, x: d.tx + dx, y: d.ty + dy }));
  };
  const onUp = () => {
    drag.current = null;
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="relative overflow-hidden rounded-md border border-line bg-surface">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${W} ${H}`}
          className="block h-[480px] w-full touch-none select-none"
          role="img"
          aria-label={`Graph view: ${view.shown_nodes} of ${view.total_nodes} nodes, ${view.edges.length} edges`}
          data-testid="graph-canvas"
          onWheel={onWheel}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerLeave={onUp}
        >
          <defs>
            <marker id="gs-arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" className="fill-fg-subtle" />
            </marker>
            <marker id="gs-arrow-hi" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" className="fill-accent" />
            </marker>
          </defs>
          <g transform={`translate(${t.x} ${t.y}) scale(${t.k})`}>
            {view.edges.map((e) => {
              const a = pos.get(e.source);
              const b = pos.get(e.target);
              if (!a || !b) return null;
              const hi = highlightEdges.has(edgeKey(e.source, e.target)) || (!view.directed && highlightEdges.has(edgeKey(e.target, e.source)));
              const key = `${e.source}\u0000${e.target}`;
              if (e.source === e.target) {
                return (
                  <circle key={key} cx={a.x + 7} cy={a.y - 7} r={7} fill="none" strokeWidth={hi ? 2.5 : 1} className={hi ? 'stroke-accent' : 'stroke-line-strong'} data-testid="graph-edge">
                    <title>{`${e.kind}: ${e.source} → itself`}</title>
                  </circle>
                );
              }
              // Shorten the line so the arrow ends at the node's rim.
              const dx = b.x - a.x;
              const dy = b.y - a.y;
              const len = Math.hypot(dx, dy) || 1;
              const r = 8;
              return (
                <line
                  key={key}
                  x1={a.x}
                  y1={a.y}
                  x2={b.x - (dx / len) * r}
                  y2={b.y - (dy / len) * r}
                  strokeWidth={(hi ? 2.5 : 1) / Math.sqrt(t.k)}
                  className={hi ? 'stroke-accent' : 'stroke-line-strong'}
                  markerEnd={view.directed ? (hi ? 'url(#gs-arrow-hi)' : 'url(#gs-arrow)') : undefined}
                  data-testid="graph-edge"
                >
                  <title>{`${e.kind}: ${e.source} → ${e.target}${e.weight !== null ? ` (weight ${e.weight})` : ''}${e.count > 1 ? `, ${e.count} records` : ''}`}</title>
                </line>
              );
            })}
            {view.nodes.map((n) => {
              const p = pos.get(n.id)!;
              const sel = n.id === selected;
              const hi = highlightNodes.has(n.id);
              const radius = 4 + 6 * Math.sqrt(n.degree / maxDeg);
              return (
                <g
                  key={n.id}
                  transform={`translate(${p.x} ${p.y})`}
                  className="cursor-pointer"
                  data-testid="graph-node"
                  data-node-id={n.id}
                  onClick={() => {
                    if (!drag.current?.moved) onSelect(n.id);
                  }}
                  role="button"
                  aria-label={`Node ${n.label}`}
                >
                  <circle r={radius} fill={kindColor(n.kind, kinds)} strokeWidth={sel || hi ? 3 : 1} className={sel ? 'stroke-fg' : hi ? 'stroke-accent' : 'stroke-surface'} />
                  {(showAllLabels || sel || hi) && (
                    <text x={radius + 3} y={4} fontSize={11 / Math.sqrt(t.k)} className="pointer-events-none fill-fg">
                      {n.label.length > 32 ? `${n.label.slice(0, 31)}…` : n.label}
                    </text>
                  )}
                  <title>{`${n.label} (${n.kind}), degree ${n.degree}`}</title>
                </g>
              );
            })}
          </g>
        </svg>
        <div className="absolute right-2 top-2 flex gap-1">
          <Button size="icon" variant="secondary" aria-label="Zoom in" onClick={() => zoom(1.3)}>
            <ZoomIn size={14} aria-hidden="true" />
          </Button>
          <Button size="icon" variant="secondary" aria-label="Zoom out" onClick={() => zoom(1 / 1.3)}>
            <ZoomOut size={14} aria-hidden="true" />
          </Button>
          <Button size="icon" variant="secondary" aria-label="Reset view" onClick={() => setT({ k: 1, x: 0, y: 0 })}>
            <Maximize2 size={14} aria-hidden="true" />
          </Button>
        </div>
      </div>
      <ul className="flex flex-wrap gap-3 text-xs text-fg-muted" aria-label="Node kinds">
        {kinds.map((k) => (
          <li key={k} className="flex items-center gap-1.5">
            <svg width="10" height="10" aria-hidden="true">
              <circle cx="5" cy="5" r="5" fill={kindColor(k, kinds)} />
            </svg>
            {k} ({view.kinds[k]})
          </li>
        ))}
      </ul>
    </div>
  );
}
