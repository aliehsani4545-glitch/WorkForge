/**
 * Single subscription to the backend lifecycle (bridge.backend.onStatus),
 * shared through context. Queries gate on `ready` so startup does not render
 * spurious error states.
 */
import { createContext, useContext, useEffect, useState, type DependencyList, type ReactNode } from 'react';

import type { ApiResult, BackendStatus } from '@shared/contracts/bridge';

import { getBridge, hasBridge } from './bridge';
import { useApi, type ApiState } from './useApi';

const BackendStatusContext = createContext<BackendStatus>({ state: 'starting' });

export function BackendStatusProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<BackendStatus>(() =>
    hasBridge() ? { state: 'starting' } : { state: 'error', message: 'Not running inside the WorkForge desktop app' },
  );

  useEffect(() => {
    if (!hasBridge()) return;
    const bridge = getBridge();
    let active = true;
    bridge.backend
      .getStatus()
      .then((s) => {
        if (active) setStatus(s);
      })
      .catch((err: unknown) => {
        if (active) setStatus({ state: 'error', message: err instanceof Error ? err.message : String(err) });
      });
    const unsubscribe = bridge.backend.onStatus((s) => {
      if (active) setStatus(s);
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  return <BackendStatusContext.Provider value={status}>{children}</BackendStatusContext.Provider>;
}

export function useBackendStatus(): BackendStatus {
  return useContext(BackendStatusContext);
}

/** useApi gated on the backend being ready; refetches automatically when it becomes ready again. */
export function useBackendApi<T>(
  fetcher: () => Promise<ApiResult<T>>,
  deps: DependencyList,
  options: { enabled?: boolean } = {},
): ApiState<T> {
  const ready = useBackendStatus().state === 'ready';
  return useApi(fetcher, deps, { enabled: ready && (options.enabled ?? true) });
}
