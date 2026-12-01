/**
 * Form-based editor for a scheduling model: staff, shifts, demand, rules and
 * fairness, and scenarios. Ordinary users never edit JSON. Values are validated
 * again by the backend; this editor only keeps the shape consistent.
 */
import { Plus, Trash2 } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';

import type {
  Demand,
  SchedEmployee,
  ScheduleModelBody,
  SchedScenario,
  ScenarioChange,
  ShiftType,
} from '@/api/schedulingTypes';
import { Button, Checkbox, Input, Select, Tabs, cn } from '@/components/ui';

import { formatList, formatRanges, newEmployee, nextId, parseList, parseRanges, weekdayName } from './scheduleModel';

type Tab = 'staff' | 'shifts' | 'demand' | 'rules' | 'scenarios';

const CELL = 'h-7 w-full rounded border border-line-strong bg-surface px-1.5 text-xs text-fg';

/** Text input that commits on blur, so users can type separators freely. */
function CommitInput({ value, onCommit, label, placeholder, className, invalid }: {
  value: string;
  onCommit: (text: string) => void;
  label: string;
  placeholder?: string;
  className?: string;
  invalid?: boolean;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <input
      aria-label={label}
      className={cn(CELL, invalid && 'border-danger', className)}
      value={text}
      placeholder={placeholder}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => onCommit(text)}
    />
  );
}

function NumInput({ value, onChange, label, step = 1, min = 0, max, allowEmpty }: {
  value: number | null | undefined;
  onChange: (v: number | null) => void;
  label: string;
  step?: number;
  min?: number;
  max?: number;
  allowEmpty?: boolean;
}) {
  return (
    <input
      type="number"
      aria-label={label}
      className={CELL}
      value={value ?? ''}
      step={step}
      min={min}
      max={max}
      onChange={(e) => {
        const raw = e.target.value;
        if (raw === '') onChange(allowEmpty ? null : min);
        else onChange(Number(raw));
      }}
    />
  );
}

function Grid({ headers, children, empty }: { headers: string[]; children: ReactNode; empty?: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] border-collapse text-xs">
        <thead>
          <tr className="text-left text-fg-muted">
            {headers.map((h) => (
              <th key={h} className="border-b border-line px-1 py-1 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
      {empty}
    </div>
  );
}

function RemoveButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button size="icon" variant="ghost" aria-label={label} onClick={onClick}>
      <Trash2 size={13} aria-hidden="true" />
    </Button>
  );
}

function StaffTab({ body, set }: { body: ScheduleModelBody; set: (b: ScheduleModelBody) => void }) {
  const p = body.problem;
  const [rangeErr, setRangeErr] = useState<Record<string, string>>({});
  const update = (i: number, patch: Partial<SchedEmployee>) =>
    set({ ...body, problem: { ...p, employees: p.employees.map((e, j) => (j === i ? { ...e, ...patch } : e)) } });
  return (
    <div className="flex flex-col gap-2">
      <Grid
        headers={['Name', 'Team', 'FTE', 'Qualifications', 'Absent days (e.g. 8-14, 21)', 'Avoid shifts', 'Max shifts', 'History (w·h)', '']}
        empty={p.employees.length === 0 ? <p className="p-3 text-xs text-fg-muted">No employees yet.</p> : null}
      >
        {p.employees.map((e, i) => (
          <tr key={e.id} className="border-b border-line/60">
            <td className="p-1"><CommitInput label={`Name of ${e.id}`} value={e.name} onCommit={(v) => update(i, { name: v.trim() || e.name })} /></td>
            <td className="w-20 p-1"><CommitInput label={`Team of ${e.name}`} value={e.team ?? ''} onCommit={(v) => update(i, { team: v.trim() || null })} /></td>
            <td className="w-16 p-1"><NumInput label={`FTE of ${e.name}`} value={e.fte} step={0.05} min={0.05} max={1.5} onChange={(v) => update(i, { fte: v ?? 1 })} /></td>
            <td className="p-1"><CommitInput label={`Qualifications of ${e.name}`} value={formatList(e.qualifications)} placeholder="night, lead" onCommit={(v) => update(i, { qualifications: parseList(v, true) })} /></td>
            <td className="p-1">
              <CommitInput
                label={`Absences of ${e.name}`}
                value={formatRanges(e.absences)}
                invalid={!!rangeErr[e.id]}
                onCommit={(v) => {
                  const r = parseRanges(v);
                  setRangeErr((s) => ({ ...s, [e.id]: r.error ?? '' }));
                  if (!r.error) update(i, { absences: r.ranges.filter((x) => x.from_day < p.days) });
                }}
              />
              {rangeErr[e.id] && <span className="text-[11px] text-danger">{rangeErr[e.id]}</span>}
            </td>
            <td className="w-24 p-1"><CommitInput label={`Avoided shifts of ${e.name}`} value={formatList(e.avoid_shift_ids)} placeholder="N" onCommit={(v) => update(i, { avoid_shift_ids: parseList(v).filter((s) => p.shifts.some((x) => x.id === s)) })} /></td>
            <td className="w-16 p-1"><NumInput label={`Max shifts of ${e.name}`} value={e.max_shifts} allowEmpty onChange={(v) => update(i, { max_shifts: v })} /></td>
            <td className="w-20 p-1"><NumInput label={`History of ${e.name}`} value={e.historical_load} step={1} onChange={(v) => update(i, { historical_load: v ?? 0 })} /></td>
            <td className="w-8 p-1"><RemoveButton label={`Remove ${e.name}`} onClick={() => set({ ...body, problem: { ...p, employees: p.employees.filter((_, j) => j !== i), locks: p.locks.filter((l) => l.employee_id !== e.id) } })} /></td>
          </tr>
        ))}
      </Grid>
      <div>
        <Button size="sm" variant="secondary" icon={<Plus size={13} aria-hidden="true" />} onClick={() => set({ ...body, problem: { ...p, employees: [...p.employees, newEmployee(p.employees)] } })}>
          Add employee
        </Button>
      </div>
      <p className="text-[11px] text-fg-muted">Days are numbered from 1 (= start date). FTE scales each person's fair share; history is weighted hours (hours × intensity) already worked in earlier periods.</p>
    </div>
  );
}

