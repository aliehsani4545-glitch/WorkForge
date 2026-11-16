import { memo, useState } from 'react';

import type { TableInspection } from '@/api/types';
import { Button, EmptyState } from '@/components/ui';

import { cellText } from './inspectionModel';

/** Rows rendered initially and added per "Show more" click; keeps large previews responsive. */
export const PREVIEW_PAGE_ROWS = 500;

const Row = memo(function Row({ row, ordinal, width }: { row: readonly unknown[]; ordinal: number; width: number }) {
  const cells = [];
  for (let i = 0; i < width; i++) {
    const v = row[i];
    const text = cellText(v);
    const numeric = typeof v === 'number';
    cells.push(
      <td
        key={i}
        className={`max-w-[280px] truncate border-r border-b border-line px-2 py-1 ${numeric ? 'text-right font-mono tabular' : ''}`}
        title={text ?? 'null'}
      >
        {text === null ? <span className="text-fg-subtle italic">null</span> : text}
      </td>,
    );
  }
  return (
    <tr className="hover:bg-surface-2">
      <th scope="row" className="sticky left-0 border-r border-b border-line bg-surface-2 px-2 py-1 text-right font-mono text-[11px] font-normal text-fg-subtle">
        {ordinal}
      </th>
      {cells}
    </tr>
  );
});

export function DataPreviewGrid({ table }: { table: TableInspection }) {
  const [limit, setLimit] = useState(PREVIEW_PAGE_ROWS);
  const rows = table.preview;
  const headerWidth = table.columns.length;
  const width = rows.reduce((w, r) => Math.max(w, r.length), headerWidth);
  const shown = rows.slice(0, limit);

  if (rows.length === 0) {
    return <EmptyState compact title="No preview rows" description={table.row_count === 0 ? 'The table has no data rows.' : 'The inspection stored no preview rows.'} />;
  }

  return (
    <div className="flex flex-col gap-2">
      {table.preview_truncated && (
        <p className="text-xs text-fg-muted" data-testid="preview-truncated">
          Preview truncated - showing first {rows.length.toLocaleString()} of {table.row_count.toLocaleString()} rows.
        </p>
      )}
      <div className="max-h-[480px] overflow-auto rounded-md border border-line" data-testid="data-preview">
        <table className="border-separate border-spacing-0 text-xs">
          <caption className="sr-only">Data preview of {table.name}</caption>
          <thead>
            <tr>
              <th scope="col" className="sticky top-0 left-0 z-[2] border-r border-b border-line bg-surface-2 px-2 py-1 text-right font-mono text-[11px] font-normal text-fg-subtle">
                #
              </th>
              {Array.from({ length: width }, (_, i) => (
                <th
                  key={i}
                  scope="col"
                  className="sticky top-0 z-[1] max-w-[280px] truncate border-r border-b border-line bg-surface-2 px-2 py-1 text-left font-semibold text-fg"
                  title={table.columns[i]?.name}
                >
                  {table.columns[i]?.name ?? <span className="text-fg-subtle italic">column {i}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((r, i) => (
              <Row key={i} row={r} ordinal={i + 1} width={width} />
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between gap-2 text-xs text-fg-muted">
        <span>
          Rendering {shown.length.toLocaleString()} of {rows.length.toLocaleString()} preview rows. Row numbers are positions in the preview.
        </span>
        {shown.length < rows.length && (
          <Button size="sm" variant="secondary" onClick={() => setLimit((l) => l + PREVIEW_PAGE_ROWS)}>
            Show {Math.min(PREVIEW_PAGE_ROWS, rows.length - shown.length).toLocaleString()} more
          </Button>
        )}
      </div>
    </div>
  );
}
