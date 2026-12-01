/** Runs one backend job at a time: POST, then poll GET /jobs/{id} until it reaches a terminal status. */
import { useCallback, useEffect, useRef, useState } from 'react';

import type { ApiResult } from '@shared/contracts/bridge';

import { endpoints } from '@/api/endpoints';
import { TERMINAL_JOB_STATUSES, type Job } from '@/api/types';

export const JOB_POLL_MS = 300;

export interface JobRunError {
  code: string;
  message: string;
  status: number;
}

export interface JobRun {
  running: boolean;
  job: Job | null;
  error: JobRunError | null;
  /** Resolves with the finished job when it succeeded, otherwise null (the error is in `error`). */
  run: (start: () => Promise<ApiResult<Job>>) => Promise<Job | null>;
  cancel: () => Promise<void>;
  reset: () => void;
}

export function useJobRun(): JobRun {
  const [running, setRunning] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<JobRunError | null>(null);
  const alive = useRef(true);
  const current = useRef<string | null>(null);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const run = useCallback(async (start: () => Promise<ApiResult<Job>>) => {
    setRunning(true);
    setError(null);
    setJob(null);
    const r = await start();
    if (!r.ok) {
      if (alive.current) {
        setError({ code: r.error.code, message: r.error.message, status: r.status });
        setRunning(false);
      }
      return null;
    }
    let j = r.data;
    current.current = j.id;
    if (alive.current) setJob(j);
    while (!TERMINAL_JOB_STATUSES.has(j.status)) {
      await new Promise((res) => setTimeout(res, JOB_POLL_MS));
      if (!alive.current || current.current !== j.id) return null;
      const p = await endpoints.getJob(j.id);
      if (!p.ok) {
        if (alive.current) {
          setError({ code: p.error.code, message: p.error.message, status: p.status });
          setRunning(false);
        }
        return null;
      }
      j = p.data;
      if (alive.current) setJob(j);
    }
    if (!alive.current) return null;
    setRunning(false);
    if (j.status === 'failed') {
      setError({ code: j.error?.code ?? 'job_failed', message: j.error?.message ?? 'The job failed.', status: 0 });
      return null;
    }
    if (j.status === 'cancelled') return null;
    return j;
  }, []);

  const cancel = useCallback(async () => {
    if (current.current) await endpoints.cancelJob(current.current);
  }, []);

  const reset = useCallback(() => {
    current.current = null;
    setRunning(false);
    setJob(null);
    setError(null);
  }, []);

  return { running, job, error, run, cancel, reset };
}
