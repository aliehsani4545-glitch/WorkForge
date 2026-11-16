import { Play, Square } from 'lucide-react';
import { useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { TERMINAL_JOB_STATUSES, type ErrorBody, type Job } from '@/api/types';
import { usePolling } from '@/api/useApi';
import { JobStatusBadge } from '@/components/JobStatusBadge';
import { Button, ErrorState, ProgressBar } from '@/components/ui';

export const SELFTEST = { steps: 20, step_seconds: 0.25 } as const;
export const POLL_MS = 500;

/** Runs the diagnostic `system.selftest` job and tracks it live via GET /jobs/{id}. */
export function SelftestRunner() {
  const ready = useBackendStatus().state === 'ready';
  const [job, setJob] = useState<Job | null>(null);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<(ErrorBody & { status: number; title: string }) | null>(null);

  const active = job !== null && !TERMINAL_JOB_STATUSES.has(job.status);

  usePolling(
    async () => {
      if (!job) return false;
      const r = await endpoints.getJob(job.id);
      if (!r.ok) {
        setError({ ...r.error, status: r.status, title: 'Lost track of the job' });
        return false;
      }
      setJob(r.data);
      return !TERMINAL_JOB_STATUSES.has(r.data.status);
    },
    POLL_MS,
    active && ready && job !== null,
  );

  const start = async () => {
    setStarting(true);
    setError(null);
    setJob(null);
    const r = await endpoints.startSelftest({ ...SELFTEST });
    setStarting(false);
    if (r.ok) setJob(r.data);
    else setError({ ...r.error, status: r.status, title: 'Could not start the self-test' });
  };

  const cancel = async () => {
    if (!job) return;
    setCancelling(true);
    const r = await endpoints.cancelJob(job.id);
    setCancelling(false);
    if (r.ok) setJob(r.data);
    else setError({ ...r.error, status: r.status, title: 'Cancel request failed' });
  };

  const tone = job?.status === 'failed' ? 'danger' : job?.status === 'cancelled' ? 'warning' : job?.status === 'succeeded' ? 'success' : 'accent';

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">
        Runs the backend <span className="font-mono">system.selftest</span> job ({SELFTEST.steps} steps × {SELFTEST.step_seconds}s) to verify job
        scheduling, progress reporting and cooperative cancellation end to end.
      </p>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          variant="primary"
          icon={<Play size={14} aria-hidden="true" />}
          loading={starting}
          disabled={!ready || active}
          onClick={() => void start()}
        >
          Run self-test
        </Button>
        {active && (
          <Button
            size="sm"
            variant="secondary"
            icon={<Square size={12} aria-hidden="true" />}
            loading={cancelling}
            disabled={job.cancel_requested}
            onClick={() => void cancel()}
          >
            {job.cancel_requested ? 'Cancelling…' : 'Cancel'}
          </Button>
        )}
      </div>
      {job && (
        <div className="flex flex-col gap-2 rounded-md border border-line bg-surface-2 p-3" data-testid="selftest-job">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-xs text-fg-muted">{job.id}</span>
            <JobStatusBadge status={job.status} />
          </div>
          <ProgressBar value={job.progress} label="Self-test progress" tone={tone} />
          <div className="flex items-center justify-between gap-2 text-xs text-fg-muted">
            <span>{job.message ?? (job.progress === null ? 'Progress indeterminate' : '')}</span>
            <span className="font-mono">{job.progress === null ? '—' : `${Math.round(job.progress * 100)}%`}</span>
          </div>
          {job.error && <ErrorState compact title="Job failed" code={job.error.code} message={job.error.message} />}
          {job.status === 'succeeded' && job.result !== null && job.result !== undefined && (
            <pre className="max-h-32 overflow-auto rounded bg-surface p-2 font-mono text-[11px] text-fg-muted">{JSON.stringify(job.result, null, 2)}</pre>
          )}
        </div>
      )}
      {error && <ErrorState compact title={error.title} code={error.code} message={error.message} status={error.status} />}
    </div>
  );
}
