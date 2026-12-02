/** Form-based editor of a parametric model: inputs and distributions, output formulas, scenarios, settings. */
import { Plus, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';

import type { Direction, Expr, InputVariable, OutputVariable, ParametricModel, SimScenario, VariableOverride } from '@/api/simulationTypes';
import { Button, Checkbox, Input, Panel, Select, Textarea } from '@/components/ui';

import { DistributionEditor, NumField } from './fields';
import { FUNCTION_HELP, checkFormula, renderFormula } from './formula';
import { scenarioId } from './simModel';

const NAME_RE = /^[A-Za-z][A-Za-z0-9_]{0,31}$/;

function FormulaField({ output, known, onChange, onError }: {
  output: OutputVariable;
  known: readonly string[];
  onChange: (e: Expr) => void;
  onError: (msg: string | null) => void;
}) {
  const [text, setText] = useState(() => renderFormula(output.expression));
  const { error } = checkFormula(text, known);
  useEffect(() => onError(error), [error, onError]);
  return (
    <Input
      label={`Formula of ${output.name}`}
      value={text}
      error={error}
      hint={`Use inputs and earlier outputs; functions: ${FUNCTION_HELP}`}
      className="font-mono"
      onChange={(e) => {
        setText(e.target.value);
        const r = checkFormula(e.target.value, known);
        if (r.expr) onChange(r.expr);
      }}
    />
  );
}

function AssumptionsField({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState(value.join('\n'));
  return (
    <Textarea label="Assumptions (one per line, shown with every result)" rows={2} value={text}
      onChange={(e) => {
        setText(e.target.value);
        onChange(e.target.value.split('\n').map((l) => l.trim()).filter((l) => l !== '').slice(0, 50));
      }} />
  );
}

function nextName(prefix: string, taken: readonly string[]): string {
  let i = 1;
  while (taken.includes(`${prefix}${i}`)) i++;
  return `${prefix}${i}`;
}

export function ParametricEditor({ model, onChange, projectId, onValidity }: {
  model: ParametricModel;
  onChange: (m: ParametricModel) => void;
  projectId: string;
  onValidity: (problems: string[]) => void;
}) {
  const [formulaErrors, setFormulaErrors] = useState<Record<string, string | null>>({});
  const names = [...model.variables.map((v) => v.name), ...model.outputs.map((o) => o.name)];
  const setVar = (i: number, v: InputVariable) => onChange({ ...model, variables: model.variables.map((x, j) => (j === i ? v : x)) });
  const setOut = (i: number, o: OutputVariable) => onChange({ ...model, outputs: model.outputs.map((x, j) => (j === i ? o : x)) });
  const setSc = (i: number, s: SimScenario) => onChange({ ...model, scenarios: model.scenarios.map((x, j) => (j === i ? s : x)) });
  const settings = model.settings;

  const problems = useMemo(() => {
    const out: string[] = [];
    const dup = names.filter((n, i) => names.indexOf(n) !== i);
    if (dup.length) out.push(`Duplicate names: ${[...new Set(dup)].join(', ')}`);
    names.filter((n) => !NAME_RE.test(n)).forEach((n) => out.push(`'${n}' is not a valid name (letter first, then letters, digits or _)`));
    Object.entries(formulaErrors).forEach(([k, e]) => {
      const o = model.outputs[Number(k)];
      if (e && o) out.push(`Output ${o.name}: ${e}`);
    });
    model.variables.forEach((v) => {
      if (v.distribution.kind === 'empirical' && !v.distribution.column) out.push(`Input ${v.name}: choose a table column`);
    });
    return out;
  }, [names, formulaErrors, model.outputs, model.variables]);
  const key = problems.join('|');
  useEffect(() => onValidity(problems), [key]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="flex flex-col gap-3" data-testid="parametric-editor">
      <Panel title="Inputs" subtitle="Each input is fixed or follows a distribution; deterministic runs use the base (central) value" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.variables.length >= 50}
          onClick={() => onChange({ ...model, variables: [...model.variables, { name: nextName('input', names), label: '', unit: null, distribution: { kind: 'fixed', value: 1 } }] })}>
          Add input
        </Button>
      }>
        <ul className="flex flex-col gap-3" aria-label="Inputs">
          {model.variables.map((v, i) => (
            <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_2fr_1fr_auto]">
                <Input label={`Input ${i + 1} name`} value={v.name} onChange={(e) => setVar(i, { ...v, name: e.target.value })} className="font-mono" />
                <Input label={`Input ${i + 1} description`} value={v.label} onChange={(e) => setVar(i, { ...v, label: e.target.value })} />
                <Input label={`Input ${i + 1} unit`} value={v.unit ?? ''} onChange={(e) => setVar(i, { ...v, unit: e.target.value || null })} />
                <Button size="icon" variant="ghost" aria-label={`Remove input ${v.name}`} className="self-end" disabled={model.variables.length <= 1}
                  onClick={() => onChange({ ...model, variables: model.variables.filter((_, j) => j !== i) })}>
                  <Trash2 size={14} aria-hidden="true" />
                </Button>
              </div>
              <DistributionEditor label={v.name} value={v.distribution} projectId={projectId} onChange={(d) => setVar(i, { ...v, distribution: d })} />
              <div className="grid grid-cols-3 gap-2">
                <NumField label={`${v.name} base (optional)`} nullable value={v.base ?? null} onChange={(x) => setVar(i, { ...v, base: x })} hint="Empty = central value" />
                <NumField label={`${v.name} sensitivity low`} nullable value={v.low ?? null} onChange={(x) => setVar(i, { ...v, low: x })} hint="Empty = P10" />
                <NumField label={`${v.name} sensitivity high`} nullable value={v.high ?? null} onChange={(x) => setVar(i, { ...v, high: x })} hint="Empty = P90" />
              </div>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Outputs" subtitle="Formulas are parsed into a typed expression tree; nothing is executed as code" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.outputs.length >= 30}
          onClick={() => onChange({ ...model, outputs: [...model.outputs, { name: nextName('output', names), label: '', unit: null, expression: { type: 'var', name: model.variables[0]!.name }, direction: 'neutral', threshold: null, threshold_side: 'above' }] })}>
          Add output
        </Button>
      }>
        <ul className="flex flex-col gap-3" aria-label="Outputs">
          {model.outputs.map((o, i) => {
            const known = [...model.variables.map((v) => v.name), ...model.outputs.slice(0, i).map((x) => x.name)];
            return (
              <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_2fr_1fr_auto]">
                  <Input label={`Output ${i + 1} name`} value={o.name} onChange={(e) => setOut(i, { ...o, name: e.target.value })} className="font-mono" />
                  <Input label={`Output ${i + 1} description`} value={o.label} onChange={(e) => setOut(i, { ...o, label: e.target.value })} />
                  <Input label={`Output ${i + 1} unit`} value={o.unit ?? ''} onChange={(e) => setOut(i, { ...o, unit: e.target.value || null })} />
                  <Button size="icon" variant="ghost" aria-label={`Remove output ${o.name}`} className="self-end" disabled={model.outputs.length <= 1}
                    onClick={() => {
                      setFormulaErrors({});
                      onChange({ ...model, outputs: model.outputs.filter((_, j) => j !== i) });
                    }}>
                    <Trash2 size={14} aria-hidden="true" />
                  </Button>
                </div>
                <FormulaField key={`${i}-${model.outputs.length}`} output={o} known={known} onChange={(e) => setOut(i, { ...o, expression: e })}
                  onError={(msg) => setFormulaErrors((prev) => (prev[`${i}`] === msg ? prev : { ...prev, [`${i}`]: msg }))} />
                <div className="grid grid-cols-3 gap-2">
                  <Select<Direction> label={`${o.name} direction`} value={o.direction} onChange={(d) => setOut(i, { ...o, direction: d })}
                    options={[{ value: 'neutral', label: 'Neutral' }, { value: 'lower_is_better', label: 'Lower is better' }, { value: 'higher_is_better', label: 'Higher is better' }]} />
                  <NumField label={`${o.name} threshold (optional)`} nullable value={o.threshold ?? null} onChange={(x) => setOut(i, { ...o, threshold: x })} />
                  <Select<'above' | 'below'> label={`${o.name} count runs`} value={o.threshold_side} onChange={(s) => setOut(i, { ...o, threshold_side: s })}
                    options={[{ value: 'above', label: 'Above threshold' }, { value: 'below', label: 'Below threshold' }]} />
                </div>
              </li>
            );
          })}
        </ul>
      </Panel>

      <Panel title="Scenarios and stress tests" subtitle="Baseline is always included; best and worst cases are derived from the sensitivity" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.scenarios.length >= 12}
          onClick={() => {
            const name = `Scenario ${model.scenarios.length + 1}`;
            onChange({ ...model, scenarios: [...model.scenarios, { id: scenarioId(name, model.scenarios.map((s) => s.id)), name, kind: 'custom', overrides: [{ variable: model.variables[0]!.name, mode: 'scale', value: 1.1 }] }] });
          }}>
          Add scenario
        </Button>
      }>
        {model.scenarios.length === 0 ? (
          <p className="text-xs text-fg-muted">No custom scenarios. Add one to test, for example, higher demand or several adverse changes at once.</p>
        ) : (
          <ul className="flex flex-col gap-3" aria-label="Scenarios">
            {model.scenarios.map((s, i) => (
              <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
                <div className="grid grid-cols-[2fr_1fr_auto] gap-2">
                  <Input label={`Scenario ${i + 1} name`} value={s.name}
                    hint={`Id ${s.id} (fixed, used in metric keys)`} onChange={(e) => setSc(i, { ...s, name: e.target.value })} />
                  <Select<SimScenario['kind']> label={`Scenario ${i + 1} type`} value={s.kind} onChange={(k) => setSc(i, { ...s, kind: k })}
                    options={[{ value: 'custom', label: 'Custom' }, { value: 'stress', label: 'Stress test' }, { value: 'best', label: 'Best (manual)' }, { value: 'worst', label: 'Worst (manual)' }]} />
                  <Button size="icon" variant="ghost" aria-label={`Remove scenario ${s.name}`} className="self-end" onClick={() => onChange({ ...model, scenarios: model.scenarios.filter((_, j) => j !== i) })}>
                    <Trash2 size={14} aria-hidden="true" />
                  </Button>
                </div>
                {s.overrides.map((o, k) => {
                  const setO = (no: VariableOverride) => setSc(i, { ...s, overrides: s.overrides.map((x, j) => (j === k ? no : x)) });
                  return (
                    <div key={k} className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2">
                      <Select label={`Scenario ${i + 1} change ${k + 1} input`} value={o.variable} onChange={(v) => setO({ ...o, variable: v })}
                        options={model.variables.map((v) => ({ value: v.name, label: v.name }))} />
                      <Select<VariableOverride['mode']> label={`Scenario ${i + 1} change ${k + 1} operation`} value={o.mode} onChange={(m) => setO({ ...o, mode: m })}
                        options={[{ value: 'scale', label: 'Multiply by' }, { value: 'shift', label: 'Add' }, { value: 'set', label: 'Set to' }]} />
                      <NumField label={`Scenario ${i + 1} change ${k + 1} value`} value={o.value} onChange={(x) => setO({ ...o, value: x ?? 0 })} />
                      <Button size="icon" variant="ghost" aria-label={`Remove change ${k + 1}`} className="self-end" disabled={s.overrides.length <= 1}
                        onClick={() => setSc(i, { ...s, overrides: s.overrides.filter((_, j) => j !== k) })}>
                        <Trash2 size={14} aria-hidden="true" />
                      </Button>
                    </div>
                  );
                })}
                <Button size="sm" variant="ghost" className="self-start" icon={<Plus size={13} aria-hidden="true" />}
                  onClick={() => setSc(i, { ...s, overrides: [...s.overrides, { variable: model.variables[0]!.name, mode: 'scale', value: 1 }] })}>
                  Add change
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="Run settings">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Select<ParametricModel['settings']['mode']> label="Mode" value={settings.mode} onChange={(m) => onChange({ ...model, settings: { ...settings, mode: m } })}
            options={[{ value: 'monte_carlo', label: 'Monte Carlo' }, { value: 'deterministic', label: 'Deterministic' }]} />
          <NumField label="Runs" integer min={100} max={100000} value={settings.runs} onChange={(x) => onChange({ ...model, settings: { ...settings, runs: x ?? 100 } })} />
          <NumField label="Seed" integer min={0} max={4294967295} value={settings.seed} onChange={(x) => onChange({ ...model, settings: { ...settings, seed: x ?? 0 } })} />
          <Select label="Primary output" value={settings.primary_output ?? ''} onChange={(p) => onChange({ ...model, settings: { ...settings, primary_output: p || null } })}
            options={[{ value: '', label: `First output (${model.outputs[0]?.name ?? ''})` }, ...model.outputs.map((o) => ({ value: o.name, label: o.name }))]} />
        </div>
        <div className="mt-2 flex flex-wrap gap-4">
          <Checkbox label="Sensitivity (tornado)" checked={settings.sensitivity} onChange={(c) => onChange({ ...model, settings: { ...settings, sensitivity: c } })} />
          <Checkbox label="Best and worst cases" checked={settings.extremes} onChange={(c) => onChange({ ...model, settings: { ...settings, extremes: c } })} />
          <Checkbox label="Parameter sweep" checked={!!settings.sweep}
            onChange={(c) => {
              const v = model.variables[0]!;
              onChange({ ...model, settings: { ...settings, sweep: c ? { variable: v.name, start: 0, stop: 10, steps: 11 } : null } });
            }} />
        </div>
        {settings.sweep && (
          <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Select label="Sweep input" value={settings.sweep.variable} onChange={(v) => onChange({ ...model, settings: { ...settings, sweep: { ...settings.sweep!, variable: v } } })}
              options={model.variables.map((v) => ({ value: v.name, label: v.name }))} />
            <NumField label="Sweep from" value={settings.sweep.start} onChange={(x) => onChange({ ...model, settings: { ...settings, sweep: { ...settings.sweep!, start: x ?? 0 } } })} />
            <NumField label="Sweep to" value={settings.sweep.stop} onChange={(x) => onChange({ ...model, settings: { ...settings, sweep: { ...settings.sweep!, stop: x ?? 0 } } })} />
            <NumField label="Sweep steps" integer min={2} max={41} value={settings.sweep.steps} onChange={(x) => onChange({ ...model, settings: { ...settings, sweep: { ...settings.sweep!, steps: x ?? 2 } } })} />
          </div>
        )}
        <div className="mt-2">
          <AssumptionsField value={model.assumptions} onChange={(a) => onChange({ ...model, assumptions: a })} />
        </div>
      </Panel>
    </div>
  );
}
