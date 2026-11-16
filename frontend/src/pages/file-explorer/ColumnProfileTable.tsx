import type { ColumnProfile, TableInspection } from '@/api/types';
import { Badge, EmptyState, Table, type Column } from '@/components/ui';

import { cellText, formatPercent, formatTypeCounts, nullPercent, TYPE_TONE } from './inspectionModel';

function Samples({ values }: { values: readonly unknown[] }) {
  if (values.length === 0) return <span className="text-xs text-fg-subtle">—</span>;
  return (
    <span className="flex max-w-[320px] flex-wrap gap-1">
      {values.map((v, i) => {
        const t = cellText(v);
        return (
          <span key={i} className="max-w-[140px] truncate rounded bg-surface-3 px-1 font-mono text-[11px] text-fg-muted" title={t ?? 'null'}>
            {t === null ? <span className="text-fg-subtle italic">null</span> : t === '' ? <span className="text-fg-subtle italic">empty</span> : t}
          </span>
        );
      })}
    </span>
  );
}

export function ColumnProfileTable({ table }: { table: TableInspection }) {
  const columns: ReadonlyArray<Column<ColumnProfile>> = [
    { key: 'index', header: '#', align: 'right', render: (c) => <span className="font-mono text-xs text-fg-subtle">{c.index}</span> },
    { key: 'name', header: 'Column', render: (c) => <span className="font-medium break-all">{c.name}</span> },
    { key: 'type', header: 'Type', render: (c) => <Badge tone={TYPE_TONE[c.inferred_type] ?? 'neutral'}>{c.inferred_type}</Badge> },
    {
      key: 'nulls',
      header: 'Nulls',
      align: 'right',
      render: (c) => (
        <span className="font-mono text-xs whitespace-nowrap">
          {c.null_count.toLocaleString()} <span className="text-fg-subtle">({formatPercent(nullPercent(c, table))})</span>
        </span>
      ),
    },
    {
      key: 'distinct',
      header: 'Distinct',
      align: 'right',
      render: (c) => <span className="font-mono text-xs">{c.distinct_count === null || c.distinct_count === undefined ? '—' : c.distinct_count.toLocaleString()}</span>,
    },
    {
      key: 'formulas',
      header: 'Formulas',
      align: 'right',
      render: (c) => <span className={`font-mono text-xs ${c.formula_count > 0 ? 'text-fg' : 'text-fg-subtle'}`}>{c.formula_count.toLocaleString()}</span>,
    },
    { key: 'samples', header: 'Sample values', render: (c) => <Samples values={c.sample_values} /> },
    {
      key: 'types',
      header: 'Type counts',
      render: (c) => <span className="font-mono text-[11px] whitespace-nowrap text-fg-muted">{formatTypeCounts(c.type_counts) || '—'}</span>,
    },
  ];

  if (table.columns.length === 0) return <EmptyState compact title="No columns profiled" />;
  return (
    <div className="max-h-[420px] overflow-auto rounded-md border border-line" data-testid="column-profile">
      <Table caption={`Column profile of ${table.name}`} columns={columns} rows={table.columns} rowKey={(c) => String(c.index)} />
    </div>
  );
}
