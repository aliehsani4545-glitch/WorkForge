import { useMemo, useState, type KeyboardEvent } from 'react';

import type { SheetSummary, WorkbookXRay } from '@/api/types';
import { Badge, EmptyState, KeyValueList, Panel, Switch } from '@/components/ui';

import { SheetEdgesTable } from './SheetEdgesTable';
import { layoutSheetGraph, nodeStats, type GraphEdge, type GraphLayout, type GraphNode } from './sheetGraphLayout';

const STATE_STYLE: Record<string, { fill: string; stroke: string; dash?: string; width: number }> = {
  visible: { fill: 'var(--wf-accent-soft)', stroke: 'var(--wf-accent)', width: 1.5 },
  hidden: { fill: 'var(--wf-warning-soft)', stroke: 'var(--wf-warning)', dash: '5 3', width: 2 },
  veryHidden: { fill: 'var(--wf-danger-soft)', stroke: 'var(--wf-danger)', dash: '2 2', width: 2.5 },
  external: { fill: 'var(--wf-surface-3)', stroke: 'var(--wf-fg-muted)', width: 1.5 },
  missing: { fill: 'var(--wf-danger-soft)', stroke: 'var(--wf-danger)', dash: '4 2', width: 1.5 },
};

function styleKey(n: GraphNode): string {
  return n.kind === 'sheet' ? (n.state ?? 'visible') : n.kind;
}

function shortLabel(s: string, max = 18): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

function kindText(n: GraphNode): string {
  if (n.kind === 'external') return 'external workbook reference';
  if (n.kind === 'missing') return 'referenced sheet not found in workbook';
  return n.state === 'visible' ? 'visible sheet' : `${n.state} sheet`;
}

export function nodeAriaLabel(layout: GraphLayout, n: GraphNode): string {
  const s = nodeStats(layout, n.id);
  const parts = [`${n.label}, ${kindText(n)}`];
  if (n.formulaCount !== null) parts.push(`${n.formulaCount.toLocaleString()} formulas`);
  parts.push(`${s.outgoingEdges} outgoing edges (${s.outgoingReferences.toLocaleString()} references)`);
  parts.push(`${s.incomingEdges} incoming edges (${s.incomingReferences.toLocaleString()} references)`);
  return parts.join(', ');
}

function NodeShape({ n, focused }: { n: GraphNode; focused: boolean }) {
  const st = STATE_STYLE[styleKey(n)]!;
  const common = { fill: st.fill, stroke: st.stroke, strokeWidth: st.width, strokeDasharray: st.dash };
  return (
    <>
      {focused && (
        <circle cx={n.x} cy={n.y} r={n.r + 6} fill="none" stroke="var(--wf-focus)" strokeWidth={2} data-testid="graph-focus-ring" />
      )}
      {n.kind === 'sheet' ? (
        <circle cx={n.x} cy={n.y} r={n.r} {...common} />
      ) : (
        <rect x={n.x - n.r * 1.4} y={n.y - n.r} width={n.r * 2.8} height={n.r * 2} rx={n.kind === 'external' ? 4 : 0} {...common} />
      )}
      {n.formulaCount !== null && (
        <text x={n.x} y={n.y + 4} textAnchor="middle" fontSize={11} fontWeight={600} fill="var(--wf-fg)">
          {n.formulaCount.toLocaleString()}
        </text>
      )}
      {n.kind === 'external' && (
        <text x={n.x} y={n.y + 4} textAnchor="middle" fontSize={10} fill="var(--wf-fg-muted)">
          ext
        </text>
      )}
      {n.kind === 'missing' && (
        <text x={n.x} y={n.y + 4} textAnchor="middle" fontSize={10} fill="var(--wf-danger)">
          ?
        </text>
      )}
      <text
        x={n.x}
        y={n.y + n.r + 14}
        textAnchor="middle"
        fontSize={11}
        fill="var(--wf-fg)"
        stroke="var(--wf-surface)"
        strokeWidth={3}
        paintOrder="stroke"
      >
        {shortLabel(n.label)}
      </text>
    </>
  );
}

