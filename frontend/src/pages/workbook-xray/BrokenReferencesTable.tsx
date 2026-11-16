import type { BrokenReference } from '@/api/types';
import { Badge, EmptyState, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';
import { BROKEN_REASON_LABEL } from './xrayModel';

const COLUMNS: ReadonlyArray<Column<BrokenReference>> = [
  { key: 'sheet', header: 'Sheet', render: (b) => <span className="break-all">{b.sheet}</span> },
  { key: 'cell', header: 'Cell', render: (b) => <Mono>{b.cell}</Mono> },
  { key: 'formula', header: 'Formula', render: (b) => <Mono>{b.formula}</Mono> },
  {
    key: 'reason',
    header: 'Reason',
    render: (b) => <Badge tone={b.reason === 'external_reference' ? 'info' : 'danger'}>{BROKEN_REASON_LABEL[b.reason] ?? b.reason}</Badge>,
  },
  { key: 'detail', header: 'Detail', render: (b) => <span className="text-xs text-fg-muted">{b.detail}</span> },
];

export function BrokenReferencesTable({ items }: { items: readonly BrokenReference[] }) {
  if (items.length === 0) return <EmptyState compact title="No broken references found" />;
  return (
    <CappedTable
      caption="Broken references"
      columns={COLUMNS}
      rows={items}
      rowKey={(b, i) => `${b.sheet}!${b.cell}:${b.reason}:${i}`}
      testId="broken-table"
    />
  );
}
