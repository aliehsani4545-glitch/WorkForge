import { CircleAlert, Info, TriangleAlert, type LucideIcon } from 'lucide-react';

import type { Diagnostic, DiagnosticLevel } from '@/api/types';
import { Badge, EmptyState, Panel, type BadgeTone } from '@/components/ui';

import { DIAGNOSTIC_LEVELS, formatLocation, groupDiagnostics } from './inspectionModel';

const META: Record<DiagnosticLevel, { label: string; tone: BadgeTone; icon: LucideIcon; iconClass: string }> = {
  error: { label: 'Errors', tone: 'danger', icon: CircleAlert, iconClass: 'text-danger' },
  warning: { label: 'Warnings', tone: 'warning', icon: TriangleAlert, iconClass: 'text-warning' },
  info: { label: 'Info', tone: 'info', icon: Info, iconClass: 'text-info' },
};

export function DiagnosticsPanel({
  diagnostics,
  emptyDescription = 'The inspection reported no errors, warnings or notes.',
}: {
  diagnostics: readonly Diagnostic[];
  emptyDescription?: string;
}) {
  const groups = groupDiagnostics(diagnostics);
  return (
    <Panel title="Diagnostics" subtitle={`${diagnostics.length} total`}>
      {diagnostics.length === 0 ? (
        <EmptyState compact title="No diagnostics" description={emptyDescription} />
      ) : (
        <div className="flex flex-col gap-3">
          {DIAGNOSTIC_LEVELS.filter((lvl) => groups[lvl].length > 0).map((lvl) => {
            const m = META[lvl];
            const Icon = m.icon;
            return (
              <section key={lvl} aria-label={m.label} data-testid={`diagnostics-${lvl}`}>
                <h3 className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-fg">
                  {m.label} <Badge tone={m.tone}>{groups[lvl].length}</Badge>
                </h3>
                <ul className="flex flex-col divide-y divide-line rounded-md border border-line">
                  {groups[lvl].map((d, i) => {
                    const loc = formatLocation(d.location);
                    return (
                      <li key={`${d.code}-${i}`} className="flex items-start gap-2 px-2.5 py-1.5 text-[13px]">
                        <Icon size={14} aria-hidden="true" className={`mt-0.5 shrink-0 ${m.iconClass}`} />
                        <div className="min-w-0">
                          <p className="text-fg">{d.message}</p>
                          <p className="mt-0.5 flex flex-wrap gap-x-3 font-mono text-[11px] text-fg-subtle">
                            <span>{d.code}</span>
                            {loc && <span className="break-all">{loc}</span>}
                          </p>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </Panel>
  );
}
