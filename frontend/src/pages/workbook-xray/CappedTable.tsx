import { useState } from 'react';

import { Button, Table, type Column } from '@/components/ui';

import { ROW_PAGE } from './xrayModel';

export interface CappedTableProps<T> {
  caption: string;
  columns: ReadonlyArray<Column<T>>;
  rows: readonly T[];
  rowKey: (row: T, index: number) => string;
  pageSize?: number;
  testId?: string;
}

/** Table that renders at most `pageSize` rows at a time, with a "Show more" control. */
export function CappedTable<T>({ caption, columns, rows, rowKey, pageSize = ROW_PAGE, testId }: CappedTableProps<T>) {
  const [limit, setLimit] = useState(pageSize);
  const shown = rows.slice(0, limit);
  const indexed = shown.map((row, index) => ({ row, index }));
  const wrapped: ReadonlyArray<Column<{ row: T; index: number }>> = columns.map((c) => ({ ...c, render: (r) => c.render(r.row) }));
  return (
    <div className="flex flex-col gap-2" data-testid={testId}>
      <div className="max-h-[520px] overflow-auto rounded-md border border-line">
        <Table caption={caption} columns={wrapped} rows={indexed} rowKey={(r) => rowKey(r.row, r.index)} />
      </div>
      {rows.length > shown.length ? (
        <div className="flex items-center justify-between gap-2 text-xs text-fg-muted">
          <span>
            Showing {shown.length.toLocaleString()} of {rows.length.toLocaleString()}
          </span>
          <Button size="sm" variant="secondary" onClick={() => setLimit((l) => l + pageSize)}>
            Show {Math.min(pageSize, rows.length - shown.length).toLocaleString()} more
          </Button>
        </div>
      ) : (
        rows.length > pageSize && <span className="text-xs text-fg-muted">Showing all {rows.length.toLocaleString()}</span>
      )}
    </div>
  );
}

export function Mono({ children, title }: { children: string; title?: string }) {
  return (
    <code className="font-mono text-xs break-all text-fg" title={title}>
      {children}
    </code>
  );
}
