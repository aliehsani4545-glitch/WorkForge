import type { WorkbookXRay } from '@/api/types';
import { cn } from '@/components/ui';

import { overviewCounts } from './xrayModel';

/** Count tiles from the record. Non-zero finding counts get a warning accent. */
export function OverviewCards({ xray }: { xray: WorkbookXRay }) {
  const counts = overviewCounts(xray);
  return (
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8" aria-label="Analysis counts">
      {counts.map((c) => {
        const flagged = c.attention && c.value > 0;
        return (
          <li
            key={c.key}
            data-testid={`count-${c.key}`}
            className={cn('rounded-lg border bg-surface px-3 py-2', flagged ? 'border-warning/60' : 'border-line')}
          >
            <p className="text-[11px] font-medium tracking-wide text-fg-subtle uppercase">{c.label}</p>
            <p className={cn('mt-0.5 text-xl font-semibold tabular', flagged ? 'text-warning' : 'text-fg')}>{c.value.toLocaleString()}</p>
          </li>
        );
      })}
    </ul>
  );
}
