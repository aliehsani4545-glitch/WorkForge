/** Form controls for Simulation Lab editors: numbers, number lists and distributions (no raw JSON). */
import { useEffect, useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { simulationApi } from '@/api/simulationApi';
import type { Distribution, DistributionKind } from '@/api/simulationTypes';
import { Input, Select } from '@/components/ui';

import { DIST_OPTIONS, centreOf, defaultDistribution, parseNumberList } from './simModel';

/** A number field that keeps the typed text and reports a value only when it parses. */
export function NumField({ label, value, onChange, min, max, integer, nullable, hint, className }: {
  label: string;
  value: number | null | undefined;
  onChange: (v: number | null) => void;
  min?: number;
  max?: number;
  integer?: boolean;
  nullable?: boolean;
  hint?: string;
  className?: string;
}) {
  const shown = value === null || value === undefined ? '' : String(value);
  const [text, setText] = useState(shown);
  useEffect(() => {
    setText((t) => (Number(t) === value && t.trim() !== '' ? t : shown));
  }, [shown, value]);
  let error: string | null = null;
  const t = text.trim();
  if (t === '') error = nullable ? null : 'Required';
  else {
    const n = Number(t);
    if (!Number.isFinite(n)) error = 'Not a number';
    else if (integer && !Number.isInteger(n)) error = 'Whole number';
    else if (min !== undefined && n < min) error = `At least ${min}`;
    else if (max !== undefined && n > max) error = `At most ${max}`;
  }
  return (
    <div className={className}>
      <Input
        label={label}
        inputMode="decimal"
        value={text}
        error={error}
        hint={hint}
        onChange={(e) => {
          const next = e.target.value;
          setText(next);
          const s = next.trim();
          if (s === '' && nullable) onChange(null);
          const n = Number(s);
          if (s !== '' && Number.isFinite(n) && (!integer || Number.isInteger(n)) && (min === undefined || n >= min) && (max === undefined || n <= max)) onChange(n);
        }}
      />
    </div>
  );
}

export function NumListField({ label, value, onChange }: { label: string; value: number[]; onChange: (v: number[]) => void }) {
  const [text, setText] = useState(value.join(', '));
  const parsed = parseNumberList(text);
  return (
    <Input
      label={label}
      value={text}
      error={parsed ? null : 'Comma-separated numbers'}
      onChange={(e) => {
        setText(e.target.value);
        const p = parseNumberList(e.target.value);
        if (p) onChange(p);
      }}
    />
  );
}

function EmpiricalPicker({ projectId, dist, onChange, prefix }: {
  projectId: string;
  dist: Extract<Distribution, { kind: 'empirical' }>;
  onChange: (d: Distribution) => void;
  prefix: string;
}) {
  const files = useBackendApi(() => endpoints.listProjectFiles(projectId), [projectId]);
  const tables = useBackendApi(() => endpoints.listFileTables(projectId, dist.file_id), [projectId, dist.file_id], { enabled: dist.file_id !== '' });
  const columns = useBackendApi(() => simulationApi.numericColumns(projectId, dist.file_id, dist.table_id), [projectId, dist.file_id, dist.table_id], {
    enabled: dist.file_id !== '' && dist.table_id !== '',
  });
  const fileList = files.data ?? [];
  return (
    <>
      <Select
        label={`${prefix} file`}
        value={dist.file_id}
        onChange={(id) => onChange({ ...dist, file_id: id, table_id: '', column: '' })}
        options={[{ value: '', label: fileList.length ? 'Choose a file…' : 'No attached files' }, ...fileList.map((f) => ({ value: f.id, label: f.name }))]}
      />
      {dist.file_id && (
        <Select
          label={`${prefix} table`}
          value={dist.table_id}
          onChange={(t) => onChange({ ...dist, table_id: t, column: '' })}
          options={[{ value: '', label: tables.loading ? 'Loading…' : 'Choose a table…' }, ...(tables.data ?? []).map((t) => ({ value: t, label: t }))]}
          error={tables.error ? tables.error.message : null}
        />
      )}
      {dist.table_id && (
        <Select
          label={`${prefix} column`}
          value={dist.column}
          onChange={(c) => onChange({ ...dist, column: c })}
          options={[
            { value: '', label: columns.loading ? 'Loading…' : (columns.data?.length ?? 0) === 0 ? 'No numeric columns' : 'Choose a column…' },
            ...(columns.data ?? []).map((c) => ({ value: c.name, label: `${c.name} (${c.numeric_values} values, mean ${c.mean?.toPrecision(4) ?? 'n/a'})` })),
          ]}
          error={columns.error ? columns.error.message : null}
        />
      )}
    </>
  );
}

/** Kind selector plus the parameters of that distribution. */
export function DistributionEditor({ label, value, onChange, projectId, allowEmpirical = true }: {
  label: string;
  value: Distribution;
  onChange: (d: Distribution) => void;
  projectId?: string;
  allowEmpirical?: boolean;
}) {
  const options = DIST_OPTIONS.filter((o) => allowEmpirical || o.value !== 'empirical');
  const d = value;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      <Select<DistributionKind>
        label={`${label} distribution`}
        value={d.kind}
        options={options}
        onChange={(k) => onChange(defaultDistribution(k, centreOf(d)))}
      />
      {d.kind === 'fixed' && <NumField label={`${label} value`} value={d.value} onChange={(v) => onChange({ ...d, value: v ?? 0 })} />}
      {d.kind === 'uniform' && (
        <>
          <NumField label={`${label} min`} value={d.low} onChange={(v) => onChange({ ...d, low: v ?? 0 })} />
          <NumField label={`${label} max`} value={d.high} onChange={(v) => onChange({ ...d, high: v ?? 0 })} />
        </>
      )}
      {d.kind === 'triangular' && (
        <>
          <NumField label={`${label} min`} value={d.low} onChange={(v) => onChange({ ...d, low: v ?? 0 })} />
          <NumField label={`${label} most likely`} value={d.mode} onChange={(v) => onChange({ ...d, mode: v ?? 0 })} />
          <NumField label={`${label} max`} value={d.high} onChange={(v) => onChange({ ...d, high: v ?? 0 })} />
        </>
      )}
      {(d.kind === 'normal' || d.kind === 'lognormal') && (
        <>
          <NumField label={`${label} mean`} value={d.mean} onChange={(v) => onChange({ ...d, mean: v ?? 0 })} />
          <NumField label={`${label} sd`} value={d.sd} min={0} onChange={(v) => onChange({ ...d, sd: v ?? 0 })} />
        </>
      )}
      {d.kind === 'exponential' && <NumField label={`${label} mean`} value={d.mean} min={0} onChange={(v) => onChange({ ...d, mean: v ?? 0 })} />}
      {d.kind === 'discrete' && (
        <>
          <NumListField label={`${label} values`} value={d.values} onChange={(v) => onChange({ ...d, values: v })} />
          <NumListField label={`${label} weights`} value={d.weights} onChange={(w) => onChange({ ...d, weights: w })} />
        </>
      )}
      {d.kind === 'empirical' && projectId && <EmpiricalPicker projectId={projectId} dist={d} onChange={onChange} prefix={label} />}
    </div>
  );
}
