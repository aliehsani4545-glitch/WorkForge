import type { FormulaGroup } from '@/api/types';
import { EmptyState, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';

export function FormulaGroupsTable({ groups }: { groups: readonly FormulaGroup[] }) {
  if (groups.length === 0) return <EmptyState compact title="No formula groups" description="The workbook has no formulas to group." />;
  const columns: ReadonlyArray<Column<FormulaGroup>> = [
    { key: 'sheet', header: 'Sheet', render: (g) => <span className="break-all">{g.sheet}</span> },
    { key: 'range', header: 'Range', render: (g) => <Mono>{g.range}</Mono> },
    { key: 'orientation', header: 'Run', render: (g) => g.orientation },
    { key: 'cells', header: 'Cells', align: 'right', render: (g) => g.cell_count.toLocaleString() },
    { key: 'example', header: 'Example formula', render: (g) => <Mono>{g.example_formula}</Mono> },
    { key: 'normalized', header: 'Normalized form', render: (g) => <Mono>{g.normalized}</Mono> },
  ];
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">A group is a maximal run of adjacent cells in one row or column sharing one normalized (relative) formula.</p>
      <CappedTable caption="Formula groups" columns={columns} rows={groups} rowKey={(g) => g.group_id} testId="groups-table" />
    </div>
  );
}