function ShiftsTab({ body, set }: { body: ScheduleModelBody; set: (b: ScheduleModelBody) => void }) {
  const p = body.problem;
  const update = (i: number, patch: Partial<ShiftType>) =>
    set({ ...body, problem: { ...p, shifts: p.shifts.map((s, j) => (j === i ? { ...s, ...patch } : s)) } });
  const remove = (i: number) => {
    const id = p.shifts[i]!.id;
    set({ ...body, problem: { ...p, shifts: p.shifts.filter((_, j) => j !== i), demand: p.demand.filter((d) => d.shift_id !== id),
      employees: p.employees.map((e) => ({ ...e, avoid_shift_ids: e.avoid_shift_ids.filter((s) => s !== id) })),
      locks: p.locks.filter((l) => l.shift_id !== id) } });
  };
  return (
    <div className="flex flex-col gap-2">
      <Grid headers={['Code', 'Name', 'Start', 'End', 'Intensity', 'Required qualifications', 'Tags', '']}>
        {p.shifts.map((s, i) => (
          <tr key={s.id} className="border-b border-line/60">
            <td className="w-16 p-1 font-mono">{s.id}</td>
            <td className="p-1"><CommitInput label={`Name of shift ${s.id}`} value={s.name} onCommit={(v) => update(i, { name: v.trim() || s.name })} /></td>
            <td className="w-24 p-1"><input type="time" aria-label={`Start of ${s.name}`} className={CELL} value={s.start} onChange={(e) => update(i, { start: e.target.value || s.start })} /></td>
            <td className="w-24 p-1"><input type="time" aria-label={`End of ${s.name}`} className={CELL} value={s.end} onChange={(e) => update(i, { end: e.target.value || s.end })} /></td>
            <td className="w-20 p-1"><NumInput label={`Intensity of ${s.name}`} value={s.workload_weight} step={0.1} onChange={(v) => update(i, { workload_weight: v ?? 1 })} /></td>
            <td className="p-1"><CommitInput label={`Qualifications for ${s.name}`} value={formatList(s.required_qualifications)} onCommit={(v) => update(i, { required_qualifications: parseList(v, true) })} /></td>
            <td className="p-1"><CommitInput label={`Tags of ${s.name}`} value={formatList(s.tags)} placeholder="night, demanding" onCommit={(v) => update(i, { tags: parseList(v, true) })} /></td>
            <td className="w-8 p-1">{p.shifts.length > 1 && <RemoveButton label={`Remove shift ${s.name}`} onClick={() => remove(i)} />}</td>
          </tr>
        ))}
      </Grid>
      <div>
        <Button size="sm" variant="secondary" icon={<Plus size={13} aria-hidden="true" />} onClick={() => {
          const id = nextId('S', p.shifts.map((s) => s.id));
          set({ ...body, problem: { ...p, shifts: [...p.shifts, { id, name: `Shift ${id}`, start: '08:00', end: '16:00', workload_weight: 1, required_qualifications: [], tags: [] }] } });
        }}>
          Add shift
        </Button>
      </div>
      <p className="text-[11px] text-fg-muted">An end at or before the start means the shift crosses midnight. Workload = hours × intensity. Tags can be balanced on the Rules &amp; fairness tab.</p>
    </div>
  );
}

