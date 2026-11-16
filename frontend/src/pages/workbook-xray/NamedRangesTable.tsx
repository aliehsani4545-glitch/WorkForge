import type { NamedRangeCheck } from '@/api/types';
import { Badge, EmptyState, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';

const COLUMNS: ReadonlyArray<Column<NamedRangeCheck>> = [
  { key: 'name', header: 'Name', render: (n) => <Mono>{n.name}</Mono> },
  { key: 'value', header: 'Refers to', render: (n) => <Mono>{n.value}</Mono> },
  { key: 'scope', header: 'Scope', render: (n) => n.scope ?? <span className="text-fg-muted">Workbook</span> },
  {
    key: 'valid',
    header: 'Validity',
    render: (n) => (n.valid ? <Badge tone="success">valid</Badge> : <Badge tone="danger">invalid{n.reason ? `: ${n.reason}` : ''}</Badge>),
  },
  { key: 'refs', header: 'Used by', align: 'right', render: (n) => n.referenced_by_count.toLocaleString() },
];

export function NamedRangesTable({ items }: { items: readonly NamedRangeCheck[] }) {
  if (items.length === 0) return <EmptyState compact title="No named ranges" description="The workbook defines no names." />;
  return <CappedTable caption="Named ranges" columns={COLUMNS} rows={items} rowKey={(n, i) => `${n.scope ?? ''}::${n.name}:${i}`} testId="names-table" />;
}
