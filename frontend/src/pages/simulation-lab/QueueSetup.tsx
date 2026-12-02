/** Queue / process simulation setup: arrivals, job classes (priority, service time), servers over time, scenarios. */
import { Plus, Trash2 } from 'lucide-react';

import type { CapacityWindow, JobClass, QueueModel, QueueScenario } from '@/api/simulationTypes';
import { Button, Input, Panel, Select } from '@/components/ui';

import { DistributionEditor, NumField } from './fields';
import { scenarioId } from './simModel';

function Windows({ label, windows, onChange }: { label: string; windows: CapacityWindow[]; onChange: (w: CapacityWindow[]) => void }) {
  return (
    <div className="flex flex-col gap-2">
      {windows.map((w, k) => {
        const set = (nw: CapacityWindow) => onChange(windows.map((x, j) => (j === k ? nw : x)));
        return (
          <div key={k} className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2">
            <NumField label={`${label} ${k + 1} from`} min={0} value={w.start} onChange={(x) => set({ ...w, start: x ?? 0 })} />
            <NumField label={`${label} ${k + 1} to`} min={0} value={w.end} onChange={(x) => set({ ...w, end: x ?? 0 })} />
            <NumField label={`${label} ${k + 1} servers`} integer min={0} max={1000} value={w.servers} onChange={(x) => set({ ...w, servers: x ?? 0 })} />
            <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove ${label.toLowerCase()} ${k + 1}`} onClick={() => onChange(windows.filter((_, j) => j !== k))}>
              <Trash2 size={14} aria-hidden="true" />
            </Button>
          </div>
        );
      })}
      <Button size="sm" variant="ghost" className="self-start" icon={<Plus size={13} aria-hidden="true" />} onClick={() => onChange([...windows, { start: 0, end: 60, servers: 0 }])}>
        Add {label.toLowerCase()}
      </Button>
    </div>
  );
}

export function QueueSetup({ model, onChange }: { model: QueueModel; onChange: (m: QueueModel) => void }) {
  const setClass = (i: number, c: JobClass) => onChange({ ...model, classes: model.classes.map((x, j) => (j === i ? c : x)) });
  const setSc = (i: number, s: QueueScenario) => onChange({ ...model, scenarios: model.scenarios.map((x, j) => (j === i ? s : x)) });
  const a = model.arrivals;
  const unit = model.time_unit;
  return (
    <div className="flex flex-col gap-3" data-testid="queue-setup">
      <Panel title="Process" subtitle="Discrete-event simulation; non-preemptive service, waiting jobs served by priority then arrival">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Input label="Time unit" value={unit} onChange={(e) => onChange({ ...model, time_unit: e.target.value || 'minutes' })} />
          <NumField label={`Horizon (${unit})`} min={0} value={model.horizon} onChange={(x) => onChange({ ...model, horizon: x ?? 1 })} />
          <NumField label="Servers" integer min={0} max={1000} value={model.servers} onChange={(x) => onChange({ ...model, servers: x ?? 0 })} />
          <Select<'interarrival' | 'rate_schedule'> label="Arrivals" value={a.kind}
            onChange={(k) => onChange({ ...model, arrivals: k === 'interarrival' ? { kind: k, distribution: { kind: 'exponential', mean: 1 } } : { kind: k, periods: [{ start: 0, end: model.horizon, rate: 1 }] } })}
            options={[{ value: 'rate_schedule', label: 'Poisson, rate per period' }, { value: 'interarrival', label: 'Time between arrivals' }]} />
        </div>
        <div className="mt-2">
          {a.kind === 'interarrival' ? (
            <DistributionEditor label="Interarrival time" allowEmpirical={false} value={a.distribution} onChange={(d) => onChange({ ...model, arrivals: { ...a, distribution: d } })} />
          ) : (
            <div className="flex flex-col gap-2">
              {a.periods.map((p, k) => {
                const set = (np: typeof p) => onChange({ ...model, arrivals: { ...a, periods: a.periods.map((x, j) => (j === k ? np : x)) } });
                return (
                  <div key={k} className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2">
                    <NumField label={`Period ${k + 1} from`} min={0} value={p.start} onChange={(x) => set({ ...p, start: x ?? 0 })} />
                    <NumField label={`Period ${k + 1} to`} min={0} value={p.end} onChange={(x) => set({ ...p, end: x ?? 0 })} />
                    <NumField label={`Period ${k + 1} arrivals per ${unit}`} min={0} value={p.rate} onChange={(x) => set({ ...p, rate: x ?? 0 })} />
                    <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove period ${k + 1}`} disabled={a.periods.length <= 1}
                      onClick={() => onChange({ ...model, arrivals: { ...a, periods: a.periods.filter((_, j) => j !== k) } })}>
                      <Trash2 size={14} aria-hidden="true" />
                    </Button>
                  </div>
                );
              })}
              <Button size="sm" variant="ghost" className="self-start" icon={<Plus size={13} aria-hidden="true" />}
                onClick={() => onChange({ ...model, arrivals: { ...a, periods: [...a.periods, { start: 0, end: model.horizon, rate: 1 }] } })}>
                Add period
              </Button>
            </div>
          )}
        </div>
      </Panel>

      <Panel title="Job classes" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.classes.length >= 10}
          onClick={() => onChange({ ...model, classes: [...model.classes, { name: `class${model.classes.length + 1}`, share: 1, priority: 5, service: { kind: 'exponential', mean: 5 } }] })}>
          Add class
        </Button>
      }>
        <ul className="flex flex-col gap-3" aria-label="Job classes">
          {model.classes.map((c, i) => (
            <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
              <div className="grid grid-cols-[2fr_1fr_1fr_auto] gap-2">
                <Input label={`Class ${i + 1} name`} value={c.name} className="font-mono" onChange={(e) => setClass(i, { ...c, name: e.target.value })} />
                <NumField label={`${c.name} share`} min={0} value={c.share} onChange={(x) => setClass(i, { ...c, share: x ?? 1 })} />
                <NumField label={`${c.name} priority (0 first)`} integer min={0} max={9} value={c.priority} onChange={(x) => setClass(i, { ...c, priority: x ?? 0 })} />
                <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove class ${c.name}`} disabled={model.classes.length <= 1}
                  onClick={() => onChange({ ...model, classes: model.classes.filter((_, j) => j !== i) })}>
                  <Trash2 size={14} aria-hidden="true" />
                </Button>
              </div>
              <DistributionEditor label={`${c.name} service time`} allowEmpirical={false} value={c.service} onChange={(d) => setClass(i, { ...c, service: d })} />
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Capacity windows" subtitle="Server count in a time window (fewer servers = unavailability)">
        <Windows label="Window" windows={model.capacity_windows} onChange={(w) => onChange({ ...model, capacity_windows: w })} />
      </Panel>

      <Panel title="Scenarios" subtitle="Baseline is always included; every scenario uses the same random draws" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.scenarios.length >= 12}
          onClick={() => {
            const name = `Scenario ${model.scenarios.length + 1}`;
            onChange({ ...model, scenarios: [...model.scenarios, { id: scenarioId(name, model.scenarios.map((s) => s.id)), name, arrival_rate_factor: 1, service_time_factor: 1.2, server_delta: 0, extra_windows: [] }] });
          }}>
          Add scenario
        </Button>
      }>
        {model.scenarios.length === 0 ? <p className="text-xs text-fg-muted">No scenarios; only the baseline is simulated.</p> : (
          <ul className="flex flex-col gap-3" aria-label="Queue scenarios">
            {model.scenarios.map((s, i) => (
              <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
                <div className="grid grid-cols-[2fr_1fr_1fr_1fr_auto] gap-2">
                  <Input label={`Queue scenario ${i + 1} name`} value={s.name}
                    hint={`Id ${s.id} (fixed, used in metric keys)`} onChange={(e) => setSc(i, { ...s, name: e.target.value })} />
                  <NumField label={`${s.name}: arrival rate x`} min={0} max={20} value={s.arrival_rate_factor} onChange={(x) => setSc(i, { ...s, arrival_rate_factor: x ?? 1 })} />
                  <NumField label={`${s.name}: service time x`} min={0} max={20} value={s.service_time_factor} onChange={(x) => setSc(i, { ...s, service_time_factor: x ?? 1 })} />
                  <NumField label={`${s.name}: servers +/-`} integer min={-1000} max={1000} value={s.server_delta} onChange={(x) => setSc(i, { ...s, server_delta: x ?? 0 })} />
                  <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove scenario ${s.name}`} onClick={() => onChange({ ...model, scenarios: model.scenarios.filter((_, j) => j !== i) })}>
                    <Trash2 size={14} aria-hidden="true" />
                  </Button>
                </div>
                <Windows label={`${s.name} window`} windows={s.extra_windows} onChange={(w) => setSc(i, { ...s, extra_windows: w })} />
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="Run settings">
        <div className="grid grid-cols-3 gap-2">
          <NumField label="Replications" integer min={1} max={5000} value={model.replications} onChange={(x) => onChange({ ...model, replications: x ?? 1 })} />
          <NumField label="Seed" integer min={0} max={4294967295} value={model.seed} onChange={(x) => onChange({ ...model, seed: x ?? 0 })} />
          <NumField label="Time points" integer min={4} max={200} value={model.time_points} onChange={(x) => onChange({ ...model, time_points: x ?? 4 })} />
        </div>
      </Panel>
    </div>
  );
}