function DemandTab({ body, set }: { body: ScheduleModelBody; set: (b: ScheduleModelBody) => void }) {
  const p = body.problem;
  const update = (i: number, patch: Partial<Demand>) =>
    set({ ...body, problem: { ...p, demand: p.demand.map((d, j) => (j === i ? { ...d, ...patch } : d)) } });
  const shiftOptions = p.shifts.map((s) => ({ value: s.id, label: `${s.name} (${s.id})` }));
  return (
    <div className="flex flex-col gap-2">
      <Grid headers={['Shift', 'Min staff', 'Max staff', 'Weekdays', '']}>
        {p.demand.map((d, i) => (
          <tr key={i} className="border-b border-line/60">
            <td className="w-48 p-1">
              <Select hideLabel label={`Shift of demand row ${i + 1}`} value={d.shift_id} options={shiftOptions} onChange={(v) => update(i, { shift_id: v })} />
            </td>
            <td className="w-20 p-1"><NumInput label={`Min staff row ${i + 1}`} value={d.min_staff} onChange={(v) => update(i, { min_staff: v ?? 0 })} /></td>
            <td className="w-20 p-1"><NumInput label={`Max staff row ${i + 1}`} value={d.max_staff} allowEmpty onChange={(v) => update(i, { max_staff: v })} /></td>
            <td className="p-1">
              <div className="flex flex-wrap gap-2">
                {[0, 1, 2, 3, 4, 5, 6].map((wd) => {
                  const on = d.weekdays === null || d.weekdays === undefined || d.weekdays.includes(wd);
                  return (
                    <Checkbox key={wd} label={weekdayName(wd)} checked={on} onChange={(c) => {
                      const cur = d.weekdays ?? [0, 1, 2, 3, 4, 5, 6];
                      const next = c ? [...new Set([...cur, wd])].sort() : cur.filter((x) => x !== wd);
                      update(i, { weekdays: next.length === 7 ? null : next });
                    }} />
                  );
                })}
              </div>
            </td>
            <td className="w-8 p-1"><RemoveButton label={`Remove demand row ${i + 1}`} onClick={() => set({ ...body, problem: { ...p, demand: p.demand.filter((_, j) => j !== i) } })} /></td>
          </tr>
        ))}
      </Grid>
      <div>
        <Button size="sm" variant="secondary" icon={<Plus size={13} aria-hidden="true" />} onClick={() => set({ ...body, problem: { ...p, demand: [...p.demand, { shift_id: p.shifts[0]!.id, min_staff: 1, max_staff: null, weekdays: null, days: null }] } })}>
          Add demand row
        </Button>
      </div>
      <p className="text-[11px] text-fg-muted">A shift is only operated on days a demand row covers. When rows overlap, the highest minimum and the lowest maximum apply. Minimum staffing is a hard rule and is never relaxed automatically.</p>
    </div>
  );
}

