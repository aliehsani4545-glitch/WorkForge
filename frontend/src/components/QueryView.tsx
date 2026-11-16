import { Unplug } from 'lucide-react';
import type { ReactNode } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import type { ApiState } from '@/api/useApi';

import { EmptyState, ErrorState, LoadingState } from './ui';

export interface QueryViewProps<T> {
  state: ApiState<T>;
  /** What is being loaded, e.g. "projects" (used in messages). */
  resource: string;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  children: (data: T) => ReactNode;
  compact?: boolean;
}

/** Renders the waiting / loading / error / empty / data states of a query consistently. */
export function QueryView<T>({ state, resource, isEmpty, empty, children, compact }: QueryViewProps<T>) {
  const backend = useBackendStatus();

  if (state.error) {
    const notAvailable = state.errorStatus === 404;
    return (
      <ErrorState
        compact={compact}
        title={notAvailable ? `Could not load ${resource}: endpoint not available in this backend build` : `Could not load ${resource}`}
        code={state.error.code}
        message={state.error.message}
        status={state.errorStatus}
        onRetry={state.refetch}
      />
    );
  }
  if (state.data === undefined) {
    if (state.loading) return <LoadingState label={`Loading ${resource}…`} />;
    if (backend.state !== 'ready') {
      return (
        <EmptyState
          compact
          icon={Unplug}
          title="Waiting for backend"
          description={`Backend is ${backend.state}. ${resource[0]?.toUpperCase()}${resource.slice(1)} load once it is ready.`}
        />
      );
    }
    return <LoadingState label={`Loading ${resource}…`} />;
  }
  if (isEmpty?.(state.data)) return <>{empty ?? <EmptyState compact title={`No ${resource}`} />}</>;
  return <>{children(state.data)}</>;
}
