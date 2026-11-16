import { useMemo, useState } from 'react';

import type { Finding, MethodDescriptor } from '@/api/types';
import { Button, Input, Select, Textarea } from '@/components/ui';

import { buildParameters, initialParamValues, schemaFields, type ParamField, type ParamValues } from './reviewModel';

function FieldInput({ field, value, error, onChange }: { field: ParamField; value: string; error?: string; onChange: (v: string) => void }) {
  const label = field.required ? `${field.name} (required)` : field.name;
  const defaultHint = field.defaultValue !== undefined ? `Default: ${JSON.stringify(field.defaultValue)}` : undefined;
  const hint = [field.description, defaultHint].filter(Boolean).join(' · ') || undefined;
  switch (field.kind) {
    case 'enum':
      return (
        <Select label={label} value={value} onChange={onChange} error={error} hint={hint} options={[{ value: '', label: '(not set)' }, ...(field.options ?? []).map((o) => ({ value: o, label: o }))]} />
      );
    case 'boolean':
      return (
        <Select
          label={label}
          value={value}
          onChange={onChange}
          error={error}
          hint={hint}
          options={[
            { value: '', label: '(not set)' },
            { value: 'true', label: 'true' },
            { value: 'false', label: 'false' },
          ]}
        />
      );
    case 'json':
      return <Textarea label={label} rows={2} value={value} onChange={(e) => onChange(e.target.value)} error={error} hint={hint ? `JSON value. ${hint}` : 'JSON value'} />;
    case 'string_list':
      return <Input label={label} value={value} onChange={(e) => onChange(e.target.value)} error={error} hint={hint ? `Comma-separated. ${hint}` : 'Comma-separated'} />;
    case 'number':
    case 'integer':
      return <Input label={label} type="number" step={field.kind === 'integer' ? 1 : 'any'} value={value} onChange={(e) => onChange(e.target.value)} error={error} hint={hint} />;
    default:
      return <Input label={label} value={value} onChange={(e) => onChange(e.target.value)} error={error} hint={hint} />;
  }
}

function MethodParams({ method, finding, disabled, onSubmit }: { method: MethodDescriptor; finding: Finding; disabled: boolean; onSubmit: (params: Record<string, unknown>) => void }) {
  const fields = useMemo(() => schemaFields(method.parameters_schema), [method]);
  const [values, setValues] = useState<ParamValues>(() =>
    initialParamValues(fields, finding.suggested_method === method.method_id ? finding.suggested_parameters : {}),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const submit = () => {
    const r = buildParameters(fields, values);
    setErrors(r.errors);
    if (Object.keys(r.errors).length === 0) onSubmit(r.parameters);
  };
  return (
    <form
      className="flex flex-col gap-2"
      aria-label={`Parameters for ${method.title}`}
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="text-xs text-fg-muted">{method.description}</p>
      {fields.length === 0 && <p className="text-xs text-fg-subtle">This method takes no parameters.</p>}
      <div className="grid gap-2 md:grid-cols-2">
        {fields.map((f) => (
          <FieldInput key={f.name} field={f} value={values[f.name] ?? ''} error={errors[f.name]} onChange={(v) => setValues((s) => ({ ...s, [f.name]: v }))} />
        ))}
      </div>
      <div>
        <Button type="submit" variant="primary" size="sm" disabled={disabled}>
          Verify with this method
        </Button>
      </div>
    </form>
  );
}

/** Choose a verification method and parameters; generates the form from the method's parameters_schema. */
export function AssignMethodForm({ methods, finding, disabled, onSubmit }: {
  methods: readonly MethodDescriptor[];
  finding: Finding;
  disabled: boolean;
  onSubmit: (methodId: string, params: Record<string, unknown>) => void;
}) {
  const available = methods.filter((m) => m.status === 'available');
  const planned = methods.length - available.length;
  const initial = available.some((m) => m.method_id === finding.suggested_method) ? finding.suggested_method! : '';
  const [methodId, setMethodId] = useState(initial);
  const method = available.find((m) => m.method_id === methodId);
  return (
    <div className="flex flex-col gap-2" data-testid="assign-method">
      <div className="max-w-md">
        <Select
          label="Verification method"
          value={methodId}
          onChange={setMethodId}
          hint={planned > 0 ? `${planned} planned method(s) are not available yet.` : undefined}
          options={[{ value: '', label: 'Choose a method…' }, ...available.map((m) => ({ value: m.method_id, label: `${m.title} (${m.method_id} v${m.version})` }))]}
        />
      </div>
      {method && <MethodParams key={method.method_id} method={method} finding={finding} disabled={disabled} onSubmit={(p) => onSubmit(method.method_id, p)} />}
    </div>
  );
}
