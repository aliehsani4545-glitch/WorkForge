import { CheckCircle2, Plus, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { modelStudioApi } from '@/api/modelStudioApi';
import type { OperationInfo, ParameterType, ValidationIssue, Workflow, WorkflowBody, WorkflowParameter } from '@/api/modelStudioTypes';
import { Button, ErrorState, Input, Panel, Textarea } from '@/components/ui';

import { StepCard } from './StepCard';
import { issuesFor, moveStep, newStep, orderProblems, PARAMETER_TYPES, parseParameterInput } from './workflowModel';

const CONTROL = 'rounded-md border border-line-strong bg-surface px-2 text-[13px] text-fg h-8';

function defaultText(p: WorkflowParameter): string {
  if (p.default === null || p.default === undefined) return '';
  return Array.isArray(p.default) ? p.default.join(', ') : String(p.default);
}

function ParametersEditor({ parameters, onChange }: { parameters: WorkflowParameter[]; onChange: (p: WorkflowParameter[]) => void }) {
  const set = (i: number, patch: Partial<WorkflowParameter>) => onChange(parameters.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  return (
    <section className="flex flex-col gap-2" aria-label="Workflow parameters">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold text-fg">Parameters</h3>
        <Button
          size="sm"
          variant="ghost"
          icon={<Plus size={11} aria-hidden="true" />}
          onClick={() => {
            let n = parameters.length + 1;
            while (parameters.some((p) => p.name === `param${n}`)) n++;
            onChange([...parameters, { name: `param${n}`, label: '', type: 'string', default: null, description: '' }]);
          }}
        >
          Add parameter
        </Button>
      </div>
      {parameters.length === 0 ? (
        <p className="text-xs text-fg-subtle">No parameters. Add one (for example the data file) to re-run the workflow on other inputs.</p>
      ) : (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-fg-subtle">
              <th className="py-1 font-medium">Name</th>
              <th className="py-1 font-medium">Label</th>
              <th className="py-1 font-medium">Type</th>
              <th className="py-1 font-medium">Default (empty = required)</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {parameters.map((p, i) => (
              <tr key={i}>
                <td className="pr-2 py-0.5">
                  <input aria-label={`Name of parameter ${i + 1}`} className={`${CONTROL} w-32`} value={p.name} onChange={(e) => set(i, { name: e.target.value })} />
                </td>
                <td className="pr-2">
                  <input aria-label={`Label of parameter ${i + 1}`} className={`${CONTROL} w-40`} value={p.label ?? ''} onChange={(e) => set(i, { label: e.target.value })} />
                </td>
                <td className="pr-2">
                  <select aria-label={`Type of parameter ${i + 1}`} className={CONTROL} value={p.type} onChange={(e) => set(i, { type: e.target.value as ParameterType, default: null })}>
                    {PARAMETER_TYPES.map((t) => (
                      <option key={t.value} value={t.value}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="pr-2">
                  {p.type === 'boolean' ? (
                    <select aria-label={`Default of parameter ${i + 1}`} className={CONTROL} value={p.default === null || p.default === undefined ? '' : String(p.default)} onChange={(e) => set(i, { default: e.target.value === '' ? null : e.target.value === 'true' })}>
                      <option value="">(required)</option>
                      <option value="true">yes</option>
                      <option value="false">no</option>
                    </select>
                  ) : (
                    <input
                      aria-label={`Default of parameter ${i + 1}`}
                      className={`${CONTROL} w-40`}
                      defaultValue={defaultText(p)}
                      key={`${p.type}:${defaultText(p)}`}
                      onBlur={(e) => set(i, { default: parseParameterInput(p.type, e.target.value) ?? null })}
                    />
                  )}
                </td>
                <td>
                  <Button size="sm" variant="ghost" icon={<Trash2 size={11} aria-hidden="true" />} aria-label={`Remove parameter ${p.name}`} onClick={() => onChange(parameters.filter((_, j) => j !== i))} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export interface WorkflowEditorProps {
  projectId: string;
  workflow: Workflow | null;
  initial: WorkflowBody;
  operations: OperationInfo[];
  onSaved: (w: Workflow) => void;
  onDeleted?: () => void;
}

function bodyOf(d: WorkflowBody): WorkflowBody {
  return { name: d.name, description: d.description ?? '', parameters: d.parameters ?? [], steps: d.steps };
}

export function WorkflowEditor({ projectId, workflow, initial, operations, onSaved, onDeleted }: WorkflowEditorProps) {
  const ready = useBackendStatus().state === 'ready';
  const [draft, setDraft] = useState<WorkflowBody>(() => bodyOf(initial));
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [notes, setNotes] = useState<ValidationIssue[]>([]);
  const [validated, setValidated] = useState<boolean | null>(null);
  const [busy, setBusy] = useState<'validate' | 'save' | 'delete' | null>(null);
  const [error, setError] = useState<{ code: string; message: string; status: number } | null>(null);
  const [addOp, setAddOp] = useState(operations[0]?.id ?? '');
  const ops = Object.fromEntries(operations.map((o) => [o.id, o]));
  const order = orderProblems(draft.steps);
  const params = draft.parameters ?? [];

  const edit = (d: WorkflowBody) => {
    setDraft(d);
    setValidated(null);
  };

  const validate = async () => {
    setBusy('validate');
    setError(null);
    const r = await modelStudioApi.validate(projectId, draft);
    setBusy(null);
    if (!r.ok) {
      setError({ code: r.error.code, message: r.error.message, status: r.status });
      return;
    }
    setIssues(r.data.issues);
    setNotes(r.data.notes);
    setValidated(r.data.valid);
  };

  const save = async () => {
    setBusy('save');
    setError(null);
    const r = workflow ? await modelStudioApi.update(projectId, workflow.id, draft, workflow.version) : await modelStudioApi.create(projectId, draft);
    setBusy(null);
    if (!r.ok) {
      const details = r.error.details as { issues?: ValidationIssue[] } | undefined;
      if (r.error.code === 'workflow_invalid' && details?.issues) {
        setIssues(details.issues);
        setValidated(false);
      }
      setError({ code: r.error.code, message: r.error.message, status: r.status });
      return;
    }
    setIssues([]);
    setValidated(true);
    onSaved(r.data);
  };

  const remove = async () => {
    if (!workflow) return;
    setBusy('delete');
    const r = await modelStudioApi.remove(projectId, workflow.id);
    setBusy(null);
    if (!r.ok) setError({ code: r.error.code, message: r.error.message, status: r.status });
    else onDeleted?.();
  };

  const workflowIssues = issuesFor(issues, null);
  return (
    <Panel
      title={workflow ? `Edit workflow · version ${workflow.version}` : 'New workflow'}
      subtitle={workflow?.template_id ? `Created from template ${workflow.template_id}` : 'Steps run in order; a step can use the outputs of the steps before it'}
      data-testid="workflow-editor"
    >
      <div className="flex flex-col gap-4">
        <div className="grid gap-2 md:grid-cols-2">
          <Input label="Name" value={draft.name} onChange={(e) => edit({ ...draft, name: e.target.value })} />
          <Textarea label="Description" rows={2} value={draft.description ?? ''} onChange={(e) => edit({ ...draft, description: e.target.value })} />
        </div>
        <ParametersEditor parameters={params} onChange={(p) => edit({ ...draft, parameters: p })} />
        <section className="flex flex-col gap-3" aria-label="Steps">
          <h3 className="text-xs font-semibold text-fg">Steps</h3>
          {draft.steps.length === 0 && <p className="text-xs text-fg-subtle">No steps yet. Add the first step below.</p>}
          {draft.steps.map((s, i) => (
            <StepCard
              key={`${i}:${s.id}`}
              step={s}
              index={i}
              count={draft.steps.length}
              earlier={draft.steps.slice(0, i)}
              operations={ops}
              parameters={params}
              issues={issuesFor(issues, s.id)}
              orderProblem={order[s.id]}
              onChange={(ns) => edit({ ...draft, steps: draft.steps.map((x, j) => (j === i ? ns : x)) })}
              onMove={(d) => edit({ ...draft, steps: moveStep(draft.steps, i, d) })}
              onRemove={() => edit({ ...draft, steps: draft.steps.filter((_, j) => j !== i) })}
            />
          ))}
          <div className="flex flex-wrap items-end gap-2">
            <div className="flex flex-col gap-0.5">
              <label htmlFor="ms-add-op" className="text-xs font-medium text-fg-muted">
                New step operation
              </label>
              <select id="ms-add-op" className={CONTROL} value={addOp} onChange={(e) => setAddOp(e.target.value)}>
                {operations.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
            <Button size="sm" icon={<Plus size={12} aria-hidden="true" />} disabled={!ops[addOp]} onClick={() => edit({ ...draft, steps: [...draft.steps, newStep(draft.steps, ops[addOp])] })}>
              Add step
            </Button>
          </div>
        </section>
        {workflowIssues.length > 0 && (
          <ul className="rounded-md border border-danger bg-danger-soft p-2 text-xs text-danger" aria-label="Workflow issues">
            {workflowIssues.map((i, n) => (
              <li key={n}>{i.message}</li>
            ))}
          </ul>
        )}
        {validated === true && (
          <div className="flex flex-col gap-1 rounded-md border border-line bg-surface-2 p-2 text-xs" data-testid="validation-ok">
            <p className="flex items-center gap-1 font-medium text-success">
              <CheckCircle2 size={13} aria-hidden="true" /> The workflow is valid.
            </p>
            {notes.length > 0 && (
              <ul className="list-disc pl-5 text-fg-muted">
                {notes.map((n, i) => (
                  <li key={i}>
                    {n.step_id ? `${n.step_id}: ` : ''}
                    {n.message}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {validated === false && issues.length > 0 && (
          <p className="text-xs text-danger" role="alert" data-testid="validation-failed">
            {issues.length} issue(s) to fix: see the steps marked above.
          </p>
        )}
        {error && <ErrorState compact title="The workflow could not be processed" code={error.code} message={error.message} status={error.status} />}
        <div className="flex flex-wrap gap-2">
          <Button icon={<ShieldCheck size={14} aria-hidden="true" />} onClick={() => void validate()} loading={busy === 'validate'} disabled={!ready || draft.steps.length === 0}>
            Validate
          </Button>
          <Button variant="primary" icon={<Save size={14} aria-hidden="true" />} onClick={() => void save()} loading={busy === 'save'} disabled={!ready || draft.steps.length === 0 || !draft.name.trim()}>
            Save workflow
          </Button>
          {workflow && onDeleted && (
            <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} onClick={() => void remove()} loading={busy === 'delete'} disabled={!ready}>
              Delete workflow
            </Button>
          )}
        </div>
      </div>
    </Panel>
  );
}
