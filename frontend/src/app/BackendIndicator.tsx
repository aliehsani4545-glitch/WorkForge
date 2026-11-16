import type { BackendState } from '@shared/contracts/bridge';

import { useBackendStatus } from '@/api/backendStatus';
import { Badge, type BadgeTone } from '@/components/ui';

export const BACKEND_TONE: Record<BackendState, BadgeTone> = {
  starting: 'warning',
  ready: 'success',
  error: 'danger',
  stopping: 'warning',
  stopped: 'neutral',
};

/** Toolbar indicator. Deliberately has no data-testid: the e2e ids live once, in the status bar. */
export function BackendIndicator() {
  const status = useBackendStatus();
  return (
    <span title={status.message ?? `Backend ${status.state}`}>
      <Badge tone={BACKEND_TONE[status.state]} dot>
        Backend {status.state}
      </Badge>
    </span>
  );
}
