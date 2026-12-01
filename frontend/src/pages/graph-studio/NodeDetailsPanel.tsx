import { Crosshair } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { graphApi } from '@/api/graphApi';
import type { GraphEvidence, Neighbour } from '@/api/graphTypes';
import { Badge, Button, EmptyState, ErrorState, Panel, Spinner } from '@/components/ui';

function EvidenceList({ items, total }: { items: GraphEvidence[]; total: number }) {
  if (items.length === 0) return <p className="text-xs text-fg-subtle">No source evidence recorded.</p>;
  return (
    <ul className="flex flex-col gap-1" aria-label="Evidence">
      {items.map((e, i) => (
        <li key={i} className="text-xs" data-testid="node-evidence">
          <Badge>{e.kind}</Badge> <span className="font-mono">{e.ref}</span>
          {e.detail && <div className="ml-1 break-words font-mono text-fg-muted">{e.detail}</div>}
        </li>
      ))}
      {total > items.length && <li className="text-xs text-fg-subtle">{total - items.length} more not listed.</li>}
    </ul>
  );
}

function NeighbourList({ title, items, truncated, onSelect }: { title: string; items: Neighbour[]; truncated: boolean; onSelect: (id: string) => void }) {
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold text-fg-muted">
        {title} ({items.length}
        {truncated ? '+' : ''})
      </h4>
      {items.length === 0 ? (
        <p className="text-xs text-fg-subtle">None.</p>
      ) : (
        <ul className="flex max-h-48 flex-col gap-0.5 overflow-auto">
          {items.map((n) => (
            <li key={n.node.id} className="text-xs">
              <button type="button" className="text-left text-accent hover:underline" onClick={() => onSelect(n.node.id)}>
                {n.node.label}
              </button>{' '}
              <span className="text-fg-subtle">
                {n.edge.kind}
                {n.edge.weight !== null ? `, weight ${n.edge.weight}` : ''}
                {n.edge.count > 1 ? `, ${n.edge.count} records` : ''}
              </span>
              {n.edge.evidence[0] && <div className="ml-2 truncate font-mono text-fg-subtle" title={n.edge.evidence[0].detail ?? n.edge.evidence[0].ref}>{n.edge.evidence[0].detail ?? n.edge.evidence[0].ref}</div>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function NodeDetailsPanel({
  projectId,
  resultId,
  node,
  directed,
  onSelect,
  onFocus,
}: {
  projectId: string;
  resultId: string;
  node: string | null;
  directed: boolean;
  onSelect: (id: string) => void;
  onFocus: (id: string) => void;
}) {
  const detail = useBackendApi(() => graphApi.node(projectId, resultId, node ?? ''), [projectId, resultId, node], { enabled: node !== null });
  return (
    <Panel title="Node details" className="min-w-0">
      {node === null ? (
        <EmptyState compact title="No node selected" description="Click a node in the graph or in an analysis result." />
      ) : detail.error ? (
        <ErrorState compact title="Could not load the node" code={detail.error.code} message={detail.error.message} status={detail.errorStatus} onRetry={detail.refetch} />
      ) : !detail.data || detail.data.node.id !== node ? (
        <Spinner label="Loading node…" />
      ) : (
        <div className="flex flex-col gap-3" data-testid="node-details">
          <div>
            <div className="flex items-center gap-2">
              <span className="break-all font-mono text-sm font-semibold">{detail.data.node.label}</span>
              <Badge tone="accent">{detail.data.node.kind}</Badge>
            </div>
            <p className="text-xs text-fg-muted">
              {directed ? `In-degree ${detail.data.in_degree}, out-degree ${detail.data.out_degree}` : `Degree ${detail.data.in_degree}`}
            </p>
            <Button size="sm" variant="ghost" icon={<Crosshair size={13} aria-hidden="true" />} onClick={() => onFocus(node)}>
              Show neighbourhood
            </Button>
          </div>
          {Object.keys(detail.data.node.attrs).length > 0 && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
              {Object.entries(detail.data.node.attrs).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-fg-muted">{k}</dt>
                  <dd className="break-words font-mono">{v === null ? '—' : String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
          <div>
            <h4 className="mb-1 text-xs font-semibold text-fg-muted">Source evidence</h4>
            <EvidenceList items={detail.data.node.evidence} total={detail.data.node.evidence_total} />
          </div>
          <NeighbourList
            title={directed ? 'Upstream (edges in)' : 'Neighbours'}
            items={detail.data.predecessors}
            truncated={detail.data.predecessors_truncated}
            onSelect={onSelect}
          />
          {directed && <NeighbourList title="Downstream (edges out)" items={detail.data.successors} truncated={detail.data.successors_truncated} onSelect={onSelect} />}
        </div>
      )}
    </Panel>
  );
}
