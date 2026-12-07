import { Highlighter, Play } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { graphApi } from '@/api/graphApi';
import type {
  AnalysisKind,
  AnalysisParams,
  CentralityMeasureName,
  CentralityResult,
  CommunitiesResult,
  ComponentsResult,
  CyclesResult,
  DependencyResult,
  GraphAnalysisPayload,
  LongestChainResult,
  NodeGroup,
  NodeRef,
  PathsResult,
} from '@/api/graphTypes';
import { resultsApi } from '@/api/resultsApi';
import type { AnalysisResultWithPayload } from '@/api/resultsTypes';
import { Badge, Button, Checkbox, ErrorState, Input, Panel, Select, Tabs } from '@/components/ui';
import { ExportBar } from '@/components/export/ExportButton';

import { ResultEnvelope } from './ResultEnvelope';
import { ANALYSIS_LABELS, pathHighlight } from './graphModel';
import { useJobRun } from './useJobRun';

export interface Highlight {
  nodes: string[];
  edges: string[];
  label: string;
}

interface Ctx {
  onSelect: (id: string) => void;
  onHighlight: (h: Highlight) => void;
}

const TABS = (Object.keys(ANALYSIS_LABELS) as AnalysisKind[]).map((k) => ({ value: k, label: ANALYSIS_LABELS[k] }));

function NodeChip({ n, onSelect }: { n: NodeRef; onSelect: (id: string) => void }) {
  return (
    <button type="button" className="rounded border border-line px-1 font-mono text-[11px] text-accent hover:bg-surface-3" onClick={() => onSelect(n.id)} title={`${n.kind}: ${n.id}`}>
      {n.label}
    </button>
  );
}

function NodeList({ nodes, onSelect, more = 0 }: { nodes: NodeRef[]; onSelect: (id: string) => void; more?: number }) {
  return (
    <div className="flex flex-wrap gap-1">
      {nodes.map((n) => (
        <NodeChip key={n.id} n={n} onSelect={onSelect} />
      ))}
      {more > 0 && <span className="text-xs text-fg-subtle">and {more} more</span>}
    </div>
  );
}

