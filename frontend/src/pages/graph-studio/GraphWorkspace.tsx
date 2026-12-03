import { Filter, X } from 'lucide-react';
import { useMemo, useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { graphApi } from '@/api/graphApi';
import type { GraphAnalysisPayload, GraphViewRequest } from '@/api/graphTypes';
import type { AnalysisResultWithPayload } from '@/api/resultsTypes';
import { Button, Checkbox, ErrorState, Input, LoadingState, Panel, Select } from '@/components/ui';

import { AnalysisPanel, type Highlight } from './AnalysisPanel';
import { GraphCanvas } from './GraphCanvas';
import { NodeDetailsPanel } from './NodeDetailsPanel';
import { ResultEnvelope } from './ResultEnvelope';

interface Draft {
  kinds: string[] | null;
  component: string;
  minDegree: string;
  search: string;
  maxNodes: string;
  layout: 'spring' | 'layered' | 'circular';
  centrality: 'degree' | 'pagerank';
  minCentrality: string;
  hops: string;
}

function toRequest(d: Draft, focus: string | null, include: string[]): GraphViewRequest | string {
  const num = (s: string, lo: number, hi: number, int = true) => {
    if (s.trim() === '') return null;
    const n = Number(s);
    return Number.isFinite(n) && (!int || Number.isInteger(n)) && n >= lo && n <= hi ? n : undefined;
  };
  const maxNodes = num(d.maxNodes, 1, 1000);
  const minDegree = num(d.minDegree, 0, 1e9);
  const minC = num(d.minCentrality, 0, 1, false);
  const hops = num(d.hops, 0, 6);
  if (maxNodes === undefined || maxNodes === null) return 'Max nodes must be 1–1000.';
  if (minDegree === undefined) return 'Min degree must be a whole number ≥ 0.';
  if (minC === undefined) return 'Min centrality must be between 0 and 1.';
  if (hops === undefined || (focus && hops === null)) return 'Hops must be 0–6.';
  return {
    node_kinds: d.kinds,
    component: d.component === '' ? null : Number(d.component),
    min_degree: minDegree ?? 0,
    centrality: d.centrality,
    min_centrality: minC,
    search: d.search.trim() || null,
    focus,
    hops: hops ?? 1,
    include_nodes: include.slice(0, 500),
    max_nodes: maxNodes,
    layout: d.layout,
    seed: 0,
  };
}

/** One stored graph build: summary, filters, interactive view, node details and analyses. */
export function GraphWorkspace({
  projectId,
  resultId,
  initialAnalysis,
  onAnalysed,
}: {
  projectId: string;
  resultId: string;
  initialAnalysis: AnalysisResultWithPayload<GraphAnalysisPayload> | null;
  onAnalysed: () => void;
}) {
  const build = useBackendApi(() => graphApi.buildInfo(projectId, resultId), [projectId, resultId]);
  const directed = build.data?.directed ?? true;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [applied, setApplied] = useState<Draft | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<Highlight | null>(null);
  const [shown, setShown] = useState<AnalysisResultWithPayload<GraphAnalysisPayload> | null>(initialAnalysis);

  const defaults: Draft = {
    kinds: null,
    component: '',
    minDegree: '',
    search: '',
    maxNodes: '150',
    layout: build.data?.source_kind === 'workbook' ? 'layered' : 'spring',
    centrality: 'degree',
    minCentrality: '',
    hops: '1',
  };
  const d = draft ?? defaults;
  const a = applied ?? defaults;
  const req = toRequest(a, focus, highlight?.nodes ?? []);
  const reqKey = typeof req === 'string' ? req : JSON.stringify(req);
  const view = useBackendApi(() => graphApi.view(projectId, resultId, req as GraphViewRequest), [projectId, resultId, reqKey], {
    enabled: !!build.data && typeof req !== 'string',
  });
  const hiNodes = useMemo(() => new Set(highlight?.nodes ?? []), [highlight]);
  const hiEdges = useMemo(() => new Set(highlight?.edges ?? []), [highlight]);
  const draftErr = typeof toRequest(d, focus, []) === 'string' ? (toRequest(d, focus, []) as string) : null;

  if (build.error)
    return <ErrorState title="Could not load the graph" code={build.error.code} message={build.error.message} status={build.errorStatus} onRetry={build.refetch} />;
  if (!build.data) return <LoadingState label="Loading graph…" />;
  const g = build.data;
  const kinds = view.data ? Object.keys(view.data.kinds).sort() : [];
  const set = (p: Partial<Draft>) => setDraft({ ...d, ...p });

  return (
    <div className="flex flex-col gap-3" data-testid="graph-workspace">
      <Panel title="Graph" subtitle={g.edge_semantics}>
        <ResultEnvelope result={build.data.result} compact />
        {g.stale && (
          <p className="mt-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning" role="alert" data-testid="graph-stale">
            Out of date: {g.stale_reason}
          </p>
        )}
      </Panel>
      <Panel title="View" subtitle="Filtering and the node cap are applied on the server; the layout is computed in Python with a fixed seed.">
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-48">
              <Input label="Search nodes" value={d.search} onChange={(e) => set({ search: e.target.value })} />
            </div>
            <div className="w-44">
              <Select
                label="Component"
                value={d.component}
                onChange={(v) => set({ component: v })}
                options={[{ value: '', label: 'All components' }, ...(view.data?.component_sizes ?? []).map((s, i) => ({ value: String(i), label: `#${i + 1} (${s} nodes)` }))]}
              />
            </div>
            <div className="w-24">
              <Input label="Min degree" value={d.minDegree} onChange={(e) => set({ minDegree: e.target.value })} />
            </div>
            <div className="w-32">
              <Select
                label="Centrality"
                value={d.centrality}
                onChange={(v) => set({ centrality: v })}
                options={[
                  { value: 'degree', label: 'Degree' },
                  { value: 'pagerank', label: 'PageRank' },
                ]}
              />
            </div>
            <div className="w-28">
              <Input label="Min centrality" placeholder="0–1" value={d.minCentrality} onChange={(e) => set({ minCentrality: e.target.value })} />
            </div>
            <div className="w-24">
              <Input label="Max nodes" value={d.maxNodes} onChange={(e) => set({ maxNodes: e.target.value })} />
            </div>
            <div className="w-32">
              <Select
                label="Layout"
                value={d.layout}
                onChange={(v) => set({ layout: v })}
                options={[
                  { value: 'layered', label: 'Layered' },
                  { value: 'spring', label: 'Spring' },
                  { value: 'circular', label: 'Circular' },
                ]}
              />
            </div>
            {focus && (
              <div className="w-20">
                <Input label="Hops" value={d.hops} onChange={(e) => set({ hops: e.target.value })} />
              </div>
            )}
            <Button icon={<Filter size={13} aria-hidden="true" />} onClick={() => setApplied(d)} disabled={!!draftErr}>
              Apply filters
            </Button>
          </div>
          {kinds.length > 1 && (
            <div className="flex flex-wrap gap-3" aria-label="Node kinds filter">
              {kinds.map((k) => (
                <Checkbox
                  key={k}
                  label={k}
                  checked={!d.kinds || d.kinds.includes(k)}
                  onChange={(on) => {
                    const cur = d.kinds ?? kinds;
                    const next = on ? [...cur, k] : cur.filter((x) => x !== k);
                    setDraft({ ...d, kinds: next.length === kinds.length ? null : next });
                  }}
                />
              ))}
            </div>
          )}
          {draftErr && <p className="text-xs text-danger">{draftErr}</p>}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {focus && (
              <Button size="sm" variant="secondary" icon={<X size={12} aria-hidden="true" />} onClick={() => setFocus(null)}>
                Neighbourhood of {focus}
              </Button>
            )}
            {highlight && (
              <Button size="sm" variant="secondary" icon={<X size={12} aria-hidden="true" />} onClick={() => setHighlight(null)}>
                Highlight: {highlight.label}
              </Button>
            )}
          </div>
          {view.error && <ErrorState compact title="Could not compute the view" code={view.error.code} message={view.error.message} status={view.errorStatus} onRetry={view.refetch} />}
          {view.data && (
            <>
              <p className="text-xs text-fg-muted" data-testid="view-summary">
                Showing {view.data.shown_nodes} of {view.data.total_nodes} nodes ({view.data.matched_nodes} match the filters) and {view.data.edges.length} of{' '}
                {view.data.total_edges} edges.
                {view.data.omitted_nodes > 0 &&
                  ` Left out by the node cap: ${view.data.omitted_nodes} nodes (${Object.entries(view.data.omitted_by_kind)
                    .map(([k, v]) => `${v} ${k}`)
                    .join(', ')}); selection: ${view.data.selection_rule}.`}
                {view.data.omitted_edges > 0 && ` ${view.data.omitted_edges} edges between shown nodes were left out by the edge cap.`}
                {view.data.filters_applied.length > 0 && ` Filters: ${view.data.filters_applied.join('; ')}.`}
              </p>
              {view.data.nodes.length === 0 ? (
                <p className="text-xs">No nodes match these filters.</p>
              ) : (
                <GraphCanvas view={view.data} selected={selected} highlightNodes={hiNodes} highlightEdges={hiEdges} onSelect={setSelected} />
              )}
            </>
          )}
          {view.loading && !view.data && <LoadingState label="Laying out the graph…" />}
        </div>
      </Panel>
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <AnalysisPanel
          projectId={projectId}
          resultId={resultId}
          directed={directed}
          weighted={g.weight_meaning !== 'none'}
          selected={selected}
          shown={shown}
          onShown={setShown}
          onAnalysed={onAnalysed}
          onSelect={setSelected}
          onHighlight={setHighlight}
        />
        <NodeDetailsPanel
          projectId={projectId}
          resultId={resultId}
          node={selected}
          directed={directed}
          onSelect={setSelected}
          onFocus={(id) => {
            setFocus(id);
            setApplied(d);
          }}
        />
      </div>
    </div>
  );
}
