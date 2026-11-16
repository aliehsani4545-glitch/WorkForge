import { Plus, X } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { TableBinding } from '@/api/types';
import { Button, Checkbox, Input } from '@/components/ui';

export interface TableColumnsState {
  /** Column names from the latest data quality record, or null when unknown. */
  columns: string[] | null;
  loading: boolean;
}

/** Columns of a bound table from its latest Data Studio record; null when the table was not analysed (or on error). */
export function useTableColumns(projectId: string, binding: TableBinding): TableColumnsState {
  const enabled = binding.file_id !== '' && binding.table_id !== '';
  const state = useBackendApi(
    async () => {
      const key = `${binding.file_id}\u0000${binding.table_id}`;
      const r = await endpoints.getQuality(projectId, binding.file_id, binding.table_id);
      return r.ok ? { ...r, data: { key, columns: r.data.report.columns.map((c) => c.name) } } : r;
    },
    [projectId, binding.file_id, binding.table_id],
    { enabled },
  );
  const key = `${binding.file_id}\u0000${binding.table_id}`;
  if (!enabled) return { columns: null, loading: false };
  const fresh = state.data?.key === key && !state.error ? state.data.columns : null;
  return { columns: fresh, loading: state.loading };
}

export function ColumnsHint({ state }: { state: TableColumnsState }) {
  if (state.loading) return <p className="text-xs text-fg-subtle">Loading columns…</p>;
  if (state.columns) return <p className="text-xs text-fg-subtle">Columns from the latest Data Studio analysis of this table.</p>;
  return (
    <p className="text-xs text-fg-subtle" data-testid="columns-unknown">
      Columns unknown (table not analysed in Data Studio): type column names. The backend checks them against the table when you save.
    </p>
  );
}

/** Multi-select of column names: checkboxes when columns are known, otherwise typed entries. */
export function ColumnMultiSelect({
  label,
  value,
  onChange,
  columns,
  max,
}: {
  label: string;
  value: readonly string[];
  onChange: (v: string[]) => void;
  columns: readonly string[] | null;
  max: number;
}) {
  const [text, setText] = useState('');
  const full = value.length >= max;
  const unknown = columns ? value.filter((v) => !columns.includes(v)) : [];
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="text-xs font-medium text-fg-muted">
        {label} <span className="font-normal text-fg-subtle">(max {max})</span>
      </legend>
      {columns && columns.length > 0 ? (
        <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-auto">
          {columns.map((c) => (
            <Checkbox
              key={c}
              label={c}
              checked={value.includes(c)}
              disabled={!value.includes(c) && full}
              onChange={(on) => onChange(on ? [...value, c] : value.filter((x) => x !== c))}
            />
          ))}
        </div>
      ) : (
        <div className="flex items-end gap-1.5">
          <div className="w-48">
            <Input
              label={`Add ${label.toLowerCase()}`}
              hideLabel
              placeholder="Column name"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && text.trim() && !full && !value.includes(text.trim())) {
                  e.preventDefault();
                  onChange([...value, text.trim()]);
                  setText('');
                }
              }}
            />
          </div>
          <Button
            size="sm"
            variant="secondary"
            icon={<Plus size={12} aria-hidden="true" />}
            disabled={!text.trim() || full || value.includes(text.trim())}
            onClick={() => {
              onChange([...value, text.trim()]);
              setText('');
            }}
          >
            Add
          </Button>
        </div>
      )}
      {(value.length > 0 && !columns) || unknown.length > 0 ? (
        <ul className="flex flex-wrap gap-1">
          {(columns ? unknown : value).map((v) => (
            <li key={v} className="inline-flex items-center gap-1 rounded border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[11px]">
              {v}
              {columns && <span className="text-warning">(not in table)</span>}
              <button type="button" aria-label={`Remove ${v}`} onClick={() => onChange(value.filter((x) => x !== v))} className="text-fg-muted hover:text-fg">
                <X size={11} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </fieldset>
  );
}
