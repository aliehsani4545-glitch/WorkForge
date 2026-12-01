/** Scheduling models imported from this file, and whether the file changed since the import. */
import { CalendarClock } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { useNavigation } from '@/app/navigation';
import { Badge, Button, Panel } from '@/components/ui';

export function SchedulingLinks({ projectId, fileId, inspectionId }: { projectId: string; fileId: string; inspectionId: string }) {
  const { navigate } = useNavigation();
  const links = useBackendApi(() => endpoints.scheduleFileLinks(projectId, fileId), [projectId, fileId, inspectionId]);
  const list = links.data ?? [];
  if (list.length === 0) return null;
  return (
    <Panel title="Used by scheduling" subtitle="Models imported from this workbook">
      <ul className="flex flex-col gap-2 text-xs" aria-label="Scheduling models from this file">
        {list.map((l) => (
          <li key={l.model_id} className="flex flex-wrap items-center gap-2">
            <CalendarClock size={13} aria-hidden="true" />
            <span className="font-medium text-fg">{l.model_name}</span>
            <span className="text-fg-muted">v{l.model_version} · sheet {l.sheet} {l.range}</span>
            {l.status === 'changed' ? (
              <Badge tone="warning">file changed since import</Badge>
            ) : l.status === 'unchanged' ? (
              <Badge tone="success">unchanged since import</Badge>
            ) : (
              <Badge tone="neutral">not inspected</Badge>
            )}
          </li>
        ))}
      </ul>
      {list.some((l) => l.status === 'changed') && (
        <p className="mt-2 text-xs text-warning">The latest inspection differs from the imported version. Write-back and the workbook part of impact analyses are refused until the workbook is imported again.</p>
      )}
      <div className="mt-2"><Button size="sm" variant="ghost" onClick={() => navigate('scheduling-lab')}>Open Scheduling Lab</Button></div>
    </Panel>
  );
}
