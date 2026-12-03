import { RefreshCw } from 'lucide-react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { BACKEND_TONE } from '@/app/BackendIndicator';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, KeyValueList, Panel } from '@/components/ui';
import { formatDateTime, formatDuration } from '@/lib/format';

export function SystemPanel() {
  const status = useBackendStatus();
  const health = useBackendApi(() => endpoints.health(), []);
  const info = useBackendApi(() => endpoints.systemInfo(), []);

  return (
    <Panel
      title="Backend"
      data-testid="dashboard-backend"
      actions={
        <>
          <Badge tone={BACKEND_TONE[status.state]} dot>
            {status.state}
          </Badge>
          <Button
            size="icon"
            variant="ghost"
            aria-label="Refresh backend information"
            onClick={() => {
              health.refetch();
              info.refetch();
            }}
            disabled={status.state !== 'ready'}
          >
            <RefreshCw size={14} aria-hidden="true" />
          </Button>
        </>
      }
    >
      <QueryView state={health} resource="health" compact>
        {(h) => (
          <div className="flex flex-col gap-3">
            <KeyValueList
              items={[
                { label: 'Health', value: <Badge tone={h.status === 'ok' ? 'success' : 'danger'}>{h.status}</Badge> },
                { label: 'Version', value: h.version, mono: true },
                { label: 'PID', value: h.pid, mono: true },
                { label: 'Uptime', value: formatDuration(h.uptime_seconds), mono: true },
                ...(info.data
                  ? [
                      { label: 'Python', value: info.data.python_version, mono: true },
                      { label: 'Platform', value: info.data.platform, mono: true },
                      { label: 'Started', value: formatDateTime(info.data.started_at), mono: true },
                      ...(info.data.solvers ?? []).map((sv) => ({
                        label: sv.name,
                        value: sv.available
                          ? `${sv.version ?? ''} (${sv.backends.join(', ')})`
                          : `unavailable: ${sv.reason ?? 'unknown reason'}`,
                        mono: true,
                      })),
                    ]
                  : []),
              ]}
            />
            {info.error && (
              <p className="text-xs text-danger">
                System info unavailable: <span className="font-mono">{info.error.code}</span> {info.error.message}
              </p>
            )}
          </div>
        )}
      </QueryView>
    </Panel>
  );
}
