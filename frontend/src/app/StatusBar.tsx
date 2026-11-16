import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Job } from '@/api/types';
import { usePolling } from '@/api/useApi';
import { cn } from '@/components/ui';

import { getBridge, hasBridge } from '@/api/bridge';

const JOBS_POLL_MS = 3000;

/** Running-jobs count; null when unknown (jobs API unavailable or failing). */
function useRunningJobs(ready: boolean): number | null {
  const [count, setCount] = useState<number | null>(null);
  usePolling(
    async () => {
      const r = await endpoints.listJobs({ limit: 50 });
      setCount(r.ok ? r.data.filter((j: Job) => j.status === 'running' || j.status === 'queued').length : null);
      return true;
    },
    JOBS_POLL_MS,
    ready,
  );
  return ready ? count : null;
}

/**
 * Always-mounted status bar. Holds the ONLY elements with data-testid
 * "backend-state" and "backend-health" (e2e contract).
 */
export function StatusBar() {
  const status = useBackendStatus();
  const ready = status.state === 'ready';
  const health = useBackendApi(() => endpoints.health(), []);
  const running = useRunningJobs(ready);
  const appVersion = hasBridge() ? getBridge().app.version : null;

  return (
    <footer className="flex h-6 shrink-0 items-center gap-4 border-t border-line bg-surface-2 px-3 font-mono text-[11px] text-fg-muted">
      <span data-testid="backend-state" className="flex items-center gap-1.5">
        <span
          aria-hidden="true"
          className={cn(
            'inline-block h-1.5 w-1.5 rounded-full',
            ready ? 'bg-success' : status.state === 'error' ? 'bg-danger' : 'bg-warning',
          )}
        />
        Backend: {status.state}
      </span>
      {ready && !health.loading && health.data && !health.error && (
        <span data-testid="backend-health">
          Health: {health.data.status} (v{health.data.version}, pid {health.data.pid})
        </span>
      )}
      {ready && !health.loading && health.error && (
        <span className="text-danger">
          Health check failed: {health.error.code}
        </span>
      )}
      {status.message && status.state !== 'ready' && (
        <span className="truncate text-danger" title={status.message}>
          {status.message}
        </span>
      )}
      <span className="ml-auto flex items-center gap-4">
        <span title="Queued or running jobs">Jobs: {running === null ? '—' : running}</span>
        {appVersion && <span>App v{appVersion}</span>}
        <span title="WorkForge never calls external AI services">Local only</span>
      </span>
    </footer>
  );
}