function RulesTab({ body, set }: { body: ScheduleModelBody; set: (b: ScheduleModelBody) => void }) {
  const p = body.problem;
  const f = p.fairness;
  const setF = (patch: Partial<typeof f>) => set({ ...body, problem: { ...p, fairness: { ...f, ...patch } } });
  const allTags = [...new Set(p.shifts.flatMap((s) => s.tags))].sort();
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-xs font-semibold text-fg">Planning horizon and hard rules</legend>
        <Input label="Schedule name" value={p.name} onChange={(e) => set({ ...body, name: e.target.value, problem: { ...p, name: e.target.value || 'Schedule' } })} />
        <div className="grid grid-cols-2 gap-2">
          <Input label="Start date" type="date" value={p.start_date} onChange={(e) => e.target.value && set({ ...body, problem: { ...p, start_date: e.target.value } })} />
          <Input label="Days" type="number" min={1} max={371} value={p.days} onChange={(e) => set({ ...body, problem: { ...p, days: Math.max(1, Math.min(371, Number(e.target.value) || 1)) } })} />
          <Input label="Minimum rest (hours)" type="number" min={0} max={48} step={0.5} value={p.rules.min_rest_hours} onChange={(e) => set({ ...body, problem: { ...p, rules: { ...p.rules, min_rest_hours: Number(e.target.value) || 0 } } })} />
          <Input label="Max consecutive days" type="number" min={1} value={p.rules.max_consecutive_days} onChange={(e) => set({ ...body, problem: { ...p, rules: { ...p.rules, max_consecutive_days: Math.max(1, Number(e.target.value) || 1) } } })} />
        </div>
        <p className="text-[11px] text-fg-muted">Hard rules: absences, qualifications, one shift per day, minimum rest, consecutive-day limits, shift limits, staffing minimum/maximum and protected assignments.</p>
      </fieldset>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-xs font-semibold text-fg">Fairness policy (soft objective weights, 0 = off)</legend>
        <div className="grid grid-cols-2 gap-2">
          <Input label="Workload balance" type="number" min={0} value={f.load_balance} onChange={(e) => setF({ load_balance: Number(e.target.value) || 0 })} />
          <Input label="Worst-off person" type="number" min={0} value={f.max_deviation} onChange={(e) => setF({ max_deviation: Number(e.target.value) || 0 })} />
          <Input label="Weekend balance" type="number" min={0} value={f.weekend_balance} onChange={(e) => setF({ weekend_balance: Number(e.target.value) || 0 })} />
          <Input label="Preferences" type="number" min={0} value={f.preferences} onChange={(e) => setF({ preferences: Number(e.target.value) || 0 })} />
          <Input label="Stability vs. baseline" type="number" min={0} value={f.stability} onChange={(e) => setF({ stability: Number(e.target.value) || 0 })} />
          <Input label="Overstaffing penalty" type="number" min={0} value={f.overstaffing} onChange={(e) => setF({ overstaffing: Number(e.target.value) || 0 })} />
          {allTags.map((t) => (
            <Input key={t} label={`Balance “${t}” shifts`} type="number" min={0} value={f.tag_balance[t] ?? 0}
              onChange={(e) => setF({ tag_balance: { ...f.tag_balance, [t]: Number(e.target.value) || 0 } })} />
          ))}
        </div>
        <Checkbox label="Count historical workload towards fair shares" checked={f.include_history} onChange={(c) => setF({ include_history: c })} />
        <p className="text-[11px] text-fg-muted">Fair share = assigned workload (hours × intensity, plus counted history) in proportion to FTE × available days. Equal shift counts are not treated as fair when hours, intensity, part-time or absences differ. Tag counts are shared only among staff qualified for those shifts.</p>
      </fieldset>
    </div>
  );
}

export function changeLabel(c: ScenarioChange, name: (id: string) => string): string {
  switch (c.kind) {
    case 'absence': return `${name(c.employee_id)} absent days ${c.from_day + 1}-${c.to_day + 1}`;
    case 'remove_employee': return `Remove ${name(c.employee_id)}`;
    case 'add_employee': return `Add ${c.employee.name} (FTE ${c.employee.fte})`;
    case 'demand_delta': return `Minimum staffing ${c.delta >= 0 ? '+' : ''}${c.delta} on ${c.shift_id ?? 'all shifts'}`;
    case 'set_fte': return `${name(c.employee_id)} FTE → ${c.fte}`;
  }
}

