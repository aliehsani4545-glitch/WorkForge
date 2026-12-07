/**
 * Dependency explorer over the persisted X-Ray index: find a cell, range or sheet, then list what it reads (upstream)
 * and what reads it (downstream) to a chosen depth. Only the neighbourhood asked for is loaded; the whole graph is
 * never rendered. Range nodes open a paged detail: member cells, who references exactly that range, and whether the
 * analysis expanded it.
 */
import { GitBranch, Search } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { xrayApi } from '@/api/xrayApi';
import type { GraphDirection, XRayGraphNode, XRayGraphQuery, XRayNodeHit, XRayRangeDetail } from '@/api/xrayTypes';
import { Badge, Button, EmptyState, ErrorState, Input, LoadingState, Panel, Select, Table, type Column } from '@/components/ui';

import { Mono } from './CappedTable';
import { boundedInt, EXPLORER_DEPTH, EXPLORER_LIMIT, RANGE_PAGE, splitByDirection, VALUE_STATE_LABEL } from './explorerModel';

const DIRECTIONS: ReadonlyArray<{ value: GraphDirection; label: string }> = [
  { value: 'both', label: 'Upstream and downstream' },
  { value: 'upstream', label: 'Upstream (what it reads)' },
  { value: 'downstream', label: 'Downstream (what reads it)' },
];

function stateText(s: string | null | undefined): string {
  if (!s) return '—';
  return VALUE_STATE_LABEL[s] ?? s;
}

function NodeTable({ caption, nodes, onOpen, testId }: { caption: string; nodes: readonly XRayGraphNode[]; onOpen: (n: XRayGraphNode) => void; testId: string }) {
  const columns: ReadonlyArray<Column<XRayGraphNode>> = [
    { key: 'depth', header: 'Depth', align: 'right', render: (n) => n.depth },
    {
      key: 'id', header: 'Cell or range', render: (n) => (
        <button type="button" className="text-left font-mono text-xs text-accent underline-offset-2 hover:underline break-all" onClick={() => onOpen(n)}>{n.id}</button>
      ),
    },
    { key: 'kind', header: 'Kind', render: (n) => <Badge tone={n.kind === 'range' ? 'info' : n.kind === 'formula' ? 'accent' : 'neutral'}>{n.kind}</Badge> },
    { key: 'formula', header: 'Formula', render: (n) => (n.formula ? <Mono>{n.formula}</Mono> : n.cell_count ? <span className="text-xs">{n.cell_count.toLocaleString()} cells</span> : '—') },
    { key: 'state', header: 'Value', render: (n) => <span className={`text-xs ${n.value_state === 'missing_cache' ? 'text-warning' : ''}`}>{stateText(n.value_state)}</span> },
  ];
  return (
    <div className="flex flex-col gap-1" data-testid={testId}>
      <p className="text-xs font-semibold text-fg">{caption} <span className="font-normal text-fg-muted">({nodes.length.toLocaleString()})</span></p>
      {nodes.length === 0 ? <p className="text-xs text-fg-muted">None within this depth.</p> : (
        <div className="max-h-[360px] overflow-auto rounded-md border border-line">
          <Table caption={caption} columns={columns} rows={nodes} rowKey={(n) => n.id} />
        </div>
      )}
    </div>
  );
}

