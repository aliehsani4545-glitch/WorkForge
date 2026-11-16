/**
 * Minimal query hook: loading / error / data / refetch, with stale-response
 * protection and unmount safety. No external state library.
 */
import { useCallback, useEffect, useRef, useState, type DependencyList } from 'react';

import type { ApiResult } from '@shared/contracts/bridge';

import type { ErrorBody } from './types';

export interface ApiState<T> {
  data: T | undefined;
  error: ErrorBody | undefined;
  /** HTTP status of the last failed call (0 = transport failure). */
  errorStatus: number | undefined;
  loading: boolean;
  refetch: () => void;
}

export interface UseApiOptions {
  /** When false the request is not issued (state stays idle/previous). Default true. */
  enabled?: boolean;
}

export function useApi<T>(fetcher: () => Promise<ApiResult<T>>, deps: DependencyList, options: UseApiOptions = {}): ApiState<T> {
  const enabled = options.enabled ?? true;
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<ErrorBody | undefined>(undefined);
  const [errorStatus, setErrorStatus] = useState<number | undefined>(undefined);
  const [loading, setLoading] = useState<boolean>(enabled);
  const [nonce, setNonce] = useState(0);

  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const requestId = useRef(0);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    const id = ++requestId.current;
    let active = true;
    setLoading(true);
    const run = async () => {
      let result: ApiResult<T>;
      try {
        result = await fetcherRef.current();
      } catch (err) {
        result = {
          ok: false,
          status: 0,
          error: { code: 'bridge_error', message: err instanceof Error ? err.message : String(err) },
        };
      }
      if (!active || id !== requestId.current) return;
      if (result.ok) {
        setData(result.data);
        setError(undefined);
        setErrorStatus(undefined);
      } else {
        setError(result.error);
        setErrorStatus(result.status);
      }
      setLoading(false);
    };
    void run();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, nonce, ...deps]);

  const refetch = useCallback(() => setNonce((n) => n + 1), []);

  return { data, error, errorStatus, loading, refetch };
}

/**
 * Calls `tick` repeatedly with a chained setTimeout while `active` is true.
 * `tick` returns false to stop polling. Safe under StrictMode double effects.
 */
export function usePolling(tick: () => Promise<boolean>, intervalMs: number, active: boolean): void {
  const tickRef = useRef(tick);
  tickRef.current = tick;

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const loop = async () => {
      let keepGoing = false;
      try {
        keepGoing = await tickRef.current();
      } catch {
        keepGoing = false;
      }
      if (!cancelled && keepGoing) timer = setTimeout(() => void loop(), intervalMs);
    };
    timer = setTimeout(() => void loop(), 0);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [active, intervalMs]);
}
