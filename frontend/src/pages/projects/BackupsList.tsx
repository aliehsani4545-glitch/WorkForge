import { Archive, HardDriveDownload } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { BackupInfo, ErrorBody } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, ErrorState, Table, type Column } from '@/components/ui';
import { formatBytes, formatDateTime } from '@/lib/format';

const COLUMNS: ReadonlyArray<Column<BackupInfo>> = [
  { key: 'created', header: 'Created', render: (b) => <span className="font-mono text-xs whitespace-nowrap">{formatDateTime(b.created_at)}</span> },
  { key: 'id', header: 'Backup', render: (b) => <span className="font-mono text-xs break-all">{b.backup_id}</span> },
  { key: 'size', header: 'Size', align: 'right', render: (b) => <span className="font-mono text-xs">{formatBytes(b.size_bytes)}</span> },
  {
    key: 'sha',
    header: 'SHA-256',
    render: (b) => (
      <span className="font-mono text-[11px] text-fg-subtle" title={b.sha256}>
        {b.sha256.slice(0, 12)}…
      </span>
    ),
  },
];

export function BackupsList({ projectId, onCreated }: { projectId: string; onCreated: () => void }) {
  const [refresh, setRefresh] = useState(0);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [lastCreated, setLastCreated] = useState<string | null>(null);
  const backups = useBackendApi(() => endpoints.listBackups(projectId), [projectId, refresh]);

  const create = async () => {
    setCreating(true);
    setCreateError(null);
    const r = await endpoints.createBackup(projectId);
    setCreating(false);
    if (r.ok) {
      setLastCreated(r.data.backup_id);
      setRefresh((n) => n + 1);
      onCreated();
    } else {
      setCreateError({ ...r.error, status: r.status });
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-fg-muted">A backup is a zip archive of the whole project folder, verified by SHA-256.</p>
        <Button size="sm" variant="secondary" icon={<HardDriveDownload size={14} aria-hidden="true" />} loading={creating} onClick={() => void create()}>
          Create backup
        </Button>
      </div>
      {lastCreated && (
        <p role="status" className="text-xs text-success">
          Backup created: <span className="font-mono">{lastCreated}</span>
        </p>
      )}
      {createError && <ErrorState compact title="Backup failed" code={createError.code} message={createError.message} status={createError.status} />}
      <QueryView
        state={backups}
        resource="backups"
        compact
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState compact icon={Archive} title="No backups yet" />}
      >
        {(list) => (
          <Table
            caption="Project backups"
            columns={COLUMNS}
            rows={[...list].sort((a, b) => b.created_at.localeCompare(a.created_at))}
            rowKey={(b) => b.backup_id}
          />
        )}
      </QueryView>
    </div>
  );
}
