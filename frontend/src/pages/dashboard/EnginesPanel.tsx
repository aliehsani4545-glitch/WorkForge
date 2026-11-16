import type { EngineStatus } from '@/api/types';
import { useEngines } from '@/app/engines';
import { QueryView } from '@/components/QueryView';
import { Badge, Panel } from '@/components/ui';
import { ENGINE_STATUS_TONE } from '@/pages/planned/PlannedPage';

const ORDER: EngineStatus[] = ['available', 'partial', 'planned'];

export function EnginesPanel() {
  const engines = useEngines();
  return (
    <Panel
      title="Engine availability"
      subtitle="Reported by the backend module registry"
      actions={
        engines.data && (
          <div className="flex gap-1.5">
            {ORDER.map((s) => (
              <Badge key={s} tone={ENGINE_STATUS_TONE[s]}>
                {engines.data!.filter((e) => e.status === s).length} {s}
              </Badge>
            ))}
          </div>
        )
      }
    >
      <QueryView state={engines} resource="engines" isEmpty={(d) => d.length === 0} compact>
        {(list) => (
          <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {[...list]
              .sort((a, b) => a.number - b.number)
              .map((e) => (
                <li
                  key={e.id}
                  className="flex flex-col gap-1 rounded-md border border-line bg-surface-2 px-2.5 py-2"
                  title={e.description}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-[13px] font-medium text-fg">
                      <span className="mr-1.5 font-mono text-[11px] text-fg-subtle">{String(e.number).padStart(2, '0')}</span>
                      {e.name}
                    </span>
                    <Badge tone={ENGINE_STATUS_TONE[e.status]} dot>
                      {e.status}
                    </Badge>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[11px] text-fg-subtle">
                    <span className="truncate">{e.description}</span>
                    <span className="shrink-0 font-mono">P{e.phase}</span>
                  </div>
                </li>
              ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}
