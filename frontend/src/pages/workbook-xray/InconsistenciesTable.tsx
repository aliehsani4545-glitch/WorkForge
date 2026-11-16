import { TriangleAlert } from 'lucide-react';

import type { FormulaInconsistency } from '@/api/types';
import { Badge, EmptyState, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';
import { POTENTIAL_PROBLEM_LABEL } from './xrayModel';

export function InconsistenciesTable({ items, minNeighbors }: { items: readonly FormulaInconsistency[]; minNeighbors: number }) {
  if (items.length === 0) {
    return (
      <EmptyState
        compact
        title="No inconsistent formulas found"
        description="No formula differed from the pattern shared by its neighbours under the current parameters."
      />
    );
  }
  const columns: ReadonlyArray<Column<FormulaInconsistency>> = [
    {
      key: 'class',
      header: 'Finding',
      render: () => (
        <Badge tone="warning">
          <TriangleAlert size={11} aria-hidden="true" />
          {POTENTIAL_PROBLEM_LABEL}
        </Badge>
      ),
    },
    { key: 'sheet', header: 'Sheet', render: (i) => <span className="break-all">{i.sheet}</span> },
    { key: 'cell', header: 'Cell', render: (i) => <Mono>{i.cell}</Mono> },
    { key: 'formula', header: 'Formula', render: (i) => <Mono title={i.normalized}>{i.formula}</Mono> },
    {
      key: 'expected',
      header: 'Expected (example)',
      render: (i) => (
        <div className="flex flex-col">
          <Mono>{i.expected_example_cell}</Mono>
          <Mono title={i.expected_normalized}>{i.expected_example_formula}</Mono>
        </div>
      ),
    },
    { key: 'direction', header: 'Direction', render: (i) => i.direction },
    { key: 'region', header: 'Region', render: (i) => <Mono>{i.region}</Mono> },
    { key: 'matching', header: 'Matching', align: 'right', render: (i) => i.matching_neighbors.toLocaleString() },
    { key: 'differing', header: 'Differing', align: 'right', render: (i) => i.differing_neighbors.toLocaleString() },
    { key: 'explanation', header: 'Explanation', render: (i) => <span className="text-xs text-fg-muted">{i.explanation}</span> },
  ];
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">
        Each row is a <strong>{POTENTIAL_PROBLEM_LABEL.toLowerCase()}</strong>, not proof of an error: the formula differs from the form shared by at
        least {minNeighbors} neighbouring formula{minNeighbors === 1 ? '' : 's'} in the same run. Totals rows and intentional exceptions are flagged too.
        Matching and differing counts include the cell itself.
      </p>
      <CappedTable
        caption="Inconsistent formulas (potential problems)"
        columns={columns}
        rows={items}
        rowKey={(i) => `${i.sheet}!${i.cell}:${i.direction}`}
        testId="inconsistencies-table"
      />
    </div>
  );
}
