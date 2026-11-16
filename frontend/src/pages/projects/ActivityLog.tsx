import { History } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { AuditEvent } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, EmptyState, Table, type Column } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

const ACTOR_TONE = { user: 'accent', system: 'neutral', external_reviewer: 'warning' } as const;

const COLUMNS: ReadonlyArray<Column<AuditEvent>> = [
  { key: 'time', header: 'Time', render: (e) => <span className="font-mono text-xs whitespace-nowrap">{formatDateTime(e.timestamp)}</span> },
  { key: 'actor', header: 'Actor', render: (e) => <Badge tone={ACTOR_TONE[e.actor]}>{e.actor.replace('_', ' ')}</Badge> },
  { key: 'action', header: 'Action', render: (e) => <span className="font-mono text-xs">{e.action}</span> },
  { key: 'target', header: 'Target', render: (e) => <span className="text-xs text-fg-muted">{e.target ?? '—'}</span> },
  {
    key: 'details',
    header: 'Details',
    render: (e) => {
      const keys = Object.keys(e.details);
      if (keys.length === 0) return <span className="text-xs text-fg-subtle">—</span>;
      const text = JSON.stringify(e.details);
      return (
        <span className="line-clamp-1 font-mono text-[11px] text-fg-subtle" title={text}>
          {text}
        </span>
      );
    },
  },
];

export function ActivityLog({ projectId, refreshKey }: { projectId: string; refreshKey: number }) {
  const activity = useBackendApi(() => endpoints.projectActivity(projectId, 100), [projectId, refreshKey]);
  return (
    <QueryView
      state={activity}
      resource="activity"
      compact
      isEmpty={(d) => d.length === 0}
      empty={<EmptyState compact icon={History} title="No activity recorded" />}
    >
      {(events) => <Table caption="Project activity log" columns={COLUMNS} rows={events} rowKey={(e) => String(e.id)} />}
    </QueryView>
  );
}
