/**
 * Tracks file-inspection jobs per file id at page level, so progress survives
 * file selection changes and list refetches. Polls GET /jobs/{id}.
 */
import { useCallback, useRef, useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { TERMINAL_JOB_STATUSES, type ErrorBody, type Job } from '@/api/types';
import { usePolling } from '@/api/useApi';

export const INSPECT_POLL_MS = 500;

export interface InspectJobError extends ErrorBody {
  status: number;
  title: string;
}

export interface FileJobState {
  job: Job | null;
  error: InspectJobError | null;
  starting: boolean;
  cancelling: boolean;
}

export interface InspectJobs {
  get: (fileId: string) => FileJobState | undefined;
  isActive: (fileId: string) => boolean;
  start: (fileId: string) => Promise<void>;
  cancel: (fileId: string) => Promise<void>;
  clear: (fileId: string) => void;
}

const EMPTY_JOB_STATE: FileJobState = { job: null, error: null, starting: false, cancelling: false };

export function isJobActive(s: FileJobState | undefined): boolean {
  if (!s) return false;
  return s.starting || (s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));
}

/** `onFinished` runs once per job when it reaches a terminal status. */
export function useInspectJobs(projectId: string, onFinished: (fileId: string, job: Job) => void): InspectJobs {
  const ready = useBackendStatus().state === 'ready';
  const [states, setStates] = useState<Record<string, FileJobState>>({});
  const statesRef = useRef(states);
  statesRef.current = states;
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  const patch = useCallback((fileId: string, p: Partial<FileJobState>) => {
    setStates((prev) => ({
      ...prev,
      [fileId]: { ...(prev[fileId] ?? EMPTY_JOB_STATE), ...p },
    }));
  }, []);

  const polling = Object.values(states).some((s) => s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));

  usePolling(
    async () => {
      const entries = Object.entries(statesRef.current).filter(([, s]) => s.job !== null && !TERMINAL_JOB_STATUSES.has(s.job.status));
      for (const [fileId, s] of entries) {
        const r = await endpoints.getJob(s.job!.id);
        if (!r.ok) {
          patch(fileId, { error: { ...r.error, status: r.status, title: 'Lost track of the inspection job' }, job: null });
          continue;
        }
        const job = r.data;
        const terminal = TERMINAL_JOB_STATUSES.has(job.status);
        patch(fileId, {
          job,
          error: job.status === 'failed' && job.error ? { ...job.error, status: 0, title: 'Inspection failed' } : null,
        });
        if (terminal) onFinishedRef.current(fileId, job);
      }
      // Stop only after a tick that found nothing to poll, so a job started while a
      // tick was in flight is picked up by the next tick.
      return entries.length > 0;
    },
    INSPECT_POLL_MS,
    polling && ready,
  );

  const start = useCallback(
    async (fileId: string) => {
      if (isJobActive(statesRef.current[fileId])) return;
      patch(fileId, { starting: true, error: null, job: null });
      const r = await endpoints.inspectProjectFile(projectId, fileId);
      if (r.ok) {
        patch(fileId, { starting: false, job: r.data });
        if (TERMINAL_JOB_STATUSES.has(r.data.status)) onFinishedRef.current(fileId, r.data);
      } else {
        patch(fileId, { starting: false, error: { ...r.error, status: r.status, title: 'Could not start inspection' } });
      }
    },
    [patch, projectId],
  );

  const cancel = useCallback(
    async (fileId: string) => {
      const s = statesRef.current[fileId];
      if (!s?.job) return;
      patch(fileId, { cancelling: true });
      const r = await endpoints.cancelJob(s.job.id);
      if (r.ok) {
        patch(fileId, { cancelling: false, job: r.data });
        if (TERMINAL_JOB_STATUSES.has(r.data.status)) onFinishedRef.current(fileId, r.data);
      } else patch(fileId, { cancelling: false, error: { ...r.error, status: r.status, title: 'Cancel request failed' } });
    },
    [patch],
  );

  const clear = useCallback((fileId: string) => {
    setStates((prev) => {
      const next = { ...prev };
      delete next[fileId];
      return next;
    });
  }, []);

  const get = useCallback((fileId: string) => states[fileId], [states]);
  const isActive = useCallback((fileId: string) => isJobActive(states[fileId]), [states]);

  return { get, isActive, start, cancel, clear };
}
