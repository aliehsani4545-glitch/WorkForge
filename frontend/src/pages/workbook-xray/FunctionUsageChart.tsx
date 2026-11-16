import { EmptyState } from '@/components/ui';

import { sortedFunctionUsage } from './xrayModel';

/** Horizontal bars of function usage (formula cells using each function), sorted by count. */
export function FunctionUsageChart({ usage, formulaCount }: { usage: Record<string, number>; formulaCount: number }) {
  const rows = sortedFunctionUsage(usage);
  if (rows.length === 0) return <EmptyState compact title="No functions used" description="No formula calls a worksheet function." />;
  const max = rows[0]!.count;
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">Number of formula cells using each function. A cell that uses a function twice counts once.</p>
      <table className="w-full text-[13px]" data-testid="function-usage">
        <caption className="sr-only">Function usage</caption>
        <thead>
          <tr className="text-[11px] tracking-wide text-fg-subtle uppercase">
            <th scope="col" className="w-40 py-1 text-left font-semibold">
              Function
            </th>
            <th scope="col" className="py-1 text-left font-semibold">
              Formula cells
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const pct = formulaCount > 0 ? Math.round((r.count / formulaCount) * 100) : null;
            return (
              <tr key={r.name} title={`${r.name}: ${r.count.toLocaleString()} cells${pct !== null ? ` (${pct}% of formulas)` : ''}`}>
                <th scope="row" className="py-0.5 pr-3 text-left font-mono text-xs font-normal text-fg">
                  {r.name}
                </th>
                <td className="py-0.5">
                  <div className="flex items-center gap-2">
                    <div className="h-3 max-w-md flex-1">
                      <div className="h-full rounded-r bg-accent" style={{ width: `${Math.max(1, (r.count / max) * 100)}%` }} aria-hidden="true" />
                    </div>
                    <span className="w-24 text-xs text-fg-muted tabular">
                      {r.count.toLocaleString()}
                      {pct !== null && <span className="text-fg-subtle"> · {pct}%</span>}
                    </span>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
