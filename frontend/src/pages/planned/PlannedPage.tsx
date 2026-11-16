import { Construction } from 'lucide-react';

import type { EngineInfo, EngineStatus } from '@/api/types';
import { useEngines } from '@/app/engines';
import type { SectionDef } from '@/app/sections';
import { Badge, ErrorState, Panel, Spinner, type BadgeTone } from '@/components/ui';

export const ENGINE_STATUS_TONE: Record<EngineStatus, BadgeTone> = {
  available: 'success',
  partial: 'warning',
  planned: 'neutral',
};

function EngineRow({ id, engine }: { id: string; engine: EngineInfo | undefined }) {
  if (!engine) {
    return (
      <li className="flex items-center justify-between gap-3 py-2">
        <span className="font-mono text-xs text-fg-muted">{id}</span>
        <Badge tone="warning">not reported by backend</Badge>
      </li>
    );
  }
  return (
    <li className="flex items-start justify-between gap-3 py-2">
      <div className="min-w-0">
        <p className="text-[13px] font-medium text-fg">
          {engine.name} <span className="font-mono text-xs font-normal text-fg-subtle">#{engine.number} · {engine.id}</span>
        </p>
        <p className="text-xs text-fg-muted">{engine.description}</p>
        {engine.capabilities.length > 0 && (
          <p className="mt-1 text-xs text-fg-subtle">Implemented capabilities: {engine.capabilities.join(', ')}</p>
        )}
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        <Badge tone={ENGINE_STATUS_TONE[engine.status]} dot>
          {engine.status}
        </Badge>
        <span className="text-[11px] text-fg-subtle">Phase {engine.phase}</span>
      </div>
    </li>
  );
}

/**
 * Honest placeholder for a section without a UI yet. It never shows feature
 * controls or sample data; engine status comes from GET /engines.
 */
export function PlannedPage({ section }: { section: SectionDef }) {
  const engines = useEngines();
  const byId = new Map((engines.data ?? []).map((e) => [e.id, e]));

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4 p-6" data-testid="planned-page">
      <div className="flex items-start gap-4 rounded-lg border border-dashed border-line-strong bg-surface p-5">
        <Construction size={28} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-fg">{section.label}</h2>
            <Badge tone="warning">Planned — Phase {section.phase}</Badge>
          </div>
          <p className="mt-1 text-[13px] text-fg-muted">{section.summary}</p>
          <p className="mt-3 text-[13px] font-medium text-fg">
            This module is not yet available. It is scheduled for roadmap Phase {section.phase}; nothing in this section is
            functional in the current build.
          </p>
        </div>
      </div>

      {section.planned && section.planned.length > 0 && (
        <Panel title="Planned scope" subtitle="Intended capabilities; none are implemented yet">
          <ul className="list-disc space-y-1 pl-5 text-[13px] text-fg-muted">
            {section.planned.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Panel>
      )}

      {section.engines.length > 0 && (
        <Panel title="Backend engine status" subtitle="Live from GET /api/v1/engines">
          {engines.error ? (
            <ErrorState compact title="Could not load engine status" code={engines.error.code} message={engines.error.message} onRetry={engines.refetch} />
          ) : !engines.data ? (
            <div className="flex items-center gap-2 text-xs text-fg-muted">
              {engines.loading ? <Spinner size={14} label="Loading engine status…" /> : 'Engine status loads once the backend is ready.'}
              <span className="text-fg-subtle">Roadmap phase: {section.phase}</span>
            </div>
          ) : (
            <ul className="divide-y divide-line">
              {section.engines.map((id) => (
                <EngineRow key={id} id={id} engine={byId.get(id)} />
              ))}
            </ul>
          )}
        </Panel>
      )}
    </div>
  );
}
