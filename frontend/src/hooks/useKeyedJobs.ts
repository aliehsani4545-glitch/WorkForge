/**
 * Tracks backend jobs per key (e.g. a file id) at page level, so progress
 * survives selection changes and list refetches. Polls GET /jobs/{id}.
 * Shared by File Explorer (inspection) and Workbook X-Ray (analysis, diff).
 */
import { useCallback, useRef, useState } from 'react';

import type { ApiResult } from '@shared/contracts/bridge';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { TERMINAL_JOB_STATUSES, type ErrorBody, type Job } from '@/api/types';
import { usePolling } from '@/api/useApi';

export const JOB_POLL_MS = 500;

export interface KeyedJobError extends ErrorBody {
  status: number;
  title: string;
}

export interface KeyedJobState {
  job: Job | null;
  error: KeyedJobError | null;
  starting: boolean;
  cancelling: boolean;
}

export interface KeyedJobs {
  get: (key: string) => KeyedJobState | undefined;
  isActive: (key: string) => boolean;
  start: (key: string) => Promise<void>;
  cancel: (key: string) => Promise<void>;
  clear: (key: string) => void;
}

/** Error titles shown for each failure point of the job lifecycle. */
export interface JobTitles {
  lost: string;
  failed: string;
  startFailed: string;
  cancelFailed: string;
}

const EMPTY_JOB_STATE: KeyedJobState = { job: null, error: null, starting: false, cancelling: false };

export function isKeyedJobActive(s: KeyedJobState | undefined): boolean {
  if (!s) return false;
  return s.starting || (s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));
}

/**
 * `startJob` issues the POST that creates the job for a key.
 * `onFinished` runs once per job when it reaches a terminal status.
 */
export function useKeyedJobs(
  startJob: (key: string) => Promise<ApiResult<Job>>,
  onFinished: (key: string, job: Job) => void,
  titles: JobTitles,
): KeyedJobs {
  const ready = useBackendStatus().state === 'ready';
  const [states, setStates] = useState<Record<string, KeyedJobState>>({});
  const statesRef = useRef(states);
  statesRef.current = states;
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;
  const startJobRef = useRef(startJob);
  startJobRef.current = startJob;
  const titlesRef = useRef(titles);
  titlesRef.current = titles;

  // The ref is updated synchronously so in-flight polls see cancels/restarts immediately.
  const patch = useCallback((key: string, p: Partial<KeyedJobState>) => {
    const prev = statesRef.current;
    const next = { ...prev, [key]: { ...(prev[key] ?? EMPTY_JOB_STATE), ...p } };
    statesRef.current = next;
    setStates(next);
  }, []);

  const polling = Object.values(states).some((s) => s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));

  usePolling(
    async () => {
      const entries = Object.entries(statesRef.current).filter(([, s]) => s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));
      for (const [key, s] of entries) {
        const polledId = s.job!.id;
        const r = await endpoints.getJob(polledId);
        // A cancel/restart may have settled this key while the request was in flight;
        // never overwrite a newer terminal state or a different job with a stale poll.
        const now = statesRef.current[key]?.job;
        if (!now || now.id !== polledId || TERMINAL_JOB_STATUSES.has(now.status)) continue;
        if (!r.ok) {
          patch(key, { error: { ...r.error, status: r.status, title: titlesRef.current.lost }, job: null });
          continue;
        }
        const job = r.data;
        const terminal = TERMINAL_JOB_STATUSES.has(job.status);
        patch(key, {
          job,
          error: job.status === 'failed' && job.error ? { ...job.error, status: 0, title: titlesRef.current.failed } : null,
        });
        if (terminal) onFinishedRef.current(key, job);
      }
      // Stop only after a tick that found nothing to poll, so a job started while a
      // tick was in flight is picked up by the next tick.
      return entries.length > 0;
    },
    JOB_POLL_MS,
    polling && ready,
  );

  const start = useCallback(
    async (key: string) => {
      if (isKeyedJobActive(statesRef.current[key])) return;
      patch(key, { starting: true, error: null, job: null });
      const r = await startJobRef.current(key);
      if (r.ok) {
        patch(key, { starting: false, job: r.data });
        if (TERMINAL_JOB_STATUSES.has(r.data.status)) onFinishedRef.current(key, r.data);
      } else {
        patch(key, { starting: false, error: { ...r.error, status: r.status, title: titlesRef.current.startFailed } });
      }
    },
    [patch],
  );

  const cancel = useCallback(
    async (key: string) => {
      const s = statesRef.current[key];
      if (!s?.job) return;
      patch(key, { cancelling: true });
      const r = await endpoints.cancelJob(s.job.id);
      if (r.ok) {
        patch(key, { cancelling: false, job: r.data });
        if (TERMINAL_JOB_STATUSES.has(r.data.status)) onFinishedRef.current(key, r.data);
      } else patch(key, { cancelling: false, error: { ...r.error, status: r.status, title: titlesRef.current.cancelFailed } });
    },
    [patch],
  );

  const clear = useCallback((key: string) => {
    const next = { ...statesRef.current };
    delete next[key];
    statesRef.current = next;
    setStates(next);
  }, []);

  const get = useCallback((key: string) => states[key], [states]);
  const isActive = useCallback((key: string) => isKeyedJobActive(states[key]), [states]);

  return { get, isActive, start, cancel, clear };
}
