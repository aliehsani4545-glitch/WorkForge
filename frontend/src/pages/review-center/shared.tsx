/**
 * Small shared pieces of the Review Center. Every reviewer-provided string is
 * rendered as a React text node (never as HTML, never as a link).
 */
import { useState } from 'react';

import { saveExport } from '@/api/bridge';
import type { ErrorBody, VerificationStatus } from '@/api/types';
import { Badge, Button, ErrorState, ProgressBar, cn } from '@/components/ui';
import { isKeyedJobActive, type KeyedJobState } from '@/hooks/useKeyedJobs';

import { STATUS_LABELS, STATUS_TONES, prettyJson } from './reviewModel';

export function StatusBadge({ status }: { status: VerificationStatus }) {
  return (
    <Badge tone={STATUS_TONES[status]} dot>
      {STATUS_LABELS[status]}
    </Badge>
  );
}

/** Untrusted text in a monospace block. Plain text only. */
export function TextBlock({ text, label, className, testId }: { text: string; label?: string; className?: string; testId?: string }) {
  return (
    <figure className="flex min-w-0 flex-col gap-1">
      {label && <figcaption className="text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">{label}</figcaption>}
      <pre
        data-testid={testId}
        className={cn('max-h-80 overflow-auto rounded-md border border-line bg-surface-2 p-2 font-mono text-xs break-words whitespace-pre-wrap text-fg', className)}
      >
        {text}
      </pre>
    </figure>
  );
}

export function JsonBlock({ value, label, testId }: { value: unknown; label?: string; testId?: string }) {
  return <TextBlock text={prettyJson(value)} label={label} testId={testId} />;
}

export function SectionHeading({ children }: { children: string }) {
  return <h3 className="text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">{children}</h3>;
}

export function StringList({ items, empty = 'None' }: { items: readonly string[]; empty?: string }) {
  if (items.length === 0) return <p className="text-xs text-fg-subtle">{empty}</p>;
  return (
    <ul className="list-disc space-y-0.5 pl-5 text-[13px] text-fg">
      {items.map((t, i) => (
        <li key={i} className="break-words">
          {t}
        </li>
      ))}
    </ul>
  );
}

/** "Save to disk..." for a stored export: native Save dialog in main; bytes and path never reach the renderer. */
export function SaveExportButton({ projectId, exportId, label = 'Save to disk…', size = 'sm' }: { projectId: string; exportId: string; label?: string; size?: 'sm' | 'md' }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    setSaved(null);
    const r = await saveExport(projectId, exportId);
    setBusy(false);
    if (!r.ok) setError({ ...r.error, status: r.status });
    else if (r.data.saved) setSaved(r.data.file_name ?? 'file');
  };
  return (
    <div className="flex flex-col items-start gap-1">
      <Button size={size} variant="secondary" onClick={() => void save()} loading={busy} aria-label={`${label} ${exportId}`}>
        {label}
      </Button>
      {saved && <span className="text-[11px] text-success">Saved as {saved}</span>}
      {error && <ErrorState compact title="Could not save the file" code={error.code} message={error.message} status={error.status} />}
    </div>
  );
}

export type ApiError = ErrorBody & { status: number };

/** Progress, status message and cancel for a running keyed job; errors / cancellation once it has stopped. */
export function JobProgress({ label, state, onCancel, testId }: { label: string; state: KeyedJobState | undefined; onCancel: () => void; testId: string }) {
  if (!state) return null;
  const job = state.job;
  if (isKeyedJobActive(state)) {
    return (
      <div className="flex w-full max-w-md flex-col gap-1" data-testid={testId}>
        <ProgressBar value={job?.progress ?? null} label={label} />
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[11px] text-fg-muted">
            {state.starting ? 'Starting…' : (job?.message ?? (job?.status === 'queued' ? 'Queued' : 'Running…'))}
            {job?.progress !== null && job?.progress !== undefined && ` · ${Math.round(job.progress * 100)}%`}
          </span>
          <Button size="sm" variant="ghost" onClick={onCancel} loading={state.cancelling} disabled={!job || job.cancel_requested}>
            {job?.cancel_requested ? 'Cancelling…' : 'Cancel'}
          </Button>
        </div>
      </div>
    );
  }
  if (state.error) return <ErrorState compact title={state.error.title} code={state.error.code} message={state.error.message} status={state.error.status} />;
  if (job?.status === 'cancelled') return <p className="text-xs text-warning">{label}: cancelled.</p>;
  return null;
}
