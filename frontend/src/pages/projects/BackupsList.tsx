import { Archive, ArchiveRestore, HardDriveDownload } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { BackupInfo, ErrorBody, Project } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, ErrorState, Table, type Column } from '@/components/ui';
import { formatBytes, formatDateTime } from '@/lib/format';

const BASE_COLUMNS: ReadonlyArray<Column<BackupInfo>> = [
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

type ApiError = ErrorBody & { status: number };

/**
 * Backups of one project (with "Create backup"), or of every project when `projectId` is omitted, which also
 * lists backups of deleted projects. Restoring never overwrites: it creates a project (a copy when the
 * original still exists, the original id when it was deleted).
 */
export function BackupsList({ projectId, onCreated, onRestored }: {
  projectId?: string;
  onCreated?: () => void;
  onRestored?: (project: Project) => void;
}) {
  const ready = useBackendStatus().state === 'ready';
  const [refresh, setRefresh] = useState(0);
  const [creating, setCreating] = useState(false);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [error, setError] = useState<{ title: string; err: ApiError } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const backups = useBackendApi(
    () => (projectId ? endpoints.listBackups(projectId) : endpoints.listAllBackups()),
    [projectId, refresh],
  );

  const create = async () => {
    if (!projectId) return;
    setCreating(true);
    setError(null);
    const r = await endpoints.createBackup(projectId);
    setCreating(false);
    if (r.ok) {
      setNotice(`Backup created: ${r.data.backup_id}`);
      setRefresh((n) => n + 1);
      onCreated?.();
    } else {
      setError({ title: 'Backup failed', err: { ...r.error, status: r.status } });
    }
  };

  const restore = async (b: BackupInfo) => {
    setRestoring(b.backup_id);
    setError(null);
    setNotice(null);
    const r = await endpoints.restoreBackup(b.backup_id);
    setRestoring(null);
    if (r.ok) {
      setNotice(`Restored as project "${r.data.name}" (${r.data.id}).`);
      onRestored?.(r.data);
    } else {
      setError({ title: 'Restore failed', err: { ...r.error, status: r.status } });
    }
  };

  const columns: ReadonlyArray<Column<BackupInfo>> = [
    ...(projectId ? [] : [{ key: 'project', header: 'Project', render: (b: BackupInfo) => <span className="font-mono text-xs">{b.project_id}</span> }]),
    ...BASE_COLUMNS,
    {
      key: 'restore',
      header: '',
      render: (b) => (
        <Button size="sm" variant="ghost" icon={<ArchiveRestore size={12} aria-hidden="true" />} disabled={!ready || restoring !== null}
          loading={restoring === b.backup_id} onClick={() => void restore(b)} aria-label={`Restore ${b.backup_id}`}>
          Restore
        </Button>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-fg-muted">
          A backup is a zip archive of the whole project folder, verified by SHA-256. Restoring creates a project and never
          overwrites one: a copy when the original exists, the original project when it was deleted.
        </p>
        {projectId && (
          <Button size="sm" variant="secondary" icon={<HardDriveDownload size={14} aria-hidden="true" />} loading={creating} disabled={!ready} onClick={() => void create()}>
            Create backup
          </Button>
        )}
      </div>
      {notice && <p role="status" className="text-xs text-success">{notice}</p>}
      {error && <ErrorState compact title={error.title} code={error.err.code} message={error.err.message} status={error.err.status} />}
      <QueryView
        state={backups}
        resource="backups"
        compact
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState compact icon={Archive} title="No backups yet" />}
      >
        {(list) => (
          <Table
            caption={projectId ? 'Project backups' : 'All backups'}
            columns={columns}
            rows={[...list].sort((a, b) => b.created_at.localeCompare(a.created_at))}
            rowKey={(b) => b.backup_id}
          />
        )}
      </QueryView>
    </div>
  );
}
