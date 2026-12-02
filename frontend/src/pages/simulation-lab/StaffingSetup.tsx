/** Staffing simulation setup: a solved Scheduling Lab run, absence / demand / unavailability scenarios. */
import { Plus, Trash2 } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { StaffingModel, StaffingScenario } from '@/api/simulationTypes';
import { QueryView } from '@/components/QueryView';
import { Button, Checkbox, Input, Panel, Select } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { NumField } from './fields';
import { scenarioId, staffingScenario } from './simModel';

export function StaffingSetup({ projectId, model, onChange }: { projectId: string; model: StaffingModel; onChange: (m: StaffingModel) => void }) {
  const runs = useBackendApi(() => endpoints.listScheduleRuns(projectId), [projectId]);
  const run = useBackendApi(() => endpoints.getScheduleRun(projectId, model.run_id), [projectId, model.run_id], { enabled: model.run_id !== '' });
  const problem = run.data && run.data.id === model.run_id ? run.data.request.problem : null;
  const setSc = (i: number, s: StaffingScenario) => onChange({ ...model, scenarios: model.scenarios.map((x, j) => (j === i ? s : x)) });
  const solvedScenarios = run.data ? run.data.scenarios.filter((s) => s.result.assignments.length > 0) : [];

  return (
    <div className="flex flex-col gap-3" data-testid="staffing-setup">
      <Panel title="Source schedule" subtitle="A solved run from Scheduling Lab; it is not changed or re-solved">
        <QueryView state={runs} resource="schedule runs" compact isEmpty={(d) => d.length === 0}
          empty={<p className="text-xs text-fg-muted">No schedule runs in this project. Solve a schedule in Scheduling Lab first.</p>}>
          {(list) => (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <Select label="Schedule run" value={model.run_id} onChange={(id) => onChange({ ...model, run_id: id, schedule_scenario_id: null })}
                options={[{ value: '', label: 'Choose a run…' }, ...list.map((r) => ({
                  value: r.id, label: `${r.problem_name} · ${r.status} · ${formatDateTime(r.created_at)}`,
                }))]} />
              <Select label="Schedule to simulate" value={model.schedule_scenario_id ?? ''} onChange={(s) => onChange({ ...model, schedule_scenario_id: s || null })}
                options={[{ value: '', label: 'Baseline schedule' }, ...solvedScenarios.map((s) => ({ value: s.scenario_id, label: `Scenario: ${s.name}` }))]} />
              {run.data && run.data.id === model.run_id && run.data.baseline.assignments.length === 0 && (
                <p role="alert" className="text-xs text-danger">This run has no schedule (status {run.data.baseline.status}); choose a solved run.</p>
              )}
              {problem && (
                <p className="text-xs text-fg-muted sm:col-span-2">
                  {problem.employees.length} people, {problem.shifts.length} shift types, {problem.days} days from {problem.start_date}.
                </p>
              )}
            </div>
          )}
        </QueryView>
      </Panel>

      <Panel title="Scenarios" subtitle="All scenarios share the same random draws, so differences come from the assumptions" actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} disabled={model.scenarios.length >= 12}
          onClick={() => {
            const name = `Scenario ${model.scenarios.length + 1}`;
            onChange({ ...model, scenarios: [...model.scenarios, staffingScenario(scenarioId(name, model.scenarios.map((s) => s.id)), name)] });
          }}>
          Add scenario
        </Button>
      }>
        <ul className="flex flex-col gap-3" aria-label="Staffing scenarios">
          {model.scenarios.map((s, i) => (
            <li key={i} className="flex flex-col gap-2 rounded-md border border-line p-2">
              <div className="grid grid-cols-[1fr_auto] gap-2">
                <Input label={`Staffing scenario ${i + 1} name`} value={s.name}
                  hint={`Id ${s.id} (fixed, used in metric keys)`} onChange={(e) => setSc(i, { ...s, name: e.target.value })} />
                <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove scenario ${s.name}`} disabled={model.scenarios.length <= 1}
                  onClick={() => onChange({ ...model, scenarios: model.scenarios.filter((_, j) => j !== i) })}>
                  <Trash2 size={14} aria-hidden="true" />
                </Button>
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <NumField label={`${s.name}: absence rate (%)`} min={0} max={90} value={Math.round(s.absence_rate * 1000) / 10}
                  onChange={(x) => setSc(i, { ...s, absence_rate: (x ?? 0) / 100 })} hint="Share of scheduled person-days" />
                <NumField label={`${s.name}: mean absence spell (days)`} min={1} max={60} value={s.mean_absence_days}
                  onChange={(x) => setSc(i, { ...s, mean_absence_days: x ?? 1 })} hint="1 = independent days" />
                <NumField label={`${s.name}: demand change (%)`} min={-100} max={500} value={s.demand_change_percent}
                  onChange={(x) => setSc(i, { ...s, demand_change_percent: x ?? 0 })} />
                <NumField label={`${s.name}: extra staff per shift`} integer min={-100} max={100} value={s.demand_change_staff}
                  onChange={(x) => setSc(i, { ...s, demand_change_staff: x ?? 0 })} />
              </div>
              {problem && (
                <div className="flex flex-wrap items-center gap-3 text-xs text-fg-muted">
                  <span>Demand change applies to:</span>
                  {problem.shifts.map((sh) => (
                    <Checkbox key={sh.id} label={sh.name} checked={s.demand_shift_ids.includes(sh.id)}
                      onChange={(c) => setSc(i, { ...s, demand_shift_ids: c ? [...s.demand_shift_ids, sh.id] : s.demand_shift_ids.filter((x) => x !== sh.id) })} />
                  ))}
                  <span>(none ticked = every shift)</span>
                </div>
              )}
              {s.unavailable.map((u, k) => {
                const setU = (nu: typeof u) => setSc(i, { ...s, unavailable: s.unavailable.map((x, j) => (j === k ? nu : x)) });
                return (
                  <div key={k} className="grid grid-cols-[2fr_1fr_1fr_auto] gap-2">
                    <Select label={`${s.name}: unavailable person ${k + 1}`} value={u.employee_id} onChange={(id) => setU({ ...u, employee_id: id })}
                      options={(problem?.employees ?? [{ id: u.employee_id, name: u.employee_id }]).map((e) => ({ value: e.id, label: e.name }))} />
                    <NumField label="From day" integer min={1} max={371} value={u.from_day + 1} onChange={(x) => setU({ ...u, from_day: (x ?? 1) - 1 })} />
                    <NumField label="To day" integer min={1} max={371} value={u.to_day + 1} onChange={(x) => setU({ ...u, to_day: (x ?? 1) - 1 })} />
                    <Button size="icon" variant="ghost" className="self-end" aria-label={`Remove unavailability ${k + 1}`}
                      onClick={() => setSc(i, { ...s, unavailable: s.unavailable.filter((_, j) => j !== k) })}>
                      <Trash2 size={14} aria-hidden="true" />
                    </Button>
                  </div>
                );
              })}
              <Button size="sm" variant="ghost" className="self-start" icon={<Plus size={13} aria-hidden="true" />} disabled={!problem}
                onClick={() => setSc(i, { ...s, unavailable: [...s.unavailable, { employee_id: problem!.employees[0]!.id, from_day: 0, to_day: Math.max(0, problem!.days - 1) }] })}>
                Add unavailable person
              </Button>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel title="Run settings">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          <NumField label="Runs" integer min={10} max={20000} value={model.runs} onChange={(x) => onChange({ ...model, runs: x ?? 10 })} />
          <NumField label="Seed" integer min={0} max={4294967295} value={model.seed} onChange={(x) => onChange({ ...model, seed: x ?? 0 })} />
          <Select<StaffingModel['replacement']> label="Replacement" value={model.replacement} onChange={(r) => onChange({ ...model, replacement: r })}
            options={[{ value: 'reassign_idle', label: 'Call in idle qualified staff (rules respected)' }, { value: 'none', label: 'No replacement' }]} />
        </div>
      </Panel>
    </div>
  );
}
