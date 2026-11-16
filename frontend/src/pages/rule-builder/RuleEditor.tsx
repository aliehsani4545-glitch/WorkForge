import { Save, X } from 'lucide-react';
import { useCallback, useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type {
  AggregateFn,
  AggregateOp,
  AggregateRule,
  ConstraintKind,
  ErrorBody,
  ProjectFile,
  Rule,
  RuleKind,
  RuleTemplate,
  Severity,
  TableBinding,
} from '@/api/types';
import { RULE_BOUNDS } from '@/api/types';
import { Button, Checkbox, ErrorState, Input, Panel, Select, Switch, Textarea } from '@/components/ui';
import { FileTablePicker } from '@/pages/data-studio/FileTablePicker';
import { SEVERITIES } from '@/pages/data-studio/qualityModel';

import { ColumnMultiSelect, ColumnsHint, useTableColumns } from './columns';
import { ColumnInput, ConditionBuilder } from './ConditionBuilder';
import { AGGREGATES, AGGREGATE_OPS, defaultGroup } from './exprModel';
import { RULE_KINDS, buildPayload, defaultBody, draftFromRule, draftFromTemplate, emptyDraft, errorMessages, validateDraft, type RuleDraft } from './ruleModel';

export interface RuleEditorProps {
  projectId: string;
  files: readonly ProjectFile[];
  templates: readonly RuleTemplate[] | undefined;
  /** Rule being edited; null = create. */
  rule: Rule | null;
  onSaved: (rule: Rule) => void;
  onCancel: () => void;
}

export function RuleEditor({ projectId, files, templates, rule, onSaved, onCancel }: RuleEditorProps) {
  const ready = useBackendStatus().state === 'ready';
  const [draft, setDraft] = useState<RuleDraft>(() => (rule ? draftFromRule(rule) : emptyDraft({ file_id: files[0]?.id ?? '', table_id: '' })));
  const [templateId, setTemplateId] = useState('');
  const [saving, setSaving] = useState(false);
  const [showClientErrors, setShowClientErrors] = useState(false);
  const [serverError, setServerError] = useState<(ErrorBody & { status: number }) | null>(null);
  const cols = useTableColumns(projectId, draft.binding);
  const refBinding: TableBinding = draft.body.kind === 'reference' ? draft.body.reference : { file_id: '', table_id: '' };
  const refCols = useTableColumns(projectId, refBinding);

  const set = (p: Partial<RuleDraft>) => setDraft((d) => ({ ...d, ...p }));
  const setBody = (b: RuleDraft['body']) => setDraft((d) => ({ ...d, body: b }));
  const onBinding = useCallback((b: TableBinding) => setDraft((d) => ({ ...d, binding: b })), []);
  const onRefBinding = useCallback(
    (b: TableBinding) => setDraft((d) => (d.body.kind === 'reference' ? { ...d, body: { ...d.body, reference: b } } : d)),
    [],
  );

  const clientErrors = validateDraft(draft);
  const payload = buildPayload(draft);
  const serverMessages = serverError ? errorMessages(serverError) : [];

  const save = async () => {
    setShowClientErrors(true);
    setServerError(null);
    if (clientErrors.length > 0) return;
    setSaving(true);
    const r = rule ? await endpoints.updateRule(projectId, rule.id, payload) : await endpoints.createRule(projectId, payload);
    setSaving(false);
    if (r.ok) onSaved(r.data);
    else setServerError({ ...r.error, status: r.status });
  };

  const applyTemplate = (id: string) => {
    setTemplateId(id);
    const t = templates?.find((x) => x.template_id === id);
    if (t) {
      setDraft((d) => draftFromTemplate(t, d.binding));
      setServerError(null);
      setShowClientErrors(false);
    }
  };

  const kind = draft.body.kind;
  const body = draft.body;

  return (
    <Panel
      title={rule ? `Edit rule: ${rule.name}` : 'New rule'}
      subtitle={rule ? `Version ${rule.version} · saving creates version ${rule.version + 1}` : 'Rules are structured data; they are validated against the bound table and never executed as code.'}
      actions={
        <Button size="icon" variant="ghost" aria-label="Close editor" onClick={onCancel}>
          <X size={14} aria-hidden="true" />
        </Button>
      }
      data-testid="rule-editor"
    >
      <div className="flex flex-col gap-4">
        {!rule && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-72">
              <Select
                label="Start from template"
                value={templateId}
                onChange={applyTemplate}
                options={[{ value: '', label: templates ? 'Choose a template…' : 'Loading templates…' }, ...(templates ?? []).map((t) => ({ value: t.template_id, label: t.name }))]}
                disabled={!templates || templates.length === 0}
              />
            </div>
            {templateId && <p className="pb-1.5 text-xs text-fg-muted">{templates?.find((t) => t.template_id === templateId)?.description} Adjust the columns to your table.</p>}
          </div>
        )}

        <section className="grid gap-3 md:grid-cols-2" aria-label="Rule details">
          <Input label="Name" value={draft.name} maxLength={RULE_BOUNDS.name.max} onChange={(e) => set({ name: e.target.value })} />
          <Input label="Tags" hint="Comma-separated" value={draft.tags} onChange={(e) => set({ tags: e.target.value })} />
          <div className="md:col-span-2">
            <Textarea label="Description" rows={2} value={draft.description} maxLength={RULE_BOUNDS.description.max} onChange={(e) => set({ description: e.target.value })} />
          </div>
        </section>

        <section className="flex flex-col gap-1" aria-label="Binding">
          <h3 className="text-xs font-semibold tracking-wide text-fg uppercase">Applies to</h3>
          <FileTablePicker projectId={projectId} files={files} value={draft.binding} onChange={onBinding} autoSelect={!rule} />
          <ColumnsHint state={cols} />
        </section>

        <section className="flex flex-wrap items-start gap-3" aria-label="Constraint">
          <div className="w-36">
            <Select<ConstraintKind>
              label="Constraint"
              value={draft.constraint}
              onChange={(c) => set({ constraint: c })}
              options={[
                { value: 'hard', label: 'hard' },
                { value: 'soft', label: 'soft' },
              ]}
            />
          </div>
          <div className="w-28">
            <Input label="Priority" inputMode="numeric" hint="0–10000, lower first" value={draft.priority} onChange={(e) => set({ priority: e.target.value })} />
          </div>
          <div className="w-36">
            <Select<Severity> label="Severity" value={draft.severity} onChange={(s) => set({ severity: s })} options={SEVERITIES.map((s) => ({ value: s, label: s }))} />
          </div>
          {draft.constraint === 'soft' && (
            <div className="w-36">
              <Input label="Weight" inputMode="decimal" hint="Penalty per violation" value={draft.weight} onChange={(e) => set({ weight: e.target.value })} />
            </div>
          )}
          <div className="pt-6">
            <Switch label="Enabled" checked={draft.enabled} onChange={(v) => set({ enabled: v })} />
          </div>
        </section>

        <section className="flex flex-col gap-2" aria-label="Rule logic">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-40">
              <Select<RuleKind>
                label="Rule kind"
                value={kind}
                onChange={(k) => {
                  if (k !== kind) setDraft((d) => ({ ...d, body: defaultBody(k, cols.columns), aggregateValue: '0' }));
                }}
                options={RULE_KINDS.map((k) => ({ value: k.value, label: k.label }))}
              />
            </div>
            <p className="pb-1.5 text-xs text-fg-muted">{RULE_KINDS.find((k) => k.value === kind)?.help}</p>
          </div>

          {(body.kind === 'row' || body.kind === 'aggregate') && (
            <div className="flex flex-col gap-1.5">
              <Checkbox
                label={body.kind === 'row' ? 'Only check rows matching a precondition (when)' : 'Filter rows before grouping (when)'}
                checked={!!body.when}
                onChange={(on) => {
                  const next = { ...body };
                  if (on) next.when = defaultGroup(cols.columns);
                  else delete next.when;
                  setBody(next);
                }}
              />
              {body.when && <ConditionBuilder label="Precondition" value={body.when} columns={cols.columns} onChange={(w) => setBody({ ...body, when: w })} />}
            </div>
          )}

          {body.kind === 'row' && (
            <div className="flex flex-col gap-1.5">
              <h4 className="text-xs font-medium text-fg-muted">{body.when ? 'Then every such row must satisfy' : 'Every row must satisfy'}</h4>
              <ConditionBuilder label="Condition" value={body.condition} columns={cols.columns} onChange={(c) => setBody({ ...body, condition: c })} />
            </div>
          )}

          {body.kind === 'aggregate' && (
            <div className="flex flex-col gap-2">
              <ColumnMultiSelect label="Group by" value={body.group_by ?? []} columns={cols.columns} max={RULE_BOUNDS.groupBy.max} onChange={(g) => setBody({ ...body, group_by: g })} />
              <div className="flex flex-wrap items-start gap-2">
                <div className="w-36">
                  <Select<AggregateFn>
                    label="Aggregate"
                    value={body.aggregate}
                    onChange={(a) => {
                      const next: AggregateRule = { ...body, aggregate: a };
                      if (a === 'count') delete next.column;
                      else if (!next.column) next.column = cols.columns?.[0] ?? '';
                      setBody(next);
                    }}
                    options={AGGREGATES.map((a) => ({ value: a, label: a }))}
                  />
                </div>
                {body.aggregate !== 'count' && (
                  <div className="flex flex-col gap-1">
                    <span className="text-xs font-medium text-fg-muted">Of column</span>
                    <ColumnInput label="Aggregate column" value={body.column ?? ''} columns={cols.columns} onChange={(c) => setBody({ ...body, column: c })} />
                  </div>
                )}
                <div className="w-40">
                  <Select<AggregateOp> label="Must be" value={body.op} onChange={(op) => setBody({ ...body, op })} options={AGGREGATE_OPS} />
                </div>
                <div className="w-32">
                  <Input label="Value" inputMode="decimal" value={draft.aggregateValue} onChange={(e) => set({ aggregateValue: e.target.value })} />
                </div>
              </div>
            </div>
          )}

          {body.kind === 'unique' && (
            <div className="flex flex-col gap-2">
              <ColumnMultiSelect label="Columns" value={body.columns} columns={cols.columns} max={RULE_BOUNDS.uniqueColumns.max} onChange={(c) => setBody({ ...body, columns: c })} />
              <Checkbox label="Ignore rows with empty values" checked={body.ignore_nulls !== false} onChange={(v) => setBody({ ...body, ignore_nulls: v })} />
            </div>
          )}

          {body.kind === 'reference' && (
            <div className="flex flex-col gap-2">
              <ColumnMultiSelect label="Columns" value={body.columns} columns={cols.columns} max={RULE_BOUNDS.referenceColumns.max} onChange={(c) => setBody({ ...body, columns: c })} />
              <h4 className="text-xs font-medium text-fg-muted">Must exist in</h4>
              <FileTablePicker projectId={projectId} files={files} value={body.reference} onChange={onRefBinding} label="Reference" autoSelect={!rule} />
              <ColumnsHint state={refCols} />
              <ColumnMultiSelect
                label="Reference columns"
                value={body.reference_columns}
                columns={refCols.columns}
                max={RULE_BOUNDS.referenceColumns.max}
                onChange={(c) => setBody({ ...body, reference_columns: c })}
              />
              <p className="text-xs text-fg-subtle">Matched in order: the first column against the first reference column, and so on.</p>
            </div>
          )}
        </section>

        <details className="rounded-md border border-line bg-surface-2">
          <summary className="cursor-pointer px-3 py-1.5 text-xs font-medium text-fg-muted">JSON preview (exactly what is sent)</summary>
          <pre className="max-h-80 overflow-auto px-3 pb-2 font-mono text-[11px] text-fg" data-testid="rule-json" aria-label="Rule JSON preview">
            {JSON.stringify(payload, null, 2)}
          </pre>
        </details>

        {showClientErrors && clientErrors.length > 0 && (
          <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-2.5 text-xs text-fg">
            <p className="font-medium">Fix before saving:</p>
            <ul className="mt-1 list-disc pl-5" data-testid="client-errors">
              {clientErrors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          </div>
        )}
        {serverError && serverMessages.length > 0 && (
          <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-2.5 text-xs text-fg">
            <p className="font-medium">
              {serverError.message} <span className="font-mono text-danger">({serverError.code})</span>
            </p>
            <ul className="mt-1 list-disc pl-5" data-testid="rule-invalid-errors">
              {serverMessages.map((m, i) => (
                <li key={i}>{m}</li>
              ))}
            </ul>
          </div>
        )}
        {serverError && serverMessages.length === 0 && (
          <ErrorState compact title="Could not save the rule" code={serverError.code} message={serverError.message} status={serverError.status} />
        )}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
          <Button variant="primary" icon={<Save size={14} aria-hidden="true" />} onClick={() => void save()} loading={saving} disabled={!ready}>
            {rule ? 'Save changes' : 'Create rule'}
          </Button>
        </div>
      </div>
    </Panel>
  );
}
