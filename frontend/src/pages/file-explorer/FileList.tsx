import { Play, RotateCw, Square, Unlink } from 'lucide-react';
import type { ReactNode } from 'react';

import type { ProjectFile } from '@/api/types';
import { Badge, Button, ErrorState, ProgressBar, Table, type Column } from '@/components/ui';
import { formatBytes, formatDateTime } from '@/lib/format';

import { fileStatusTone, inspectActionLabel } from './inspectionModel';
import { isJobActive, type FileJobState } from './useInspectJobs';

export interface FileListProps {
  files: readonly ProjectFile[];
  selectedId: string | null;
  onSelect: (file: ProjectFile) => void;
  jobState: (fileId: string) => FileJobState | undefined;
  onInspect: (file: ProjectFile) => void;
  onCancel: (file: ProjectFile) => void;
  onDetach: (file: ProjectFile) => void;
  disabled?: boolean;
}

/** Stops row selection (click and Enter/Space) from firing for controls inside the row. */
function RowControls({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-col items-end gap-1" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      {children}
    </div>
  );
}

function JobProgress({ file, state, onCancel }: { file: ProjectFile; state: FileJobState; onCancel: () => void }) {
  const job = state.job;
  return (
    <div className="flex w-56 flex-col gap-1" data-testid={`job-progress-${file.id}`}>
      <ProgressBar value={job?.progress ?? null} label={`Inspecting ${file.name}`} />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] text-fg-muted">
          {state.starting ? 'Starting…' : (job?.message ?? (job?.status === 'queued' ? 'Queued' : 'Inspecting…'))}
          {job?.progress !== null && job?.progress !== undefined && ` · ${Math.round(job.progress * 100)}%`}
        </span>
        <Button
          size="sm"
          variant="ghost"
          icon={<Square size={11} aria-hidden="true" />}
          onClick={onCancel}
          loading={state.cancelling}
          disabled={!job || job.cancel_requested}
        >
          {job?.cancel_requested ? 'Cancelling…' : 'Cancel'}
        </Button>
      </div>
    </div>
  );
}

export function FileList({ files, selectedId, onSelect, jobState, onInspect, onCancel, onDetach, disabled }: FileListProps) {
  const columns: ReadonlyArray<Column<ProjectFile>> = [
    {
      key: 'name',
      header: 'Name',
      render: (f) => {
        const s = jobState(f.id);
        return (
          <div className="min-w-0">
            <span className="block truncate font-medium text-fg" title={f.name}>
              {f.name}
            </span>
            {s?.error && !isJobActive(s) && (
              <div className="mt-1">
                <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />
              </div>
            )}
            {s?.job?.status === 'cancelled' && !s.error && <span className="text-[11px] text-warning">Inspection cancelled</span>}
          </div>
        );
      },
    },
    { key: 'ext', header: 'Type', render: (f) => <span className="font-mono text-xs uppercase">{f.extension.replace(/^\./, '')}</span> },
    { key: 'size', header: 'Size', align: 'right', render: (f) => <span className="font-mono text-xs whitespace-nowrap">{formatBytes(f.size_bytes)}</span> },
    {
      key: 'status',
      header: 'Status',
      render: (f) => (
        <Badge tone={fileStatusTone(f.status)} dot>
          {f.status}
        </Badge>
      ),
    },
    {
      key: 'inspected',
      header: 'Last inspected',
      render: (f) => <span className="text-xs whitespace-nowrap text-fg-muted">{formatDateTime(f.last_inspected_at)}</span>,
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (f) => {
        const s = jobState(f.id);
        const label = inspectActionLabel(f);
        return (
          <RowControls>
            {isJobActive(s) ? (
              <JobProgress file={f} state={s!} onCancel={() => onCancel(f)} />
            ) : (
              <div className="flex items-center gap-1">
                <Button
                  size="sm"
                  variant="secondary"
                  icon={label === 'Inspect' ? <Play size={12} aria-hidden="true" /> : <RotateCw size={12} aria-hidden="true" />}
                  onClick={() => onInspect(f)}
                  disabled={disabled}
                  aria-label={`${label} ${f.name}`}
                >
                  {label}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Unlink size={12} aria-hidden="true" />}
                  onClick={() => onDetach(f)}
                  disabled={disabled}
                  aria-label={`Detach ${f.name}`}
                >
                  Detach
                </Button>
              </div>
            )}
          </RowControls>
        );
      },
    },
  ];

  return <Table caption="Project files" columns={columns} rows={files} rowKey={(f) => f.id} onRowClick={onSelect} selectedKey={selectedId} />;
}
