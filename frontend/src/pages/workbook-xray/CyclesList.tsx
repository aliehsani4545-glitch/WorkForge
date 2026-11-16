import type { DependencyCycle } from '@/api/types';
import { EmptyState } from '@/components/ui';

const CYCLE_CAP = 500;

export function CyclesList({ cycles, truncated }: { cycles: readonly DependencyCycle[]; truncated: boolean }) {
  return (
    <div className="flex flex-col gap-2" data-testid="cycles-list">
      <p className="text-xs text-fg-muted">Cycles in the dependency graph as analysed (static references only).</p>
      {truncated && <p className="text-xs text-warning">More cycles exist than were reported: the analysis hit its cycle limit.</p>}
      {cycles.length === 0 ? (
        <EmptyState compact title="No cycles found" description="No circular references were found among statically resolvable references." />
      ) : (
        <ol className="flex flex-col divide-y divide-line rounded-md border border-line">
          {cycles.slice(0, CYCLE_CAP).map((c, i) => (
            <li key={`${i}:${c.cells.join('>')}`} className="px-3 py-1.5 font-mono text-xs break-all text-fg">
              <span className="mr-2 text-fg-subtle">#{i + 1}</span>
              {[...c.cells, c.cells[0] ?? ''].join(' → ')}
            </li>
          ))}
        </ol>
      )}
      {cycles.length > CYCLE_CAP && (
        <p className="text-xs text-fg-muted">
          Showing the first {CYCLE_CAP} of {cycles.length.toLocaleString()} cycles.
        </p>
      )}
    </div>
  );
}
