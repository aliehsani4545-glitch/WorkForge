import { ListTodo, RefreshCw } from 'lucide-react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Job } from '@/api/types';
import { JobStatusBadge } from '@/components/JobStatusBadge';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel, Table, type Column } from '@/components/ui';
import { formatRelative } from '@/lib/format';

const COLUMNS: ReadonlyArray<Column<Job>> = [
  { key: 'kind', header: 'Kind', render: (j) => <span className="font-mono text-xs">{j.kind}</span> },
  { key: 'status', header: 'Status', render: (j) => <JobStatusBadge status={j.status} /> },
  {
    key: 'progress',
    header: 'Progress',
    align: 'right',
    render: (j) => <span className="font-mono text-xs">{j.progress === null ? '—' : `${Math.round(j.progress * 100)}%`}</span>,
  },
  {
    key: 'message',
    header: 'Message',
    render: (j) => <span className="line-clamp-1 text-xs text-fg-muted">{j.error ? `${j.error.code}: ${j.error.message}` : (j.message ?? '')}</span>,
  },
  { key: 'created', header: 'Created', align: 'right', render: (j) => <span className="text-xs text-fg-subtle">{formatRelative(j.created_at)}</span> },
];

export function RecentJobsPanel() {
  const ready = useBackendStatus().state === 'ready';
  const jobs = useBackendApi(() => endpoints.listJobs({ limit: 10 }), []);
  return (
    <Panel
      title="Recent jobs"
      flush
      actions={
        <Button size="icon" variant="ghost" aria-label="Refresh jobs" onClick={jobs.refetch} disabled={!ready}>
          <RefreshCw size={14} aria-hidden="true" />
        </Button>
      }
    >
      <QueryView
        state={jobs}
        resource="jobs"
        compact
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState compact icon={ListTodo} title="No jobs have run yet" description="Background work (imports, analyses, diagnostics) appears here." />}
      >
        {(list) => <Table caption="Recent jobs" columns={COLUMNS} rows={list} rowKey={(j) => j.id} />}
      </QueryView>
    </Panel>
  );
}
