import { useLayoutEffect } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ProjectFile, TableRef } from '@/api/types';
import { ErrorState, Select, Spinner } from '@/components/ui';

export interface FileTablePickerProps {
  projectId: string;
  files: readonly ProjectFile[];
  value: TableRef;
  onChange: (ref: TableRef) => void;
  /** Prefix for the two field labels, e.g. "Baseline". */
  label?: string;
  disabled?: boolean;
  /** Select the first table when the current table id is not in the list (default true). */
  autoSelect?: boolean;
}

/** File select + table select (tables from GET /files/{fid}/tables). Auto-selects the first table unless disabled. */
export function FileTablePicker({ projectId, files, value, onChange, label, disabled, autoSelect = true }: FileTablePickerProps) {
  const tables = useBackendApi(
    async () => {
      const fileId = value.file_id;
      const r = await endpoints.listFileTables(projectId, fileId);
      return r.ok ? { ...r, data: { fileId, tables: r.data } } : r;
    },
    [projectId, value.file_id],
    { enabled: value.file_id !== '' },
  );
  // Only trust a list fetched for the currently selected file (stale data survives a file switch for one render).
  const list = value.file_id && tables.data?.fileId === value.file_id && !tables.error ? tables.data.tables : undefined;

  // A layout effect, not a passive one: a passive effect runs after paint with the `value` of the render it belongs
  // to, so a file the user picked in between was overwritten by {old file, first table} (found as an intermittent
  // e2e failure: Comparison Studio compared a file with itself). A layout effect runs before any further event.
  useLayoutEffect(() => {
    if (!autoSelect || !list || list.length === 0) return;
    if (!list.includes(value.table_id)) onChange({ file_id: value.file_id, table_id: list[0]! });
  }, [autoSelect, list, value.file_id, value.table_id, onChange]);

  const fileExists = files.some((f) => f.id === value.file_id);
  const fileOptions = files.map((f) => ({ value: f.id, label: f.name }));
  const tableOptions = (list ?? []).map((t) => ({ value: t, label: t }));
  const tableKnown = !!list && list.includes(value.table_id);
  const prefix = label ? `${label} ` : '';

  return (
    <div className="flex flex-wrap items-start gap-3">
      <div className="w-60">
        <Select
          label={`${prefix}file`.replace(/^./, (c) => c.toUpperCase())}
          value={fileExists ? value.file_id : ''}
          onChange={(fid) => onChange({ file_id: fid, table_id: '' })}
          options={fileExists ? fileOptions : [{ value: '', label: 'Choose a file…' }, ...fileOptions]}
          disabled={disabled}
        />
      </div>
      <div className="w-60">
        {value.file_id && !list && !tables.error ? (
          <div className="flex h-full flex-col gap-1">
            <span className="text-xs font-medium text-fg-muted">{`${prefix}table`.replace(/^./, (c) => c.toUpperCase())}</span>
            <Spinner label="Loading tables…" />
          </div>
        ) : (
          <Select
            label={`${prefix}table`.replace(/^./, (c) => c.toUpperCase())}
            value={tableKnown ? value.table_id : ''}
            onChange={(tid) => onChange({ file_id: value.file_id, table_id: tid })}
            options={tableKnown ? tableOptions : [{ value: '', label: list && list.length === 0 ? 'No tables' : value.table_id ? `${value.table_id} (not found)` : 'Choose a table…' }, ...tableOptions]}
            disabled={disabled || !list || list.length === 0}
          />
        )}
      </div>
      {tables.error && value.file_id && (
        <div className="w-full">
          <ErrorState compact title="Could not list tables" code={tables.error.code} message={tables.error.message} status={tables.errorStatus} onRetry={tables.refetch} />
        </div>
      )}
    </div>
  );
}
