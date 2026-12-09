import type { WorkbookMetadata } from '@/api/types';
import { Badge, EmptyState, KeyValueList, Panel, Table, type Column } from '@/components/ui';

import { cellText, SHEET_STATE_TONE, sheetState } from './inspectionModel';

type DefinedNameRow = WorkbookMetadata['defined_names'][number] & { key: string };

const NAME_COLUMNS: ReadonlyArray<Column<DefinedNameRow>> = [
  { key: 'name', header: 'Name', render: (n) => <span className="font-mono text-xs">{n.name}</span> },
  { key: 'value', header: 'Value', render: (n) => <span className="font-mono text-xs break-all">{n.value}</span> },
  { key: 'scope', header: 'Scope', render: (n) => (n.scope ? <span className="text-xs">{n.scope}</span> : <span className="text-xs text-fg-subtle">Workbook</span>) },
  { key: 'hidden', header: 'Hidden', render: (n) => (n.hidden ? <Badge tone="warning">hidden</Badge> : <span className="text-xs text-fg-subtle">no</span>) },
];

function Count({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <div className="rounded-md border border-line bg-surface-2 px-2.5 py-1.5">
      <div className="text-[11px] text-fg-subtle">{label}</div>
      <div className={`font-mono text-sm tabular ${warn && value > 0 ? 'text-warning' : 'text-fg'}`}>{value.toLocaleString()}</div>
    </div>
  );
}

export function WorkbookPanel({ workbook }: { workbook: WorkbookMetadata }) {
  const props = Object.entries(workbook.properties).filter(([, v]) => v !== null && v !== undefined && v !== '');
  const names: DefinedNameRow[] = workbook.defined_names.map((n, i) => ({ ...n, key: `${n.scope ?? ''}!${n.name}!${i}` }));
  return (
    <Panel title="Workbook">
      <div className="flex flex-col gap-4">
        <section aria-label="Sheets">
          <h3 className="mb-1.5 text-xs font-semibold text-fg">Sheets ({workbook.sheet_names.length})</h3>
          <ul className="flex flex-wrap gap-1.5">
            {workbook.sheet_names.map((s) => {
              const state = sheetState(s, workbook.hidden_sheets, workbook.very_hidden_sheets);
              return (
                <li
                  key={s}
                  className={`flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs ${state === 'visible' ? 'border-line' : state === 'hidden' ? 'border-warning/60' : 'border-danger/60'}`}
                >
                  <span className="text-fg">{s}</span>
                  {state !== 'visible' && <Badge tone={SHEET_STATE_TONE[state]}>{state}</Badge>}
                </li>
              );
            })}
          </ul>
        </section>

        <section aria-label="Workbook counts" className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4">
          <Count label="Formula cells" value={workbook.formula_cell_count} />
          <Count label="Formulas missing cached value" value={workbook.formulas_without_cached_value} warn />
          {workbook.formulas_with_empty_text_result === null || workbook.formulas_with_empty_text_result === undefined ? (
            <div className="rounded-md border border-line bg-surface-2 px-2.5 py-1.5" data-testid="empty-text-not-determined">
              <div className="text-[11px] text-fg-subtle">Formulas returning empty text</div>
              <div className="text-xs text-warning">not separated in this inspection (included in the missing count); re-inspect</div>
            </div>
          ) : (
            <Count label="Formulas returning empty text" value={workbook.formulas_with_empty_text_result} />
          )}
          <Count label="External links" value={workbook.external_link_count} warn />
          <Count label="Merged ranges" value={workbook.merged_cell_range_count} />
          <Count label="Data validations" value={workbook.data_validation_count} />
          <Count label="Conditional formats" value={workbook.conditional_format_count} />
          <div className="rounded-md border border-line bg-surface-2 px-2.5 py-1.5">
            <div className="text-[11px] text-fg-subtle">Macros (VBA)</div>
            <div className="text-sm">{workbook.has_macros ? <Badge tone="danger">present, never executed</Badge> : <span className="text-fg">none</span>}</div>
          </div>
        </section>

        <section aria-label="Defined names">
          <h3 className="mb-1.5 text-xs font-semibold text-fg">Defined names ({workbook.defined_names.length})</h3>
          {names.length === 0 ? (
            <EmptyState compact title="No defined names" />
          ) : (
            <div className="max-h-64 overflow-auto rounded-md border border-line">
              <Table caption="Defined names" columns={NAME_COLUMNS} rows={names} rowKey={(n) => n.key} />
            </div>
          )}
        </section>

        <section aria-label="Document properties">
          <h3 className="mb-1.5 text-xs font-semibold text-fg">Document properties</h3>
          {props.length === 0 ? (
            <p className="text-xs text-fg-subtle">No document properties recorded.</p>
          ) : (
            <KeyValueList items={props.map(([k, v]) => ({ label: k, value: cellText(v) ?? 'null' }))} />
          )}
        </section>
      </div>
    </Panel>
  );
}
