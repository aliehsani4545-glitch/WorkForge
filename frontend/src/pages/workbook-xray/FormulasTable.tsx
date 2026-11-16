import { useMemo, useState } from 'react';

import type { FormulaCell, SheetSummary } from '@/api/types';
import { Badge, Checkbox, EmptyState, Input, Select, type Column } from '@/components/ui';

import { CappedTable, Mono } from './CappedTable';
import { EMPTY_FORMULA_FILTER, filterFormulas, type FormulaFilter } from './xrayModel';

const COLUMNS: ReadonlyArray<Column<FormulaCell>> = [
  { key: 'sheet', header: 'Sheet', render: (c) => <span className="break-all">{c.sheet}</span> },
  { key: 'cell', header: 'Cell', render: (c) => <Mono>{c.cell}</Mono> },
  { key: 'formula', header: 'Formula', render: (c) => <Mono>{c.formula}</Mono> },
  { key: 'normalized', header: 'Normalized', render: (c) => <Mono>{c.normalized}</Mono> },
  {
    key: 'functions',
    header: 'Functions',
    render: (c) => <span className="font-mono text-[11px] text-fg-muted">{c.functions.join(', ') || '—'}</span>,
  },
  {
    key: 'flags',
    header: 'Flags',
    render: (c) => (
      <div className="flex flex-wrap gap-1">
        {c.is_volatile && <Badge tone="warning">volatile</Badge>}
        {c.has_dynamic_reference && <Badge tone="info">dynamic ref</Badge>}
        {c.has_error_literal && <Badge tone="danger">error literal</Badge>}
      </div>
    ),
  },
];

export interface FormulasTableProps {
  formulas: readonly FormulaCell[];
  sheets: readonly SheetSummary[];
  totalCount: number;
  truncated: boolean;
}

export function FormulasTable({ formulas, sheets, totalCount, truncated }: FormulasTableProps) {
  const [filter, setFilter] = useState<FormulaFilter>(EMPTY_FORMULA_FILTER);
  const rows = useMemo(() => filterFormulas(formulas, filter), [formulas, filter]);
  const set = (p: Partial<FormulaFilter>) => setFilter((f) => ({ ...f, ...p }));

  if (formulas.length === 0) return <EmptyState compact title="No formulas" description="The workbook contains no formula cells." />;

  return (
    <div className="flex flex-col gap-3">
      {truncated && (
        <p className="text-xs text-warning" data-testid="formulas-truncated-note">
          Showing {formulas.length.toLocaleString()} of {totalCount.toLocaleString()} formulas: the analysis returned only up to max_formulas.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-64">
          <Input label="Search formulas" placeholder="Cell, formula, function…" value={filter.query} onChange={(e) => set({ query: e.target.value })} />
        </div>
        <div className="w-48">
          <Select
            label="Sheet"
            value={filter.sheet}
            onChange={(v) => set({ sheet: v })}
            options={[{ value: '', label: 'All sheets' }, ...sheets.map((s) => ({ value: s.name, label: s.name }))]}
          />
        </div>
        <Checkbox label="Volatile" checked={filter.volatile} onChange={(v) => set({ volatile: v })} />
        <Checkbox label="Dynamic reference" checked={filter.dynamic} onChange={(v) => set({ dynamic: v })} />
        <Checkbox label="Error literal" checked={filter.error} onChange={(v) => set({ error: v })} />
      </div>
      <p className="text-xs text-fg-muted" aria-live="polite">
        {rows.length.toLocaleString()} matching formula{rows.length === 1 ? '' : 's'}
      </p>
      {rows.length === 0 ? (
        <EmptyState compact title="No matching formulas" description="Change the search or filters." />
      ) : (
        <CappedTable
          key={JSON.stringify(filter)}
          caption="Formulas"
          columns={COLUMNS}
          rows={rows}
          rowKey={(c) => `${c.sheet}!${c.cell}`}
          testId="formulas-table"
        />
      )}
    </div>
  );
}
