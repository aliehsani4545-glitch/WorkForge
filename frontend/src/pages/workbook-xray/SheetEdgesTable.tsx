import type { SheetSummary } from '@/api/types';
import { Badge, type Column } from '@/components/ui';

import { CappedTable } from './CappedTable';
import type { GraphEdge, GraphLayout } from './sheetGraphLayout';

const label = (id: string) => id.slice(id.indexOf(':') + 1);

/** Accessible table alternative to the sheet-dependency diagram: one row per diagram edge. */
export function SheetEdgesTable({ layout, sheets }: { layout: GraphLayout; sheets: readonly SheetSummary[] }) {
  const stateOf = new Map(sheets.map((s) => [s.name, s.state]));
  const columns: ReadonlyArray<Column<GraphEdge>> = [
    {
      key: 'source',
      header: 'From sheet',
      render: (e) => (
        <span className="break-all">
          {label(e.source)}
          {stateOf.get(label(e.source)) && stateOf.get(label(e.source)) !== 'visible' && <span className="ml-1 text-[11px] text-fg-muted">({stateOf.get(label(e.source))})</span>}
        </span>
      ),
    },
    { key: 'target', header: 'References', render: (e) => <span className="break-all">{label(e.target)}</span> },
    { key: 'count', header: 'Reference count', align: 'right', render: (e) => e.referenceCount.toLocaleString() },
    {
      key: 'kind',
      header: 'Kind',
      render: (e) =>
        e.external ? (
          <Badge tone="info">external</Badge>
        ) : e.target.startsWith('missing:') ? (
          <Badge tone="danger">unknown sheet</Badge>
        ) : e.selfLoop ? (
          <Badge>same sheet</Badge>
        ) : (
          <Badge>internal</Badge>
        ),
    },
  ];
  return <CappedTable caption="Sheet dependency edges" columns={columns} rows={layout.edges} rowKey={(e) => e.id} testId="sheet-edges-table" />;
}