/** Node id input with suggestions from the server-side search. */
function NodeInput({ label, value, onChange, projectId, resultId, selected }: { label: string; value: string; onChange: (v: string) => void; projectId: string; resultId: string; selected: string | null }) {
  const [focused, setFocused] = useState(false);
  const hits = useBackendApi(() => graphApi.search(projectId, resultId, value, 8), [projectId, resultId, value], { enabled: focused && value.length > 0 });
  return (
    <div className="relative w-56">
      <Input label={label} value={value} onChange={(e) => onChange(e.target.value)} onFocus={() => setFocused(true)} onBlur={() => setTimeout(() => setFocused(false), 150)} />
      {selected && selected !== value && (
        <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => onChange(selected)}>
          Use selected node
        </button>
      )}
      {focused && hits.data && hits.data.length > 0 && !(hits.data.length === 1 && hits.data[0]!.id === value) && (
        <ul className="absolute z-10 mt-1 max-h-48 w-full overflow-auto rounded-md border border-line bg-surface shadow" role="listbox" aria-label={`${label} suggestions`}>
          {hits.data.map((h) => (
            <li key={h.id}>
              <button type="button" role="option" aria-selected={h.id === value} className="block w-full truncate px-2 py-1 text-left text-xs hover:bg-surface-3" onMouseDown={() => onChange(h.id)}>
                {h.label} <span className="text-fg-subtle">({h.kind})</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Groups({ groups, total, label, ctx }: { groups: NodeGroup[]; total: number; label: string; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-2">
      {groups.slice(0, 20).map((g) => (
        <div key={g.index} className="flex flex-col gap-1">
          <div className="flex items-center gap-2 text-xs">
            <span className="font-semibold">
              {label} #{g.index + 1}
            </span>
            <span className="text-fg-muted">{g.size} nodes</span>
            <Button size="sm" variant="ghost" icon={<Highlighter size={12} aria-hidden="true" />} onClick={() => ctx.onHighlight({ nodes: g.nodes.map((n) => n.id), edges: [], label: `${label} #${g.index + 1}` })}>
              Highlight
            </Button>
          </div>
          <NodeList nodes={g.nodes.slice(0, 40)} onSelect={ctx.onSelect} more={g.size - Math.min(40, g.nodes.length)} />
        </div>
      ))}
      {total > Math.min(groups.length, 20) && <p className="text-xs text-fg-subtle">{total - Math.min(groups.length, 20)} more not shown.</p>}
    </div>
  );
}

function ComponentsView({ r, ctx }: { r: ComponentsResult; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">
        {r.weak_count} {r.directed ? 'weakly connected' : 'connected'} components
        {r.strong_count !== null ? `, ${r.strong_count} strongly connected (${r.strong_nontrivial.length} with more than one node)` : ''}, {r.isolated_count} isolated nodes.
      </p>
      <Groups groups={r.weak} total={r.weak_count} label="Component" ctx={ctx} />
      {r.strong_nontrivial.length > 0 && (
        <>
          <h4 className="text-xs font-semibold">Strongly connected (mutually reachable)</h4>
          <Groups groups={r.strong_nontrivial} total={r.strong_nontrivial.length} label="Strong component" ctx={ctx} />
        </>
      )}
    </div>
  );
}

function PathsView({ r, ctx }: { r: PathsResult; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-2" data-testid="paths-view">
      <p className="text-xs text-fg-muted">{r.explanation}</p>
      {r.paths.map((p, i) => (
        <div key={i} className="flex flex-col gap-1 rounded border border-line p-2">
          <div className="flex items-center gap-2 text-xs">
            <span className="font-semibold">Path {i + 1}</span>
            <span className="text-fg-muted">
              {p.hops} hops{p.distance !== null && r.mode === 'weighted' ? `, distance ${p.distance}` : ''}
            </span>
            <Button size="sm" variant="ghost" icon={<Highlighter size={12} aria-hidden="true" />} onClick={() => ctx.onHighlight({ ...pathHighlight(p.nodes), label: `Path ${i + 1}` })}>
              Highlight
            </Button>
          </div>
          <ol className="flex flex-col gap-0.5 text-xs">
            {p.steps.map((s, j) => (
              <li key={j}>
                <NodeChip n={p.nodes[j]!} onSelect={ctx.onSelect} /> → <NodeChip n={p.nodes[j + 1]!} onSelect={ctx.onSelect} />{' '}
                <span className="text-fg-subtle">
                  {s.kind}
                  {s.weight !== null ? `, weight ${s.weight}` : ''}
                </span>
                {s.evidence[0] && <span className="ml-1 font-mono text-fg-subtle">[{s.evidence[0].detail ?? s.evidence[0].ref}]</span>}
              </li>
            ))}
          </ol>
        </div>
      ))}
      {r.truncated && <p className="text-xs text-warning">More paths exist than are listed.</p>}
    </div>
  );
}

function CentralityView({ r, ctx }: { r: CentralityResult; ctx: Ctx }) {
  const [measure, setMeasure] = useState<CentralityMeasureName>('pagerank');
  const m = r.measures.find((x) => x.measure === measure) ?? r.measures[0]!;
  return (
    <div className="flex flex-col gap-2">
      <div className="w-48">
        <Select label="Measure" value={m.measure} onChange={setMeasure} options={r.measures.map((x) => ({ value: x.measure, label: x.measure.replace('_', ' ') }))} />
      </div>
      <p className="text-xs text-fg-muted">
        {m.method}
        {m.basis === 'estimated' && (
          <Badge tone="warning" className="ml-2">
            estimate
          </Badge>
        )}
        {m.note ? ` — ${m.note}` : ''}
      </p>
      {m.computed ? (
        <table className="w-full text-xs" aria-label="Centrality ranking">
          <thead>
            <tr className="text-left text-fg-muted">
              <th className="py-1">Rank</th>
              <th>Node</th>
              <th>Kind</th>
              <th className="text-right">Value</th>
            </tr>
          </thead>
          <tbody>
            {m.top.map((n) => (
              <tr key={n.id} className="border-t border-line">
                <td className="py-0.5">{n.rank}</td>
                <td>
                  <NodeChip n={n} onSelect={ctx.onSelect} />
                </td>
                <td className="text-fg-muted">{n.kind}</td>
                <td className="text-right font-mono">{n.value.toPrecision(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-xs text-warning">Not computed for this graph.</p>
      )}
    </div>
  );
}

function CyclesView({ r, ctx }: { r: CyclesResult; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">
        {r.method}. {r.cycles.length}
        {r.truncated ? '+' : ''} cycles listed{r.cyclic_component_count !== null ? `; ${r.cyclic_component_count} components contain cycles` : ''}; {r.self_loop_count} self-loops.
      </p>
      {r.cycles.slice(0, 50).map((c, i) => (
        <div key={i} className="flex flex-wrap items-center gap-1 text-xs">
          <span className="font-semibold">#{i + 1}</span>
          <NodeList nodes={c.nodes} onSelect={ctx.onSelect} />
          <Button size="sm" variant="ghost" icon={<Highlighter size={12} aria-hidden="true" />} onClick={() => ctx.onHighlight({ ...pathHighlight(c.nodes, true), label: `Cycle ${i + 1}` })}>
            Highlight
          </Button>
        </div>
      ))}
      {r.cycles.length === 0 && <p className="text-xs">No cycles found.</p>}
    </div>
  );
}

function CommunitiesView({ r, ctx }: { r: CommunitiesResult; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">
        {r.method}. {r.community_count} communities, modularity {r.modularity === null ? 'undefined' : r.modularity.toFixed(3)}. A heuristic partition, not a fact about the data.
      </p>
      <Groups groups={r.communities} total={r.community_count} label="Community" ctx={ctx} />
    </div>
  );
}

function DependencyView({ r, ctx }: { r: DependencyResult; ctx: Ctx }) {
  const down = r.downstream.flatMap((l) => l.nodes);
  const up = r.upstream.flatMap((l) => l.nodes);
  const side = (title: string, levels: DependencyResult['upstream'], count: number, byKind: Record<string, number>, nodes: NodeRef[]) => (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-2 text-xs">
        <span className="font-semibold">
          {title}: {count} nodes
        </span>
        <span className="text-fg-muted">{Object.entries(byKind).map(([k, v]) => `${v} ${k}`).join(', ')}</span>
        {count > 0 && (
          <Button size="sm" variant="ghost" icon={<Highlighter size={12} aria-hidden="true" />} onClick={() => ctx.onHighlight({ nodes: [r.node.id, ...nodes.slice(0, 300).map((n) => n.id)], edges: [], label: `${title} of ${r.node.label}` })}>
            Highlight
          </Button>
        )}
      </div>
      {levels.map((l) => (
        <div key={l.depth} className="flex items-start gap-2 text-xs">
          <span className="w-16 shrink-0 text-fg-muted">Level {l.depth}</span>
          <NodeList nodes={l.nodes.slice(0, 40)} onSelect={ctx.onSelect} more={l.count - Math.min(40, l.nodes.length)} />
        </div>
      ))}
    </div>
  );
  return (
    <div className="flex flex-col gap-3" data-testid="dependency-view">
      <p className="text-xs text-fg-muted">{r.edge_semantics}</p>
      {side('Downstream (impact)', r.downstream, r.downstream_count, r.downstream_by_kind, down)}
      {side('Upstream (depends on)', r.upstream, r.upstream_count, r.upstream_by_kind, up)}
    </div>
  );
}

function ChainView({ r, ctx }: { r: LongestChainResult; ctx: Ctx }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">
        {r.on_condensation
          ? `The graph has cycles; the chain runs between strongly connected components (each counts as one step): ${r.length} steps.`
          : `Longest chain in the acyclic graph: ${r.length} steps${r.distance !== null ? `, distance ${r.distance}` : ''}.`}
      </p>
      <div className="flex items-center gap-2">
        <NodeList nodes={r.chain} onSelect={ctx.onSelect} />
        {r.chain.length > 0 && (
          <Button size="sm" variant="ghost" icon={<Highlighter size={12} aria-hidden="true" />} onClick={() => ctx.onHighlight({ ...pathHighlight(r.chain), label: 'Longest chain' })}>
            Highlight
          </Button>
        )}
      </div>
    </div>
  );
}

export function AnalysisBody({ payload, ctx }: { payload: GraphAnalysisPayload; ctx: Ctx }) {
  const r = payload.result;
  switch (payload.analysis) {
    case 'components':
      return <ComponentsView r={r as ComponentsResult} ctx={ctx} />;
    case 'paths':
      return <PathsView r={r as PathsResult} ctx={ctx} />;
    case 'centrality':
      return <CentralityView r={r as CentralityResult} ctx={ctx} />;
    case 'cycles':
      return <CyclesView r={r as CyclesResult} ctx={ctx} />;
    case 'communities':
      return <CommunitiesView r={r as CommunitiesResult} ctx={ctx} />;
    case 'dependency':
      return <DependencyView r={r as DependencyResult} ctx={ctx} />;
    default:
      return <ChainView r={r as LongestChainResult} ctx={ctx} />;
  }
}

/** Analysis forms (one per tab), the Run action, and the latest result. */
export function AnalysisPanel({
  projectId,
  resultId,
  directed,
  weighted,
  selected,
  shown,
  onShown,
  onAnalysed,
  onSelect,
  onHighlight,
}: {
  projectId: string;
  resultId: string;
  directed: boolean;
  weighted: boolean;
  selected: string | null;
  shown: AnalysisResultWithPayload<GraphAnalysisPayload> | null;
  onShown: (r: AnalysisResultWithPayload<GraphAnalysisPayload> | null) => void;
  onAnalysed: () => void;
  onSelect: (id: string) => void;
  onHighlight: (h: Highlight) => void;
}) {
  const ready = useBackendStatus().state === 'ready';
  const [tab, setTab] = useState<AnalysisKind>('components');
  const [source, setSource] = useState('');
  const [target, setTarget] = useState('');
  const [mode, setMode] = useState<'shortest' | 'weighted' | 'all_simple'>('shortest');
  const [ignoreDir, setIgnoreDir] = useState(false);
  const [maxHops, setMaxHops] = useState('6');
  const [node, setNode] = useState('');
  const [depth, setDepth] = useState('');
  const [useWeights, setUseWeights] = useState(false);
  const [seed, setSeed] = useState('0');
  const [maxLen, setMaxLen] = useState('');
  const job = useJobRun();
  const [loadError, setLoadError] = useState<string | null>(null);

  const int = (s: string, lo: number, hi: number): number | null | 'bad' => {
    if (s.trim() === '') return null;
    const n = Number(s);
    return Number.isInteger(n) && n >= lo && n <= hi ? n : 'bad';
  };
  let params: AnalysisParams | null = null;
  let invalid: string | null = null;
  const hops = int(maxHops, 1, 12);
  const dep = int(depth, 1, 1000);
  const sd = int(seed, 0, 2 ** 31 - 1);
  const ml = int(maxLen, 1, 100);
  switch (tab) {
    case 'components':
      params = { analysis: 'components' };
      break;
    case 'paths':
      if (!source || !target) invalid = 'Choose a source and a target node.';
      else if (hops === 'bad' || hops === null) invalid = 'Max hops must be 1–12.';
      else params = { analysis: 'paths', source, target, mode, ignore_direction: ignoreDir, max_hops: hops };
      break;
    case 'centrality':
      params = { analysis: 'centrality', use_weights: useWeights };
      break;
    case 'cycles':
      if (ml === 'bad') invalid = 'Max cycle length must be 1–100.';
      else params = { analysis: 'cycles', max_length: ml };
      break;
    case 'communities':
      if (sd === 'bad' || sd === null) invalid = 'Seed must be a whole number ≥ 0.';
      else params = { analysis: 'communities', seed: sd, use_weights: useWeights };
      break;
    case 'dependency':
      if (!node) invalid = 'Choose a node.';
      else if (dep === 'bad') invalid = 'Max depth must be 1–1000.';
      else params = { analysis: 'dependency', node, max_depth: dep };
      break;
    case 'longest_chain':
      params = { analysis: 'longest_chain', use_weights: useWeights };
      break;
  }
  const needsDirected = (tab === 'dependency' || tab === 'longest_chain') && !directed;

  const run = async () => {
    if (!params) return;
    setLoadError(null);
    const body = { graph_result_id: resultId, params };
    const done = await job.run(() => graphApi.analyse(projectId, body));
    const rid = (done?.result as { result_id?: string } | null | undefined)?.result_id;
    if (!rid) return;
    onAnalysed();
    const r = await resultsApi.get<GraphAnalysisPayload>(projectId, rid);
    if (r.ok) onShown(r.data);
    else setLoadError(r.error.message);
  };
  const ctx: Ctx = { onSelect, onHighlight };
  const nodeInput = (label: string, v: string, set: (s: string) => void) => (
    <NodeInput label={label} value={v} onChange={set} projectId={projectId} resultId={resultId} selected={selected} />
  );

  return (
    <Panel title="Analyses" subtitle="Each run is stored in the results index with its parameters and findings.">
      <Tabs items={TABS} value={tab} onChange={setTab} label="Analysis">
        <div className="flex flex-col gap-3 pt-3">
          <div className="flex flex-wrap items-start gap-3">
            {tab === 'paths' && (
              <>
                {nodeInput('Source node', source, setSource)}
                {nodeInput('Target node', target, setTarget)}
                <div className="w-44">
                  <Select
                    label="Mode"
                    value={mode}
                    onChange={setMode}
                    options={[
                      { value: 'shortest', label: 'Shortest (fewest hops)' },
                      ...(weighted ? [{ value: 'weighted' as const, label: 'Weighted shortest' }] : []),
                      { value: 'all_simple', label: 'All simple paths' },
                    ]}
                  />
                </div>
                {mode === 'all_simple' && (
                  <div className="w-28">
                    <Input label="Max hops" value={maxHops} onChange={(e) => setMaxHops(e.target.value)} />
                  </div>
                )}
                {directed && (
                  <div className="pt-5">
                    <Checkbox checked={ignoreDir} onChange={setIgnoreDir} label="Ignore direction" />
                  </div>
                )}
              </>
            )}
            {tab === 'dependency' && (
              <>
                {nodeInput('Node', node, setNode)}
                <div className="w-28">
                  <Input label="Max depth" placeholder="all" value={depth} onChange={(e) => setDepth(e.target.value)} />
                </div>
              </>
            )}
            {tab === 'cycles' && (
              <div className="w-36">
                <Input label="Max cycle length" placeholder="no limit" value={maxLen} onChange={(e) => setMaxLen(e.target.value)} />
              </div>
            )}
            {tab === 'communities' && (
              <div className="w-28">
                <Input label="Seed" value={seed} onChange={(e) => setSeed(e.target.value)} />
              </div>
            )}
            {(tab === 'centrality' || tab === 'communities' || tab === 'longest_chain') && weighted && (
              <div className="pt-5">
                <Checkbox checked={useWeights} onChange={setUseWeights} label="Use edge weights" />
              </div>
            )}
          </div>
          {needsDirected && <p className="text-xs text-warning">This analysis needs a directed graph; on this graph it is reported as not computable.</p>}
          {invalid && <p className="text-xs text-fg-muted">{invalid}</p>}
          <div>
            <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => void run()} disabled={!ready || !params || job.running} loading={job.running}>
              Run {ANALYSIS_LABELS[tab].toLowerCase()}
            </Button>
          </div>
          {job.error && <ErrorState compact title="Analysis failed" code={job.error.code} message={job.error.message} status={job.error.status} />}
          {loadError && <ErrorState compact title="Could not load the analysis result" code="load_failed" message={loadError} />}
        </div>
      </Tabs>
      {shown && (
        <div className="mt-4 flex flex-col gap-3 border-t border-line pt-3" data-testid="analysis-result">
          <ExportBar projectId={projectId} module="graph_studio" source={{ kind: 'result', result_id: shown.result.id }} />
          <ResultEnvelope result={shown.result} />
          <AnalysisBody payload={shown.payload} ctx={ctx} />
        </div>
      )}
    </Panel>
  );
}