function ScenariosTab({ body, set }: { body: ScheduleModelBody; set: (b: ScheduleModelBody) => void }) {
  const p = body.problem;
  const [kind, setKind] = useState<ScenarioChange['kind']>('absence');
  const [emp, setEmp] = useState<string>(p.employees[0]?.id ?? '');
  const [range, setRange] = useState('1-7');
  const [delta, setDelta] = useState(1);
  const [shift, setShift] = useState<string>('*');
  const [fte, setFte] = useState(0.5);
  const [target, setTarget] = useState<string>('new');
  const name = (id: string) => p.employees.find((e) => e.id === id)?.name ?? id;
  const scenarios = body.scenarios;
  const setScenarios = (s: SchedScenario[]) => set({ ...body, scenarios: s });

  const build = (): ScenarioChange | null => {
    if (kind === 'absence') {
      const r = parseRanges(range);
      if (r.error || r.ranges.length !== 1 || !emp) return null;
      return { kind, employee_id: emp, from_day: r.ranges[0]!.from_day, to_day: r.ranges[0]!.to_day };
    }
    if (kind === 'remove_employee') return emp ? { kind, employee_id: emp } : null;
    if (kind === 'add_employee') {
      const e = newEmployee([...p.employees, ...scenarios.flatMap((s) => s.changes.flatMap((c) => (c.kind === 'add_employee' ? [c.employee] : [])))]);
      return { kind, employee: { ...e, id: `NEW_${e.id}`, name: `New employee ${e.id.slice(1)}`, fte } };
    }
    if (kind === 'demand_delta') return { kind, shift_id: shift === '*' ? null : shift, delta };
    return emp ? { kind: 'set_fte', employee_id: emp, fte } : null;
  };
  const add = () => {
    const c = build();
    if (!c) return;
    if (target === 'new') {
      const id = nextId('SC', scenarios.map((s) => s.id));
      setScenarios([...scenarios, { id, name: changeLabel(c, name), changes: [c] }]);
    } else {
      setScenarios(scenarios.map((s) => (s.id === target ? { ...s, changes: [...s.changes, c] } : s)));
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-48">
          <Select label="Change" value={kind} onChange={setKind} options={[
            { value: 'absence', label: 'Absence' }, { value: 'remove_employee', label: 'Remove employee' },
            { value: 'add_employee', label: 'Add employee' }, { value: 'demand_delta', label: 'Change minimum staffing' },
            { value: 'set_fte', label: 'Change FTE' },
          ]} />
        </div>
        {(kind === 'absence' || kind === 'remove_employee' || kind === 'set_fte') && (
          <div className="w-48">
            <Select label="Employee" value={emp} onChange={setEmp} options={p.employees.map((e) => ({ value: e.id, label: e.name }))} />
          </div>
        )}
        {kind === 'absence' && <div className="w-28"><Input label="Days" value={range} onChange={(e) => setRange(e.target.value)} /></div>}
        {(kind === 'set_fte' || kind === 'add_employee') && <div className="w-24"><Input label="FTE" type="number" step={0.05} min={0.05} max={1.5} value={fte} onChange={(e) => setFte(Number(e.target.value) || 1)} /></div>}
        {kind === 'demand_delta' && (
          <>
            <div className="w-40"><Select label="Shift" value={shift} onChange={setShift} options={[{ value: '*', label: 'All shifts' }, ...p.shifts.map((s) => ({ value: s.id, label: s.name }))]} /></div>
            <div className="w-24"><Input label="Change" type="number" value={delta} onChange={(e) => setDelta(Number(e.target.value) || 0)} /></div>
          </>
        )}
        <div className="w-48">
          <Select label="Add to" value={target} onChange={setTarget} options={[{ value: 'new', label: 'New scenario' }, ...scenarios.map((s) => ({ value: s.id, label: s.name }))]} />
        </div>
        <Button size="sm" variant="secondary" icon={<Plus size={13} aria-hidden="true" />} onClick={add} disabled={scenarios.length >= 20 && target === 'new'}>
          Add change
        </Button>
      </div>
      {scenarios.length === 0 ? (
        <p className="text-xs text-fg-muted">No scenarios. Each scenario is solved next to the baseline with the same metrics, e.g. “two people absent for three weeks” or “one more employee”.</p>
      ) : (
        <ul className="flex flex-col gap-2" aria-label="Scenarios">
          {scenarios.map((s) => (
            <li key={s.id} className="rounded-md border border-line p-2">
              <div className="flex items-center gap-2">
                <CommitInput label={`Name of scenario ${s.id}`} value={s.name} className="max-w-sm" onCommit={(v) => setScenarios(scenarios.map((x) => (x.id === s.id ? { ...x, name: v.trim() || x.name } : x)))} />
                <RemoveButton label={`Remove scenario ${s.name}`} onClick={() => setScenarios(scenarios.filter((x) => x.id !== s.id))} />
              </div>
              <ul className="mt-1 list-disc pl-5 text-xs text-fg-muted">
                {s.changes.map((c, i) => <li key={i}>{changeLabel(c, name)}</li>)}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function ScheduleEditor({ body, onChange }: { body: ScheduleModelBody; onChange: (b: ScheduleModelBody) => void }) {
  const [tab, setTab] = useState<Tab>('staff');
  const p = body.problem;
  return (
    <Tabs
      label="Model sections"
      value={tab}
      onChange={setTab}
      items={[
        { value: 'staff', label: `Staff (${p.employees.length})` },
        { value: 'shifts', label: `Shifts (${p.shifts.length})` },
        { value: 'demand', label: `Demand (${p.demand.length})` },
        { value: 'rules', label: 'Rules & fairness' },
        { value: 'scenarios', label: `Scenarios (${body.scenarios.length})` },
      ]}
    >
      <div className="pt-3">
        {tab === 'staff' && <StaffTab body={body} set={onChange} />}
        {tab === 'shifts' && <ShiftsTab body={body} set={onChange} />}
        {tab === 'demand' && <DemandTab body={body} set={onChange} />}
        {tab === 'rules' && <RulesTab body={body} set={onChange} />}
        {tab === 'scenarios' && <ScenariosTab body={body} set={onChange} />}
      </div>
    </Tabs>
  );
}