function RangeDetail({ projectId, fileId, refText }: { projectId: string; fileId: string; refText: string }) {
  const [offset, setOffset] = useState(0);
  const state = useBackendApi(() => xrayApi.range(projectId, fileId, refText, offset, RANGE_PAGE), [projectId, fileId, refText, offset]);
  if (state.error) return <ErrorState compact title="Could not load the range" code={state.error.code} message={state.error.message} status={state.errorStatus} onRetry={state.refetch} />;
  if (!state.data) return <LoadingState label="Loading range…" />;
  const d: XRayRangeDetail = state.data;
  const end = d.members_offset + d.members.length;
  return (
    <div className="flex flex-col gap-2 rounded-md border border-line p-3 text-xs" data-testid="range-detail">
      <p className="font-semibold text-fg"><span className="font-mono">{d.range}</span> · {d.cell_count.toLocaleString()} cells</p>
      <p className="text-fg-muted">
        {d.formula_cells.toLocaleString()} formula · {d.constant_cells.toLocaleString()} constant · {d.empty_cells.toLocaleString()} empty cells.{' '}
        {d.expanded_in_analysis ? 'The analysis expanded this range into cell-level dependencies.' : `Not expanded in the analysis${d.reason ? ` (${d.reason.replace(/_/g, ' ')})` : ''}: formulas depend on it as one range node.`}
      </p>
      <p className="text-fg-muted">
        Referenced exactly by {d.referenced_exactly_total.toLocaleString()} formula(s); {d.overlapping_references.toLocaleString()} reference(s) overlap it.
        {d.referenced_exactly_by.length > 0 && <> E.g. {d.referenced_exactly_by.slice(0, 10).map((r) => <Mono key={r}>{r}</Mono>).reduce<ReactNode[]>((acc, el, i) => (i ? [...acc, ', ', el] : [el]), [])}</>}
      </p>
      {d.notes.length > 0 && <ul className="list-disc pl-5 text-warning">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <NodeTable caption={`Formula and constant cells ${d.members_total ? `${(d.members_offset + 1).toLocaleString()}–${end.toLocaleString()} of ${d.members_total.toLocaleString()}` : ''}`}
        nodes={d.members} onOpen={() => undefined} testId="range-members" />
      <div className="flex gap-2">
        <Button size="sm" variant="secondary" disabled={d.members_offset === 0} onClick={() => setOffset(Math.max(0, d.members_offset - RANGE_PAGE))}>Previous</Button>
        <Button size="sm" variant="secondary" disabled={end >= d.members_total} onClick={() => setOffset(end)}>Next</Button>
      </div>
    </div>
  );
}

export function DependencyExplorer({ projectId, fileId }: { projectId: string; fileId: string }) {
  const status = useBackendApi(() => xrayApi.indexStatus(projectId, fileId), [projectId, fileId]);
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<XRayNodeHit[] | null>(null);
  const [refText, setRefText] = useState('');
  const [direction, setDirection] = useState<GraphDirection>('both');
  const [depth, setDepth] = useState(String(EXPLORER_DEPTH.default));
  const [limit, setLimit] = useState(String(EXPLORER_LIMIT.default));
  const [result, setResult] = useState<XRayGraphQuery | null>(null);
  const [range, setRange] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const depthN = boundedInt(depth, EXPLORER_DEPTH.min, EXPLORER_DEPTH.max);
  const limitN = boundedInt(limit, EXPLORER_LIMIT.min, EXPLORER_LIMIT.max);

  if (status.error) return <ErrorState compact title="Could not read the dependency index" code={status.error.code} message={status.error.message} status={status.errorStatus} onRetry={status.refetch} />;
  if (!status.data) return <LoadingState label="Checking the dependency index…" />;
  if (!status.data.available) {
    return <EmptyState compact icon={GitBranch} title="No dependency index for this analysis" description="This X-Ray was made by an earlier engine version or its index was removed. Re-analyse the workbook to explore dependencies." />;
  }

  const search = async (e: FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    setError(null);
    const r = await xrayApi.search(projectId, fileId, q.trim(), 25);
    if (r.ok) setHits(r.data);
    else setError(r.error.message);
  };
  const explore = async (ref: string) => {
    if (depthN === null || limitN === null) return;
    setRefText(ref);
    setRange(null);
    setLoading(true);
    setError(null);
    const r = await xrayApi.graph(projectId, fileId, ref, direction, depthN, limitN);
    setLoading(false);
    if (r.ok) {
      setResult(r.data);
      if (r.data.nodes[0]?.kind === 'range') setRange(r.data.center);
    } else {
      setResult(null);
      setError(r.error.message);
    }
  };
  const open = (n: XRayGraphNode) => (n.kind === 'range' ? setRange(n.id) : void explore(n.id));
  const split = result ? splitByDirection(result) : null;

  return (
    <div className="flex flex-col gap-3" data-testid="dependency-explorer">
      <p className="text-xs text-fg-muted">
        Find a cell, range or sheet and list its precedents (upstream) and dependents (downstream). Only the part you ask for is loaded, at most{' '}
        {EXPLORER_LIMIT.max.toLocaleString()} nodes per query; the full graph is never drawn. Nothing is evaluated.
      </p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => void search(e)}>
        <div className="w-72"><Input label="Find a cell, range or sheet" placeholder="Sheet!B12" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Button type="submit" size="sm" variant="secondary" icon={<Search size={13} aria-hidden="true" />} disabled={!q.trim()}>Search</Button>
      </form>
      {hits && (
        hits.length === 0 ? <p className="text-xs text-fg-muted">No cell, range or sheet matches “{q}”.</p> : (
          <ul className="flex flex-wrap gap-1.5" aria-label="Search results" data-testid="explorer-hits">
            {hits.map((h) => (
              <li key={h.id}>
                <button type="button" onClick={() => void explore(h.id)} disabled={h.kind === 'sheet'} title={h.kind === 'sheet' ? 'Choose a cell or range on this sheet' : undefined}
                  className="rounded border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-fg disabled:opacity-60">
                  {h.id} <span className="text-fg-muted">({h.kind})</span>
                </button>
              </li>
            ))}
          </ul>
        )
      )}
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-60"><Select label="Direction" value={direction} options={DIRECTIONS} onChange={setDirection} /></div>
        <div className="w-28"><Input label="Depth" inputMode="numeric" value={depth} onChange={(e) => setDepth(e.target.value)} error={depthN === null ? `${EXPLORER_DEPTH.min}–${EXPLORER_DEPTH.max}` : undefined} /></div>
        <div className="w-32"><Input label="Max nodes" inputMode="numeric" value={limit} onChange={(e) => setLimit(e.target.value)} error={limitN === null ? `${EXPLORER_LIMIT.min}–${EXPLORER_LIMIT.max.toLocaleString()}` : undefined} /></div>
        {refText && <Button size="sm" variant="secondary" onClick={() => void explore(refText)} disabled={depthN === null || limitN === null} loading={loading}>Refresh {refText}</Button>}
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      {result && split && (
        <Panel title={<span className="font-mono normal-case">{result.center}</span>} subtitle={`${result.nodes.length.toLocaleString()} nodes · ${result.edges.length.toLocaleString()} edges · depth ${result.depth}`}>
          <div className="flex flex-col gap-3" data-testid="explorer-result">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {result.complete ? <Badge tone="success">complete within this depth</Badge> : <Badge tone="warning">incomplete</Badge>}
              {result.truncated && <Badge tone="warning">truncated at {result.limit.toLocaleString()} nodes</Badge>}
              {split.center?.formula && <Mono>{split.center.formula}</Mono>}
              {split.center && <span className="text-fg-muted">{stateText(split.center.value_state)}</span>}
            </div>
            {result.notes.length > 0 && <ul className="list-disc pl-5 text-xs text-warning">{result.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
            {result.direction !== 'downstream' && <NodeTable caption="Upstream: what it reads" nodes={split.upstream} onOpen={open} testId="explorer-upstream" />}
            {result.direction !== 'upstream' && <NodeTable caption="Downstream: what reads it" nodes={split.downstream} onOpen={open} testId="explorer-downstream" />}
          </div>
        </Panel>
      )}
      {range && <RangeDetail key={range} projectId={projectId} fileId={fileId} refText={range} />}
    </div>
  );
}
