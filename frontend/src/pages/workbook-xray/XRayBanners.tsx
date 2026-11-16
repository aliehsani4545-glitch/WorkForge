import { Info, TriangleAlert, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';

import type { WorkbookXRay } from '@/api/types';
import { cn } from '@/components/ui';

import { XRAY_HONESTY_TEXT } from './xrayModel';

export function Banner({ tone, icon: Icon, children, testId }: { tone: 'warning' | 'info'; icon: LucideIcon; children: ReactNode; testId: string }) {
  return (
    <div
      role="note"
      data-testid={testId}
      className={cn(
        'flex items-start gap-2.5 rounded-md border px-3 py-2 text-[13px] text-fg',
        tone === 'warning' ? 'border-warning/50 bg-warning-soft' : 'border-info/40 bg-info-soft',
      )}
    >
      <Icon size={16} aria-hidden="true" className={cn('mt-0.5 shrink-0', tone === 'warning' ? 'text-warning' : 'text-info')} />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** Always rendered on X-Ray results (analysis and diff). Not dismissable. */
export function HonestyBanner() {
  return (
    <Banner tone="info" icon={Info} testId="xray-honesty-banner">
      {XRAY_HONESTY_TEXT}
    </Banner>
  );
}

/** Honesty banner plus warnings about incomplete graphs and truncated output. */
export function XRayBanners({ xray }: { xray: WorkbookXRay }) {
  const g = xray.dependency_graph;
  return (
    <div className="flex flex-col gap-2" aria-label="Analysis notices">
      <HonestyBanner />
      {!g.complete && (
        <Banner tone="warning" icon={TriangleAlert} testId="xray-incomplete-banner">
          <p className="font-medium">The dependency graph is incomplete.</p>
          {g.incompleteness_reasons.length > 0 ? (
            <ul className="mt-1 list-disc pl-4 text-xs text-fg-muted">
              {g.incompleteness_reasons.map((r, i) => (
                <li key={`${i}:${r}`}>{r}</li>
              ))}
            </ul>
          ) : (
            <p className="mt-0.5 text-xs text-fg-muted">The analysis did not report a reason.</p>
          )}
          <p className="mt-1 text-xs text-fg-muted">Dependencies, edges and cycles below cover only what could be resolved statically.</p>
        </Banner>
      )}
      {xray.formulas_truncated && (
        <Banner tone="warning" icon={TriangleAlert} testId="xray-formulas-truncated-banner">
          Formula list truncated: {xray.formulas.length.toLocaleString()} of {xray.formula_count.toLocaleString()} formulas were returned (max_formulas).
        </Banner>
      )}
      {xray.cycles_truncated && (
        <Banner tone="warning" icon={TriangleAlert} testId="xray-cycles-truncated-banner">
          Cycle list truncated: more cycles exist than the {xray.cycles.length.toLocaleString()} reported.
        </Banner>
      )}
    </div>
  );
}
