import { History } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { GRAPH_MODULE } from '@/api/graphApi';
import { resultsApi } from '@/api/resultsApi';
import type { AnalysisResultSummary } from '@/api/resultsTypes';
import { QueryView } from '@/components/QueryView';
import { Badge, EmptyState, Panel } from '@/components/ui';

function kindLabel(kind: string): string {
  return kind === 'graph_build' ? 'graph' : kind.replace(/^graph_/, '').replace('_', ' ');
}

/** Graph Studio results from the shared results index, newest first. */
export function GraphHistory({ projectId, nonce, activeId, onOpen }: { projectId: string; nonce: number; activeId: string | null; onOpen: (r: AnalysisResultSummary) => void }) {
  const list = useBackendApi(() => resultsApi.list(projectId, { module: GRAPH_MODULE, limit: 100 }), [projectId, nonce]);
  return (
    <Panel title="History" subtitle="Stored graphs and analyses (results index)">
      <QueryView
        state={list}
        resource="results"
        compact
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState compact icon={History} title="No graphs yet" description="Build a graph from a source above." />}
      >
        {(rows) => (
          <ul className="flex max-h-72 flex-col gap-1 overflow-auto" aria-label="Graph history">
            {rows.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => onOpen(r)}
                  className={`flex w-full items-center gap-2 rounded px-2 py-1 text-left text-xs hover:bg-surface-3 ${r.id === activeId ? 'bg-surface-3' : ''}`}
                  data-testid="history-row"
                >
                  <Badge tone={r.kind === 'graph_build' ? 'accent' : 'neutral'}>{kindLabel(r.kind)}</Badge>
                  <span className="min-w-0 flex-1 truncate">{r.title}</span>
                  {r.status !== 'completed' && <Badge tone="warning">{r.status.replace('_', ' ')}</Badge>}
                  <span className="shrink-0 text-fg-subtle">{new Date(r.created_at).toLocaleString()}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}
