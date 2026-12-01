import { useState } from 'react';

import type { TableInspection } from '@/api/types';
import { Badge, cn, EmptyState, KeyValueList, Panel, Tabs } from '@/components/ui';

import { ColumnProfileTable } from './ColumnProfileTable';
import { DataPreviewGrid } from './DataPreviewGrid';
import { SHEET_STATE_TONE } from './inspectionModel';

const KIND_LABEL: Record<TableInspection['kind'], string> = {
  worksheet: 'worksheet',
  excel_table: 'Excel table',
  detected_region: 'detected region',
  dataset: 'dataset',
};

function DetectionBadge({ detection }: { detection: TableInspection['detection'] }) {
  return detection === 'exact' ? <Badge tone="success">exact</Badge> : <Badge tone="warning">heuristic</Badge>;
}

function ValueSourceBadge({ source }: { source: TableInspection['value_source'] }) {
  if (source === 'literal') return <Badge>literal values</Badge>;
  return <Badge tone="warning">{source === 'excel_cached' ? 'Excel cached values' : 'mixed: literal + Excel cached'}</Badge>;
}

function TableSummary({ table }: { table: TableInspection }) {
  return (
    <KeyValueList
      items={[
        { label: 'Kind', value: KIND_LABEL[table.kind] ?? table.kind },
        { label: 'Detection', value: <DetectionBadge detection={table.detection} /> },
        ...(table.sheet
          ? [
              {
                label: 'Sheet',
                value: (
                  <span className="inline-flex items-center gap-1.5">
                    {table.sheet}
                    {table.sheet_state && table.sheet_state !== 'visible' && <Badge tone={SHEET_STATE_TONE[table.sheet_state]}>{table.sheet_state}</Badge>}
                  </span>
                ),
              },
            ]
          : []),
        ...(table.range ? [{ label: 'Range', value: table.range, mono: true }] : []),
        { label: 'Header row', value: table.header_row === null || table.header_row === undefined ? 'none' : String(table.header_row) },
        { label: 'Size', value: `${table.row_count.toLocaleString()} rows × ${table.column_count.toLocaleString()} columns` },
        { label: 'Duplicate rows', value: table.duplicate_row_count.toLocaleString() },
        { label: 'Empty rows', value: table.empty_row_count.toLocaleString() },
        { label: 'Values', value: <ValueSourceBadge source={table.value_source} /> },
      ]}
    />
  );
}

type View = 'columns' | 'preview';

const PLURAL: Record<TableInspection['kind'], [string, string]> = {
  worksheet: ['worksheet', 'worksheets'],
  excel_table: ['Excel table', 'Excel tables'],
  detected_region: ['detected region', 'detected regions'],
  dataset: ['dataset', 'datasets'],
};

/** Counts per kind, so a workbook's worksheets are never reported as Excel tables. */
export function sourceSummary(tables: readonly TableInspection[]): string {
  if (tables.length === 0) return 'none found';
  const counts = new Map<TableInspection['kind'], number>();
  for (const t of tables) counts.set(t.kind, (counts.get(t.kind) ?? 0) + 1);
  const parts = (Object.keys(PLURAL) as TableInspection['kind'][])
    .filter((k) => counts.has(k))
    .map((k) => `${counts.get(k)} ${PLURAL[k][counts.get(k) === 1 ? 0 : 1]}`);
  if (tables.some((t) => t.kind === 'worksheet') && !counts.has('excel_table')) parts.push('0 Excel tables');
  return parts.join(' · ');
}

export function TablesPanel({ tables }: { tables: readonly TableInspection[] }) {
  const [selectedId, setSelectedId] = useState<string | null>(tables[0]?.table_id ?? null);
  const [view, setView] = useState<View>('columns');
  const selected = tables.find((t) => t.table_id === selectedId) ?? tables[0];

  return (
    <Panel title="Data sources" subtitle={sourceSummary(tables)}>
      {!selected ? (
        <EmptyState compact title="No tables found" description="The inspection found no tabular data in this file." />
      ) : (
        <div className="flex flex-col gap-3">
          {tables.length > 1 && (
            <ul className="flex max-h-40 flex-wrap gap-1.5 overflow-auto" aria-label="Tables in file">
              {tables.map((t) => {
                const active = t.table_id === selected.table_id;
                return (
                  <li key={t.table_id}>
                    <button
                      type="button"
                      aria-pressed={active}
                      onClick={() => setSelectedId(t.table_id)}
                      className={cn(
                        'flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs',
                        active ? 'border-accent bg-accent-soft text-fg' : 'border-line text-fg-muted hover:bg-surface-2 hover:text-fg',
                      )}
                    >
                      <span className="max-w-[200px] truncate font-medium">{t.name}</span>
                      <span className="text-fg-subtle">{KIND_LABEL[t.kind] ?? t.kind}</span>
                      {t.detection === 'heuristic' && <Badge tone="warning">heuristic</Badge>}
                      {t.sheet_state && t.sheet_state !== 'visible' && <Badge tone={SHEET_STATE_TONE[t.sheet_state]}>{t.sheet_state}</Badge>}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          <div>
            <h3 className="mb-2 text-[13px] font-semibold text-fg break-all">{selected.name}</h3>
            <TableSummary table={selected} />
          </div>
          <Tabs
            label="Table views"
            value={view}
            onChange={setView}
            items={[
              { value: 'columns', label: `Columns (${selected.columns.length})` },
              { value: 'preview', label: `Data preview (${selected.preview.length})` },
            ]}
          >
            {view === 'columns' ? <ColumnProfileTable table={selected} /> : <DataPreviewGrid key={selected.table_id} table={selected} />}
          </Tabs>
        </div>
      )}
    </Panel>
  );
}
