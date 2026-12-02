/**
 * Form-based editor for an optimization model: variables, linear constraints (hard or soft with a penalty
 * weight) and objectives (sense, weight, priority). Everything stays structured data; nothing typed here is
 * ever evaluated. Large models built by templates are shown in part and stay editable through their template.
 */
import { Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';

import type { ConstraintDef, ObjectiveDef, OptimizationModel, Term, VariableDef } from '@/api/optimizationTypes';
import { Badge, Button, Input, Select, Tabs, Textarea } from '@/components/ui';

import { NAME_RE, expandedNames, newConstraint, newObjective, newVariable, optionalNumber, uniqueName } from './optimizationModel';

const SHOW = 60;
type Tab = 'variables' | 'constraints' | 'objectives';

function NumberField({ label, value, onChange, allowEmpty, hideLabel, step }: { label: string; value: number | null; onChange: (v: number | null) => void; allowEmpty?: boolean; hideLabel?: boolean; step?: string }) {
  const [text, setText] = useState(value === null ? '' : String(value));
  const parsed = optionalNumber(text);
  const invalid = text.trim() !== '' && parsed === null ? 'Not a number' : !allowEmpty && text.trim() === '' ? 'Required' : null;
  return (
    <Input label={label} hideLabel={hideLabel} value={text} inputMode="decimal" step={step} error={invalid} placeholder={allowEmpty ? '∞' : undefined}
      onChange={(e) => {
        setText(e.target.value);
        const n = optionalNumber(e.target.value);
        if (e.target.value.trim() === '' && allowEmpty) onChange(null);
        else if (n !== null) onChange(n);
      }} />
  );
}

function TermsEditor({ terms, names, onChange, owner }: { terms: Term[]; names: string[]; onChange: (t: Term[]) => void; owner: string }) {
  const options = names.slice(0, 500).map((n) => ({ value: n, label: n }));
  return (
    <div className="flex flex-col gap-1">
      {terms.slice(0, 12).map((t, i) => (
        <div key={i} className="flex items-end gap-1">
          <div className="w-20"><NumberField label={`Coefficient ${i + 1} of ${owner}`} hideLabel value={t.coef} onChange={(v) => onChange(terms.map((x, j) => (j === i ? { ...x, coef: v ?? 0 } : x)))} /></div>
          <span className="pb-1.5 text-xs text-fg-muted">×</span>
          <div className="min-w-0 flex-1">
            <Select label={`Variable ${i + 1} of ${owner}`} hideLabel value={t.var} options={options.some((o) => o.value === t.var) ? options : [{ value: t.var, label: t.var }, ...options]}
              onChange={(v) => onChange(terms.map((x, j) => (j === i ? { ...x, var: v } : x)))} />
          </div>
          <Button size="icon" variant="ghost" aria-label={`Remove term ${i + 1} of ${owner}`} disabled={terms.length <= 1} onClick={() => onChange(terms.filter((_x, j) => j !== i))}>
            <Trash2 size={12} aria-hidden="true" />
          </Button>
        </div>
      ))}
      {terms.length > 12 ? (
        <p className="text-[11px] text-fg-subtle">{terms.length - 12} more term(s) not shown.</p>
      ) : (
        <Button size="sm" variant="ghost" icon={<Plus size={12} aria-hidden="true" />} onClick={() => {
          const used = new Set(terms.map((t) => t.var));
          const next = names.find((n) => !used.has(n));
          if (next) onChange([...terms, { var: next, coef: 1 }]);
        }} disabled={terms.length >= names.length}>Add term</Button>
      )}
    </div>
  );
}

function VariablesTab({ model, onChange }: { model: OptimizationModel; onChange: (m: OptimizationModel) => void }) {
  const set = (i: number, v: VariableDef) => onChange({ ...model, variables: model.variables.map((x, j) => (j === i ? v : x)) });
  return (
    <div className="flex flex-col gap-2">
      {model.sets.length > 0 && (
        <p className="text-xs text-fg-muted">Index sets: {model.sets.map((s) => `${s.name} (${s.members.length})`).join(', ')}. Indexed families expand to names like x[a,b].</p>
      )}
      <table className="w-full text-xs" aria-label="Variables">
        <thead><tr className="text-left text-fg-subtle"><th className="py-1">Name</th><th>Kind</th><th>Lower</th><th>Upper</th><th>Indexed by</th><th /></tr></thead>
        <tbody>
          {model.variables.slice(0, SHOW).map((v, i) => (
            <tr key={i} className="align-top">
              <td className="py-1 pr-1"><Input label={`Name of variable ${i + 1}`} hideLabel value={v.name} error={NAME_RE.test(v.name) ? null : 'Letters, digits, _ . -'} onChange={(e) => set(i, { ...v, name: e.target.value })} /></td>
              <td className="pr-1"><Select label={`Kind of ${v.name}`} hideLabel value={v.kind} options={[{ value: 'continuous', label: 'continuous' }, { value: 'integer', label: 'integer' }, { value: 'binary', label: 'binary' }]}
                onChange={(k) => set(i, { ...v, kind: k, ...(k === 'binary' ? { lower: 0, upper: 1 } : {}) })} /></td>
              <td className="w-24 pr-1"><NumberField key={`${v.kind}-lo`} label={`Lower bound of ${v.name}`} hideLabel allowEmpty value={v.lower} onChange={(n) => set(i, { ...v, lower: n })} /></td>
              <td className="w-24 pr-1"><NumberField key={`${v.kind}-hi`} label={`Upper bound of ${v.name}`} hideLabel allowEmpty value={v.upper} onChange={(n) => set(i, { ...v, upper: n })} /></td>
              <td className="pr-1 text-fg-muted">{v.index_sets.join(' × ') || '—'}</td>
              <td><Button size="icon" variant="ghost" aria-label={`Remove variable ${v.name}`} disabled={model.variables.length <= 1} onClick={() => onChange({ ...model, variables: model.variables.filter((_x, j) => j !== i) })}><Trash2 size={12} aria-hidden="true" /></Button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {model.variables.length > SHOW && <p className="text-[11px] text-fg-subtle">{model.variables.length - SHOW} more variable definitions not shown.</p>}
      <div><Button size="sm" variant="secondary" icon={<Plus size={12} aria-hidden="true" />} onClick={() => onChange({ ...model, variables: [...model.variables, newVariable(uniqueName('x', model.variables.map((v) => v.name)))] })}>Add variable</Button></div>
    </div>
  );
}

function ConstraintsTab({ model, names, onChange }: { model: OptimizationModel; names: string[]; onChange: (m: OptimizationModel) => void }) {
  const set = (i: number, c: ConstraintDef) => onChange({ ...model, constraints: model.constraints.map((x, j) => (j === i ? c : x)) });
  return (
    <div className="flex flex-col gap-2">
      {model.constraints.length === 0 && <p className="text-xs text-fg-muted">No constraints yet.</p>}
      {model.constraints.slice(0, SHOW).map((c, i) => (
        <div key={i} className="grid gap-2 rounded-md border border-line p-2 md:grid-cols-[160px_1fr_90px_100px_190px_auto]" aria-label={`Constraint ${c.name}`} role="group">
          <Input label="Name" value={c.name} error={/^[A-Za-z_][A-Za-z0-9_.\-]{0,39}(\[[A-Za-z0-9_.\-]{1,30}(,[A-Za-z0-9_.\-]{1,30})?\])?$/.test(c.name) ? null : 'Invalid name'} onChange={(e) => set(i, { ...c, name: e.target.value })} />
          <div><span className="text-xs font-medium text-fg-muted">Terms</span><TermsEditor terms={c.terms} names={names} owner={c.name} onChange={(t) => set(i, { ...c, terms: t })} /></div>
          <Select label="Sense" value={c.sense} options={[{ value: 'le', label: '≤' }, { value: 'ge', label: '≥' }, { value: 'eq', label: '=' }]} onChange={(s) => set(i, { ...c, sense: s })} />
          <NumberField label="Right-hand side" value={c.rhs} onChange={(n) => set(i, { ...c, rhs: n ?? 0 })} />
          <div className="flex flex-col gap-1">
            <Select label="Type" value={c.kind} options={[{ value: 'hard', label: 'hard (must hold)' }, { value: 'soft', label: 'soft (penalised)' }]} onChange={(k) => set(i, { ...c, kind: k })} />
            {c.kind === 'soft' && (
              <>
                <NumberField label="Penalty weight" value={c.weight} onChange={(n) => set(i, { ...c, weight: Math.max(0, n ?? 0) })} />
                <Select label="Penalty" value={c.penalty} options={[{ value: 'per_unit', label: 'per unit of violation' }, { value: 'per_violation', label: 'once if violated' }]} onChange={(p) => set(i, { ...c, penalty: p })} />
              </>
            )}
          </div>
          <Button size="icon" variant="ghost" aria-label={`Remove constraint ${c.name}`} onClick={() => onChange({ ...model, constraints: model.constraints.filter((_x, j) => j !== i) })}><Trash2 size={12} aria-hidden="true" /></Button>
        </div>
      ))}
      {model.constraints.length > SHOW && <p className="text-[11px] text-fg-subtle">{model.constraints.length - SHOW} more constraints not shown (built by a template; they are solved as defined).</p>}
      <div><Button size="sm" variant="secondary" icon={<Plus size={12} aria-hidden="true" />} disabled={names.length === 0} onClick={() => onChange({ ...model, constraints: [...model.constraints, newConstraint(uniqueName('c', model.constraints.map((c) => c.name)), names[0]!)] })}>Add constraint</Button></div>
      {model.all_different.length > 0 && <p className="text-xs text-fg-muted">All-different: {model.all_different.map((a) => `${a.name} (${a.vars.join(', ')})`).join('; ')}</p>}
    </div>
  );
}

function ObjectivesTab({ model, names, onChange }: { model: OptimizationModel; names: string[]; onChange: (m: OptimizationModel) => void }) {
  const set = (i: number, o: ObjectiveDef) => onChange({ ...model, objectives: model.objectives.map((x, j) => (j === i ? o : x)) });
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-56"><Select label="Several objectives" value={model.multi_objective} options={[{ value: 'weighted_sum', label: 'Weighted sum' }, { value: 'lexicographic', label: 'Lexicographic (by priority)' }]} onChange={(v) => onChange({ ...model, multi_objective: v, penalty_priority: v === 'lexicographic' ? model.penalty_priority : null })} /></div>
        {model.multi_objective === 'lexicographic' && <div className="w-48"><NumberField label="Level tolerance (relative)" value={model.lexicographic_tolerance} onChange={(n) => onChange({ ...model, lexicographic_tolerance: Math.min(1, Math.max(0, n ?? 0)) })} /></div>}
      </div>
      {model.objectives.length === 0 && <p className="text-xs text-fg-muted">No objective: the solver looks for any feasible assignment (constraint satisfaction){model.constraints.some((c) => c.kind === 'soft') ? ' and minimises soft-constraint penalties' : ''}.</p>}
      {model.objectives.map((o, i) => (
        <div key={i} className="grid gap-2 rounded-md border border-line p-2 md:grid-cols-[150px_130px_1fr_90px_90px_auto]" role="group" aria-label={`Objective ${o.name}`}>
          <Input label="Name" value={o.name} error={NAME_RE.test(o.name) ? null : 'Invalid name'} onChange={(e) => set(i, { ...o, name: e.target.value })} />
          <Select label="Sense" value={o.sense} options={[{ value: 'minimize', label: 'minimise' }, { value: 'maximize', label: 'maximise' }]} onChange={(s) => set(i, { ...o, sense: s })} />
          <div><span className="text-xs font-medium text-fg-muted">Terms</span><TermsEditor terms={o.terms} names={names} owner={o.name} onChange={(t) => set(i, { ...o, terms: t })} /></div>
          <NumberField label="Weight" value={o.weight} onChange={(n) => set(i, { ...o, weight: n && n > 0 ? n : 1 })} />
          <NumberField label="Priority" value={o.priority} onChange={(n) => set(i, { ...o, priority: Math.max(0, Math.round(n ?? 0)) })} />
          <Button size="icon" variant="ghost" aria-label={`Remove objective ${o.name}`} onClick={() => onChange({ ...model, objectives: model.objectives.filter((_x, j) => j !== i) })}><Trash2 size={12} aria-hidden="true" /></Button>
        </div>
      ))}
      <div><Button size="sm" variant="secondary" icon={<Plus size={12} aria-hidden="true" />} disabled={names.length === 0} onClick={() => onChange({ ...model, objectives: [...model.objectives, newObjective(uniqueName('obj', model.objectives.map((o) => o.name)), names[0]!)] })}>Add objective</Button></div>
    </div>
  );
}

export function ModelEditor({ model, onChange }: { model: OptimizationModel; onChange: (m: OptimizationModel) => void }) {
  const [tab, setTab] = useState<Tab>('variables');
  const names = expandedNames(model);
  const soft = model.constraints.filter((c) => c.kind === 'soft').length;
  return (
    <div className="flex flex-col gap-2" data-testid="model-editor">
      <div className="grid gap-2 md:grid-cols-[1fr_2fr]">
        <Input label="Model name" value={model.name} onChange={(e) => onChange({ ...model, name: e.target.value })} />
        <Textarea label="Description" rows={1} value={model.description} onChange={(e) => onChange({ ...model, description: e.target.value })} />
      </div>
      <Tabs label="Model parts" value={tab} onChange={setTab} items={[
        { value: 'variables', label: <>Variables <Badge>{names.length}</Badge></> },
        { value: 'constraints', label: <>Constraints <Badge>{model.constraints.length}</Badge>{soft > 0 && <Badge tone="warning">{soft} soft</Badge>}</> },
        { value: 'objectives', label: <>Objectives <Badge>{model.objectives.length}</Badge></> },
      ]}>
        {tab === 'variables' && <VariablesTab model={model} onChange={onChange} />}
        {tab === 'constraints' && <ConstraintsTab model={model} names={names} onChange={onChange} />}
        {tab === 'objectives' && <ObjectivesTab model={model} names={names} onChange={onChange} />}
      </Tabs>
    </div>
  );
}
