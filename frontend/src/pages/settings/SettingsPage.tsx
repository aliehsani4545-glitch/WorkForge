import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { getBridge, hasBridge } from '@/api/bridge';
import { endpoints } from '@/api/endpoints';
import { QueryView } from '@/components/QueryView';
import { KeyValueList, Panel } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { SelftestRunner } from './SelftestRunner';
import { SettingsForm } from './SettingsForm';

function Diagnostics() {
  const status = useBackendStatus();
  const info = useBackendApi(() => endpoints.systemInfo(), []);
  const app = hasBridge() ? getBridge().app : null;

  return (
    <Panel title="Diagnostics">
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="flex flex-col gap-3">
          <h3 className="text-xs font-semibold text-fg-muted">Environment</h3>
          <KeyValueList
            items={[
              { label: 'Backend state', value: status.state, mono: true },
              ...(status.message ? [{ label: 'Backend message', value: status.message, mono: true }] : []),
              { label: 'App version', value: app?.version ?? '—', mono: true },
              { label: 'App platform', value: app?.platform ?? '—', mono: true },
            ]}
          />
          <QueryView state={info} resource="system info" compact>
            {(i) => (
              <KeyValueList
                items={[
                  { label: 'Backend version', value: i.version, mono: true },
                  { label: 'Python', value: i.python_version, mono: true },
                  { label: 'Platform', value: i.platform, mono: true },
                  { label: 'Data directory', value: i.data_dir, mono: true },
                  { label: 'Started', value: formatDateTime(i.started_at), mono: true },
                ]}
              />
            )}
          </QueryView>
        </div>
        <div className="flex flex-col gap-3">
          <h3 className="text-xs font-semibold text-fg-muted">Job system self-test</h3>
          <SelftestRunner />
        </div>
      </div>
    </Panel>
  );
}

export function SettingsPage() {
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-3 p-4">
      <SettingsForm />
      <Diagnostics />
    </div>
  );
}
