import { History } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { QueryView } from '@/components/QueryView';
import { Badge, EmptyState, Panel, Select } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { useReviewCenter } from './ReviewCenterProjectView';
import { groupByRound, historySummaryText, historyTypeLabel } from './reviewModel';

export function HistoryTab() {
  const { project, revision } = useReviewCenter();
  const history = useBackendApi(() => endpoints.reviewHistory(project.id), [project.id, revision]);
  const [type, setType] = useState('');
  return (
    <Panel title="Review history" subtitle="Every export, import and verification, grouped by round">
      <QueryView state={history} resource="review history" isEmpty={(d) => d.length === 0} empty={<EmptyState compact icon={History} title="No review activity yet" description="Export a review package to start round 1." />} compact>
        {(events) => {
          const types = [...new Set(events.map((e) => e.type))].sort();
          const groups = groupByRound(type ? events.filter((e) => e.type === type) : events);
          return (
            <div className="flex flex-col gap-3">
              <div className="w-64">
                <Select label="Event type" value={type} onChange={setType} options={[{ value: '', label: 'All types' }, ...types.map((t) => ({ value: t, label: historyTypeLabel(t) }))]} />
              </div>
              {groups.length === 0 && <EmptyState compact title="No events of this type" />}
              <ol className="flex flex-col gap-3" aria-label="Rounds">
                {groups.map((g) => (
                  <li key={g.round ?? 'none'} data-testid={`round-${g.round ?? 'none'}`}>
                    <h3 className="mb-1 text-[13px] font-semibold text-fg">
                      {g.round === null ? 'No round' : `Round ${g.round}`} - {[...new Set(g.events.map((e) => historyTypeLabel(e.type)))].join(', ')}
                    </h3>
                    <ol className="flex flex-col gap-1 border-l-2 border-line pl-3">
                      {g.events.map((e) => (
                        <li key={`${e.type}:${e.id}`} className="text-xs">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge>{historyTypeLabel(e.type)}</Badge>
                            <span className="text-fg-subtle">{formatDateTime(e.created_at)}</span>
                            <span className="font-mono text-[11px] text-fg-muted">{e.id}</span>
                          </div>
                          <p className="mt-0.5 break-words whitespace-pre-wrap text-fg">{historySummaryText(e)}</p>
                        </li>
                      ))}
                    </ol>
                  </li>
                ))}
              </ol>
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}
