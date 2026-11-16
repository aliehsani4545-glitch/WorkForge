import { Play, RotateCw, Square } from 'lucide-react';
import type { ReactNode } from 'react';

import type { ProjectFile } from '@/api/types';
import { Button, ErrorState, ProgressBar, Table, type Column } from '@/components/ui';
import { isKeyedJobActive, type KeyedJobState } from '@/hooks/useKeyedJobs';
import { formatBytes } from '@/lib/format';

import { analyzeDisabledReason, isAnalyzable } from './xrayModel';

export interface WorkbookFileListProps {
  files: readonly ProjectFile[];
  selectedId: string | null;
  onSelect: (file: ProjectFile) => void;
  jobState: (fileId: string) => KeyedJobState | undefined;
  /** Files known to have an X-Ray result (from a loaded record or a finished job). */
  analyzed: ReadonlySet<string>;
  onAnalyze: (file: ProjectFile) => void;
  onCancel: (file: ProjectFile) => void;
  disabled?: boolean;
}

function RowControls({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-col items-end gap-1" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      {children}
    </div>
  );
}

export function AnalyzeProgress({ name, state, onCancel, testId }: { name: string; state: KeyedJobState; onCancel: () => void; testId: string }) {
  const job = state.job;
  return (
    <div className="flex w-56 flex-col gap-1" data-testid={testId}>
      <ProgressBar value={job?.progress ?? null} label={`Analysing ${name}`} />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] text-fg-muted">
          {state.starting ? 'Starting…' : (job?.message ?? (job?.status === 'queued' ? 'Queued' : 'Analysing…'))}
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

export function WorkbookFileList({ files, selectedId, onSelect, jobState, analyzed, onAnalyze, onCancel, disabled }: WorkbookFileListProps) {
  const columns: ReadonlyArray<Column<ProjectFile>> = [
    {
      key: 'name',
      header: 'Name',
      render: (f) => {
        const s = jobState(f.id);
        const reason = analyzeDisabledReason(f);
        return (
          <div className="min-w-0">
            <span className={reason ? 'block truncate text-fg-subtle' : 'block truncate font-medium text-fg'} title={f.name}>
              {f.name}
            </span>
            {reason && <span className="block text-[11px] text-fg-subtle">{reason}</span>}
            {s?.error && !isKeyedJobActive(s) && (
              <div className="mt-1">
                <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />
              </div>
            )}
            {s?.job?.status === 'cancelled' && !s.error && <span className="text-[11px] text-warning">Analysis cancelled</span>}
          </div>
        );
      },
    },
    { key: 'ext', header: 'Type', render: (f) => <span className="font-mono text-xs uppercase">{f.extension.replace(/^\./, '')}</span> },
    { key: 'size', header: 'Size', align: 'right', render: (f) => <span className="font-mono text-xs whitespace-nowrap">{formatBytes(f.size_bytes)}</span> },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (f) => {
        const reason = analyzeDisabledReason(f);
        if (reason) return <span className="text-[11px] text-fg-subtle">Not analysable</span>;
        const s = jobState(f.id);
        const label = analyzed.has(f.id) ? 'Re-analyze' : 'Analyze';
        return (
          <RowControls>
            {isKeyedJobActive(s) ? (
              <AnalyzeProgress name={f.name} state={s!} onCancel={() => onCancel(f)} testId={`xray-progress-${f.id}`} />
            ) : (
              <Button
                size="sm"
                variant="secondary"
                icon={label === 'Analyze' ? <Play size={12} aria-hidden="true" /> : <RotateCw size={12} aria-hidden="true" />}
                onClick={() => onAnalyze(f)}
                disabled={disabled}
                aria-label={`${label} ${f.name}`}
              >
                {label}
              </Button>
            )}
          </RowControls>
        );
      },
    },
  ];

  return (
    <Table
      caption="Project files for X-Ray"
      columns={columns}
      rows={files}
      rowKey={(f) => f.id}
      onRowClick={(f) => {
        if (isAnalyzable(f)) onSelect(f);
      }}
      selectedKey={selectedId}
    />
  );
}