function EdgeMark({ e, state, showLabel }: { e: GraphEdge; state: 'normal' | 'active' | 'dim'; showLabel: boolean }) {
  const color = state === 'active' ? 'var(--wf-accent)' : e.external ? 'var(--wf-fg-subtle)' : 'var(--wf-line-strong)';
  return (
    <g opacity={state === 'dim' ? 0.15 : 1} data-testid="graph-edge" data-edge-state={state}>
      <title>{`${e.source.slice(e.source.indexOf(':') + 1)} → ${e.target.slice(e.target.indexOf(':') + 1)}: ${e.referenceCount.toLocaleString()} references`}</title>
      <path d={e.path} fill="none" stroke={color} strokeWidth={e.strokeWidth} strokeDasharray={e.external ? '6 4' : undefined} strokeLinecap="round" />
      <polygon points={e.arrow} fill={color} />
      {showLabel && (
        <text
          x={e.labelX}
          y={e.labelY + 4}
          textAnchor="middle"
          fontSize={10}
          fill="var(--wf-fg-muted)"
          stroke="var(--wf-surface)"
          strokeWidth={3}
          paintOrder="stroke"
        >
          {e.referenceCount.toLocaleString()}
        </text>
      )}
    </g>
  );
}

function NodeDetails({ layout, node, sheet }: { layout: GraphLayout; node: GraphNode; sheet: SheetSummary | undefined }) {
  const stats = nodeStats(layout, node.id);
  const label = (id: string) => id.slice(id.indexOf(':') + 1);
  const outgoing = layout.edges.filter((e) => e.source === node.id);
  const incoming = layout.edges.filter((e) => e.target === node.id);
  return (
    <div className="flex flex-col gap-3" data-testid="graph-details" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-semibold break-all text-fg">{node.label}</span>
        <Badge tone={node.kind === 'missing' || node.state === 'veryHidden' ? 'danger' : node.state === 'hidden' ? 'warning' : 'neutral'}>
          {kindText(node)}
        </Badge>
      </div>
      <KeyValueList
        items={[
          ...(node.formulaCount !== null ? [{ label: 'Formulas', value: node.formulaCount.toLocaleString() }] : []),
          ...(sheet?.dimensions ? [{ label: 'Dimensions', value: sheet.dimensions, mono: true }] : []),
          { label: 'Outgoing', value: `${stats.outgoingEdges} edges · ${stats.outgoingReferences.toLocaleString()} refs` },
          { label: 'Incoming', value: `${stats.incomingEdges} edges · ${stats.incomingReferences.toLocaleString()} refs` },
        ]}
      />
      {outgoing.length > 0 && (
        <div>
          <h4 className="mb-1 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">References to</h4>
          <ul className="flex flex-col gap-0.5 text-xs">
            {outgoing.map((e) => (
              <li key={e.id} className="flex justify-between gap-2">
                <span className="break-all text-fg">{label(e.target)}</span>
                <span className="tabular text-fg-muted">{e.referenceCount.toLocaleString()}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {incoming.length > 0 && (
        <div>
          <h4 className="mb-1 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">Referenced by</h4>
          <ul className="flex flex-col gap-0.5 text-xs">
            {incoming.map((e) => (
              <li key={e.id} className="flex justify-between gap-2">
                <span className="break-all text-fg">{label(e.source)}</span>
                <span className="tabular text-fg-muted">{e.referenceCount.toLocaleString()}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Legend() {
  const items: Array<{ key: string; label: string }> = [
    { key: 'visible', label: 'Visible sheet' },
    { key: 'hidden', label: 'Hidden sheet' },
    { key: 'veryHidden', label: 'Very hidden sheet' },
    { key: 'external', label: 'External workbook' },
    { key: 'missing', label: 'Unknown sheet' },
  ];
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-fg-muted" aria-label="Diagram legend">
      {items.map((it) => {
        const st = STATE_STYLE[it.key]!;
        return (
          <li key={it.key} className="flex items-center gap-1.5">
            <svg width="14" height="14" aria-hidden="true">
              {it.key === 'external' || it.key === 'missing' ? (
                <rect x="1.5" y="3" width="11" height="8" rx={it.key === 'external' ? 2 : 0} fill={st.fill} stroke={st.stroke} strokeWidth={1.5} strokeDasharray={st.dash} />
              ) : (
                <circle cx="7" cy="7" r="5.5" fill={st.fill} stroke={st.stroke} strokeWidth={1.5} strokeDasharray={st.dash} />
              )}
            </svg>
            {it.label}
          </li>
        );
      })}
      <li>Number inside a sheet = formula count · edge label and thickness = reference count · dashed edge = external</li>
    </ul>
  );
}

/** Interactive sheet-dependency diagram with an accessible table alternative. */
export function SheetGraph({ xray }: { xray: Pick<WorkbookXRay, 'sheets' | 'sheet_edges'> }) {
  const layout = useMemo(() => layoutSheetGraph(xray), [xray]);
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [showTable, setShowTable] = useState(false);

  const active = hovered ?? selected;
  const activeNode = layout.nodes.find((n) => n.id === (selected ?? hovered)) ?? null;
  const sheetByName = useMemo(() => new Map(xray.sheets.map((s) => [s.name, s])), [xray.sheets]);
  const showEdgeLabels = layout.edges.length <= 60;

  const toggle = (id: string) => setSelected((cur) => (cur === id ? null : id));
  const onKey = (e: KeyboardEvent<SVGGElement>, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      toggle(id);
    } else if (e.key === 'Escape') {
      setSelected(null);
    }
  };

  if (layout.nodes.length === 0) {
    return (
      <Panel title="Workbook structure">
        <EmptyState compact title="No sheets" description="The analysis reported no worksheets." />
      </Panel>
    );
  }

  return (
    <Panel
      title="Workbook structure"
      subtitle={`${xray.sheets.length} sheets · ${layout.edges.length} sheet-to-sheet edges`}
      actions={<Switch checked={showTable} onChange={setShowTable} label="Show as table" />}
    >
      <div className="flex flex-col gap-3">
        <p className="text-xs text-fg-subtle">
          Arrows point from the sheet whose formulas contain the reference to the sheet they reference. Hover, click or focus a node (Tab, then
          Enter) to highlight its edges.
        </p>
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_260px]">
          <div className="overflow-auto rounded-md border border-line bg-surface">
            <svg
              role="group"
              aria-label="Sheet dependency diagram"
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              width="100%"
              style={{ maxHeight: 560, minWidth: Math.min(layout.width, 480) }}
              data-testid="sheet-graph"
              onMouseLeave={() => setHovered(null)}
            >
              <g aria-hidden="true">
                {layout.edges.map((e) => {
                  const incident = active !== null && (e.source === active || e.target === active);
                  return <EdgeMark key={e.id} e={e} state={active === null ? 'normal' : incident ? 'active' : 'dim'} showLabel={showEdgeLabels || incident} />;
                })}
              </g>
              {layout.nodes.map((n) => {
                const dim = active !== null && active !== n.id && !layout.edges.some((e) => (e.source === active && e.target === n.id) || (e.target === active && e.source === n.id));
                return (
                  <g
                    key={n.id}
                    role="button"
                    tabIndex={0}
                    aria-label={nodeAriaLabel(layout, n)}
                    aria-pressed={selected === n.id}
                    data-testid="graph-node"
                    data-node-kind={n.kind}
                    data-node-id={n.id}
                    opacity={dim ? 0.35 : 1}
                    style={{ cursor: 'pointer', outline: 'none' }}
                    onMouseEnter={() => setHovered(n.id)}
                    onMouseLeave={() => setHovered(null)}
                    onFocus={() => setFocused(n.id)}
                    onBlur={() => setFocused((f) => (f === n.id ? null : f))}
                    onClick={() => toggle(n.id)}
                    onKeyDown={(e) => onKey(e, n.id)}
                  >
                    <NodeShape n={n} focused={focused === n.id || selected === n.id} />
                  </g>
                );
              })}
            </svg>
          </div>
          <div className="rounded-md border border-line p-3">
            {activeNode ? (
              <NodeDetails layout={layout} node={activeNode} sheet={activeNode.kind === 'sheet' ? sheetByName.get(activeNode.label) : undefined} />
            ) : (
              <p className="text-xs text-fg-muted">Select a node to see its incoming and outgoing references.</p>
            )}
          </div>
        </div>
        <Legend />
        {showTable && <SheetEdgesTable layout={layout} sheets={xray.sheets} />}
      </div>
    </Panel>
  );
}
