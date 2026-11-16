/** Engine registry from GET /engines, fetched once per backend start and shared. */
import { createContext, useContext, type ReactNode } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { EngineInfo } from '@/api/types';
import type { ApiState } from '@/api/useApi';

const EnginesContext = createContext<ApiState<EngineInfo[]> | null>(null);

export function EnginesProvider({ children }: { children: ReactNode }) {
  const state = useBackendApi(() => endpoints.engines(), []);
  return <EnginesContext.Provider value={state}>{children}</EnginesContext.Provider>;
}

export function useEngines(): ApiState<EngineInfo[]> {
  const ctx = useContext(EnginesContext);
  if (!ctx) throw new Error('useEngines must be used inside EnginesProvider');
  return ctx;
}
