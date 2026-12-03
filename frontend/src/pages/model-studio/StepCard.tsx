import { ArrowDown, ArrowUp, Braces, Plus, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';

import type { Binding, OperationInfo, ValidationIssue, WorkflowParameter, WorkflowStep } from '@/api/modelStudioTypes';
import { Badge, Button } from '@/components/ui';

import { SchemaForm } from './SchemaForm';
import { bindingLabel, type Schema } from './workflowModel';

const CONTROL = 'rounded-md border border-line-strong bg-surface px-2 text-[13px] text-fg h-8';

function BindingRow({
  binding,
  earlier,
  operations,
  parameters,
  onChange,
  onRemove,
}: {
  binding: Binding;
  earlier: readonly WorkflowStep[];
  operations: Record<string, OperationInfo>;
  parameters: readonly WorkflowParameter[];
  onChange: (b: Binding) => void;
  onRemove: () => void;
}) {
  const sourceStep = binding.source !== 'parameter' ? earlier.find((s) => s.id === binding.step) : undefined;
  const outputs = sourceStep ? (operations[sourceStep.operation]?.outputs ?? []) : [];
  const setSource = (source: Binding['source']) => {
    const first = earlier[earlier.length - 1]?.id ?? '';
    if (source === 'parameter') onChange({ source, target: binding.target, parameter: parameters[0]?.name ?? '' });
    else if (source === 'step_output') onChange({ source, target: binding.target, step: first, output: '' });
    else onChange({ source, target: binding.target, step: first, metric_key: '' });
  };
  return (
    <li className="flex flex-wrap items-center gap-2 text-xs" data-testid="binding-row">
      <code className="rounded bg-surface-2 px-1.5 py-0.5 text-fg">{binding.target}</code>
      <span className="text-fg-subtle">←</span>
      <select aria-label={`Source of ${binding.target}`} className={CONTROL} value={binding.source} onChange={(e) => setSource(e.target.value as Binding['source'])}>
        <option value="parameter">Workflow parameter</option>
        <option value="step_output" disabled={earlier.length === 0}>
          Output of an earlier step
        </option>
        <option value="step_metric" disabled={earlier.length === 0}>
          Metric of an earlier step
        </option>
      </select>
      {binding.source === 'parameter' ? (
        <select aria-label={`Parameter for ${binding.target}`} className={CONTROL} value={binding.parameter} onChange={(e) => onChange({ ...binding, parameter: e.target.value })}>
          <option value="">Choose a parameter…</option>
          {parameters.map((p) => (
            <option key={p.name} value={p.name}>
              {p.label || p.name} ({p.type})
            </option>
          ))}
        </select>
      ) : (
        <>
          <select aria-label={`Step for ${binding.target}`} className={CONTROL} value={binding.step} onChange={(e) => onChange({ ...binding, step: e.target.value })}>
            <option value="">Choose a step…</option>
            {earlier.map((s) => (
              <option key={s.id} value={s.id}>
                {s.id} · {s.title || s.operation}
              </option>
            ))}
          </select>
          {binding.source === 'step_output' ? (
            <select aria-label={`Output for ${binding.target}`} className={CONTROL} value={binding.output} onChange={(e) => onChange({ ...binding, output: e.target.value })}>
              <option value="">Choose an output…</option>
              {outputs.map((o) => (
                <option key={o.name} value={o.name} title={o.description}>
                  {o.name}
                </option>
              ))}
            </select>
          ) : (
            <input
              aria-label={`Metric key for ${binding.target}`}
              className={CONTROL}
              placeholder="e.g. ${column}.mean"
              value={binding.metric_key}
              onChange={(e) => onChange({ ...binding, metric_key: e.target.value })}
            />
          )}
        </>
      )}
      <Button size="sm" variant="ghost" icon={<Trash2 size={11} aria-hidden="true" />} aria-label={`Remove binding ${binding.target}`} onClick={onRemove} />
    </li>
  );
}

export interface StepCardProps {
  step: WorkflowStep;
  index: number;
  count: number;
  earlier: readonly WorkflowStep[];
  operations: Record<string, OperationInfo>;
  parameters: readonly WorkflowParameter[];
  issues: readonly ValidationIssue[];
  orderProblem?: string[];
  onChange: (step: WorkflowStep) => void;
  onMove: (delta: -1 | 1) => void;
  onRemove: () => void;
}

export function StepCard({ step, index, count, earlier, operations, parameters, issues, orderProblem, onChange, onMove, onRemove }: StepCardProps) {
  const op = operations[step.operation];
  const bindings = step.bindings ?? [];
  const [json, setJson] = useState(false);
  const [jsonDraft, setJsonDraft] = useState('');
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [customTarget, setCustomTarget] = useState('');
  const titleId = useId();
  const bound = Object.fromEntries(bindings.map((b) => [b.target, bindingLabel(b)]));
  const errors = Object.fromEntries(issues.filter((i) => i.field).map((i) => [i.field as string, i.message]));
  const setBindings = (next: Binding[]) => onChange({ ...step, bindings: next });
  const addBinding = (target: string) => {
    if (!target || bindings.some((b) => b.target === target)) return;
    setBindings([...bindings, { source: 'parameter', target, parameter: parameters[0]?.name ?? '' }]);
  };

  return (
    <article className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-3" aria-label={`Step ${index + 1}: ${step.title || step.id}`} data-testid="step-card">
      <header className="flex flex-wrap items-end gap-2">
        <Badge tone="accent">Step {index + 1}</Badge>
        <code className="text-xs text-fg-subtle">{step.id}</code>
        <div className="flex min-w-48 flex-1 flex-col gap-0.5">
          <label htmlFor={titleId} className="text-xs font-medium text-fg-muted">
            Step title
          </label>
          <input id={titleId} className={CONTROL} value={step.title ?? ''} onChange={(e) => onChange({ ...step, title: e.target.value })} />
        </div>
        <div className="flex flex-col gap-0.5">
          <label className="text-xs font-medium text-fg-muted" htmlFor={`${titleId}-op`}>
            Operation
          </label>
          <select
            id={`${titleId}-op`}
            className={CONTROL}
            value={step.operation}
            onChange={(e) => {
              const next = operations[e.target.value];
              if (next) onChange({ ...step, operation: next.id, title: next.label, params: structuredClone(next.default_params), bindings: [] });
            }}
          >
            {!op && <option value={step.operation}>{step.operation} (unknown)</option>}
            {Object.values(operations).map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex gap-1">
          <Button size="sm" variant="ghost" icon={<ArrowUp size={12} aria-hidden="true" />} aria-label={`Move step ${index + 1} up`} disabled={index === 0} onClick={() => onMove(-1)} />
          <Button size="sm" variant="ghost" icon={<ArrowDown size={12} aria-hidden="true" />} aria-label={`Move step ${index + 1} down`} disabled={index === count - 1} onClick={() => onMove(1)} />
          <Button size="sm" variant="ghost" icon={<Trash2 size={12} aria-hidden="true" />} aria-label={`Remove step ${index + 1}`} onClick={onRemove} />
        </div>
      </header>
      {op && <p className="text-xs text-fg-muted">{op.description}</p>}
      {orderProblem && orderProblem.length > 0 && (
        <p className="text-xs text-danger" role="alert">
          Uses step(s) {orderProblem.join(', ')}, which do not come before this step. Move it down or change the binding.
        </p>
      )}
      {issues.length > 0 && (
        <ul className="flex flex-col gap-0.5 rounded-md border border-danger bg-danger-soft p-2 text-xs text-danger" aria-label={`Issues of step ${step.id}`}>
          {issues.map((i, n) => (
            <li key={n}>
              {i.field ? <code>{i.field}</code> : 'Request'}: {i.message}
            </li>
          ))}
        </ul>
      )}
      {op && (
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold text-fg">Parameters</h4>
            <Button
              size="sm"
              variant="ghost"
              icon={<Braces size={11} aria-hidden="true" />}
              onClick={() => {
                setJsonDraft(JSON.stringify(step.params ?? {}, null, 2));
                setJsonError(null);
                setJson((j) => !j);
              }}
            >
              {json ? 'Back to the form' : 'Edit as JSON'}
            </Button>
          </div>
          {json ? (
            <div className="flex flex-col gap-1">
              <textarea aria-label={`Parameters of step ${step.id} as JSON`} className="rounded-md border border-line-strong bg-surface p-2 font-mono text-xs" rows={12} value={jsonDraft} onChange={(e) => setJsonDraft(e.target.value)} />
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  onClick={() => {
                    try {
                      const parsed = JSON.parse(jsonDraft) as unknown;
                      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('not an object');
                      onChange({ ...step, params: parsed as Record<string, unknown> });
                      setJsonError(null);
                      setJson(false);
                    } catch {
                      setJsonError('The parameters must be a JSON object.');
                    }
                  }}
                >
                  Apply JSON
                </Button>
                {jsonError && <span className="text-xs text-danger">{jsonError}</span>}
              </div>
            </div>
          ) : (
            <SchemaForm
              schema={op.params_schema as Schema}
              value={step.params ?? {}}
              onChange={(params) => onChange({ ...step, params })}
              bound={bound}
              errors={errors}
              onBind={addBinding}
              onUnbind={(path) => setBindings(bindings.filter((b) => b.target !== path))}
            />
          )}
        </div>
      )}
      <section className="flex flex-col gap-1.5" aria-label={`Bindings of step ${step.id}`}>
        <h4 className="text-xs font-semibold text-fg">Bindings</h4>
        {bindings.length === 0 ? (
          <p className="text-xs text-fg-subtle">No bindings: every value is fixed. Use “Bind” on a field to take it from a workflow parameter or an earlier step.</p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {bindings.map((b, i) => (
              <BindingRow
                key={b.target}
                binding={b}
                earlier={earlier}
                operations={operations}
                parameters={parameters}
                onChange={(nb) => setBindings(bindings.map((x, j) => (j === i ? nb : x)))}
                onRemove={() => setBindings(bindings.filter((_, j) => j !== i))}
              />
            ))}
          </ul>
        )}
        <div className="flex items-center gap-2">
          <input aria-label={`Field path to bind in step ${step.id}`} className={CONTROL} placeholder="field path, e.g. definition.settings.seed" value={customTarget} onChange={(e) => setCustomTarget(e.target.value)} />
          <Button
            size="sm"
            variant="ghost"
            icon={<Plus size={11} aria-hidden="true" />}
            disabled={!/^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$/.test(customTarget)}
            onClick={() => {
              addBinding(customTarget);
              setCustomTarget('');
            }}
          >
            Bind path
          </Button>
        </div>
      </section>
      {earlier.length > 0 && (
        <fieldset className="flex flex-wrap items-center gap-3 text-xs text-fg-muted">
          <legend className="mb-1 text-xs font-semibold text-fg">Run after (besides bindings)</legend>
          {earlier.map((s) => (
            <label key={s.id} className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={(step.after ?? []).includes(s.id)}
                onChange={(e) => onChange({ ...step, after: e.target.checked ? [...(step.after ?? []), s.id] : (step.after ?? []).filter((x) => x !== s.id) })}
              />
              {s.id}
            </label>
          ))}
        </fieldset>
      )}
    </article>
  );
}
