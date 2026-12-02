/** Simulation results: percentile tables, histograms, fan/time charts, tornado, scenario comparison, findings. */
import { useState } from 'react';

import type { AnalysisResultWithPayload, Finding } from '@/api/resultsTypes';
import type { ParametricResult, QueueResult, ShortStats, SimulationPayload, StaffingResult } from '@/api/simulationTypes';
import { Badge, KeyValueList, Panel, Select } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { FanChart, HistogramChart, TornadoChart } from './charts';
import { fmt, pct } from './simModel';

const TH = 'border-b border-line px-2 py-1 text-left text-[11px] font-semibold uppercase tracking-wide text-fg-subtle';
const TD = 'border-b border-line px-2 py-1 text-[12px] tabular-nums';

function Disclaimer() {
  return (
    <p className="rounded-md border border-warning/40 bg-warning-soft px-3 py-2 text-xs text-fg" data-testid="sim-disclaimer">
      Simulated outcomes describe the model under the stated assumptions and seed. They are not forecasts or guaranteed future events; a
      share of runs is a simulated frequency under these assumptions, not a probability of a real event.
    </p>
  );
}

function Findings({ findings }: { findings: Finding[] }) {
  const groups: Array<[string, Finding['finding_class'][]]> = [
    ['Assumptions', ['assumption']],
    ['Calculations (deterministic and simulated)', ['calculation', 'fact']],
    ['Limitations', ['limitation', 'inference', 'unverified', 'recommendation']],
  ];
  return (
    <Panel title="Assumptions, calculations and limitations">
      <div className="flex flex-col gap-3">
        {groups.map(([title, classes]) => {
          const list = findings.filter((f) => classes.includes(f.finding_class));
          if (list.length === 0) return null;
          return (
            <section key={title} aria-label={title}>
              <h3 className="mb-1 text-xs font-semibold text-fg">{title}</h3>
              <ul className="flex list-disc flex-col gap-0.5 pl-5 text-xs text-fg-muted">
                {list.map((f) => (
                  <li key={f.id} className={f.severity === 'high' || f.severity === 'medium' ? 'text-warning' : undefined}>{f.statement}</li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
    </Panel>
  );
}

function band(s: ShortStats): string {
  return `${fmt(s.p50)} [${fmt(s.p5)} – ${fmt(s.p95)}]`;
}

// ---------------------------------------------------------------- parametric
function ParametricView({ p }: { p: ParametricResult }) {
  const outputs = p.scenarios[0]!.outputs.map((o) => o.output);
  const [output, setOutput] = useState(p.primary_output);
  const [scenario, setScenario] = useState('base');
  const mc = p.mode === 'monte_carlo';
  const baseOut = p.scenarios[0]!.outputs.find((o) => o.output === output)!;
  const sc = p.scenarios.find((s) => s.scenario_id === scenario) ?? p.scenarios[0]!;
  const scOut = sc.outputs.find((o) => o.output === output)!;
  const primaryBase = p.scenarios[0]!.outputs.find((o) => o.output === p.primary_output)!;
  return (
    <div className="flex flex-col gap-3" data-testid="parametric-result">
      <div className="grid grid-cols-2 gap-2 sm:w-1/2">
        <Select label="Output" value={output} onChange={setOutput} options={outputs.map((o) => ({ value: o, label: o }))} />
        <Select label="Scenario for the histogram" value={sc.scenario_id} onChange={setScenario} options={p.scenarios.map((s) => ({ value: s.scenario_id, label: s.name }))} />
      </div>
      <p className="font-mono text-xs text-fg-muted">{output} = {p.formulas[output]}</p>
      <Panel title="Scenario comparison" subtitle={mc ? `${p.runs.toLocaleString()} runs, seed ${p.seed}; every scenario uses the same draws` : 'Deterministic: every input at its base value'} flush>
        <div className="overflow-auto">
          <table className="w-full border-collapse" aria-label="Scenario comparison">
            <thead>
              <tr>
                <th className={TH}>Scenario</th>
                <th className={TH}>At base values</th>
                {mc && <><th className={TH}>Mean</th><th className={TH}>SD</th><th className={TH}>P5</th><th className={TH}>P50</th><th className={TH}>P95</th><th className={TH}>Share beyond threshold</th><th className={TH}>Not computable</th><th className={TH}>P50 vs baseline</th></>}
                {!mc && <th className={TH}>vs baseline</th>}
              </tr>
            </thead>
            <tbody>
              {p.scenarios.map((s) => {
                const o = s.outputs.find((x) => x.output === output)!;
                const st = o.stats;
                const diff = mc
                  ? st?.p50 != null && baseOut.stats?.p50 != null ? st.p50 - baseOut.stats.p50 : null
                  : o.deterministic != null && baseOut.deterministic != null ? o.deterministic - baseOut.deterministic : null;
                return (
                  <tr key={s.scenario_id}>
                    <td className={TD}>
                      {s.name} <Badge tone={s.kind === 'worst' || s.kind === 'stress' ? 'warning' : s.kind === 'best' ? 'success' : 'neutral'}>{s.kind}</Badge>
                    </td>
                    <td className={TD}>{fmt(o.deterministic)}</td>
                    {mc && st && <><td className={TD}>{fmt(st.mean)}</td><td className={TD}>{fmt(st.sd)}</td><td className={TD}>{fmt(st.p5)}</td><td className={TD}>{fmt(st.p50)}</td><td className={TD}>{fmt(st.p95)}</td><td className={TD}>{pct(st.threshold_share)}</td><td className={TD}>{st.undefined}</td></>}
                    <td className={TD}>{s.scenario_id === 'base' ? '—' : diff === null ? 'n/a' : `${diff > 0 ? '+' : ''}${fmt(diff)}`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      {mc && scOut.histogram && (
        <Panel title={`Distribution of ${output}: ${sc.name}`}>
          <HistogramChart hist={scOut.histogram} label={`${output} (${sc.name})`} markers={[
            { value: scOut.stats?.p5 ?? null, label: 'P5' },
            { value: scOut.stats?.p50 ?? null, label: 'P50' },
            { value: scOut.stats?.p95 ?? null, label: 'P95' },
          ]} />
        </Panel>
      )}
      {p.tornado && (
        <Panel title={`Sensitivity of ${p.primary_output} (one input at a time)`} subtitle="Blue: input at its low value; orange: at its high value; line: base">
          <TornadoChart bars={p.tornado} base={primaryBase.deterministic} output={p.primary_output} />
        </Panel>
      )}
      {p.sweep && (
        <Panel title={`Parameter sweep of ${p.sweep.variable}`}>
          <FanChart
            label={`Sweep of ${p.sweep.variable}`}
            xLabel={p.sweep.variable}
            yLabel={p.sweep.output}
            lineLabel="other inputs at base values"
            points={p.sweep.points.map((pt) => ({ x: pt.value, p5: pt.p5, p50: pt.p50, p95: pt.p95, line: pt.deterministic }))}
          />
        </Panel>
      )}
      <Panel title="Inputs" flush>
        <table className="w-full border-collapse" aria-label="Simulation inputs">
          <thead><tr><th className={TH}>Input</th><th className={TH}>Distribution</th><th className={TH}>Base</th><th className={TH}>Sensitivity range</th></tr></thead>
          <tbody>
            {p.variables.map((v) => (
              <tr key={v.name}>
                <td className={TD}><span className="font-mono">{v.name}</span>{v.label !== v.name && <span className="text-fg-muted"> · {v.label}</span>}</td>
                <td className={TD}>{v.distribution}</td>
                <td className={TD}>{fmt(v.base)} {v.unit ?? ''}</td>
                <td className={TD}>{fmt(v.low)} to {fmt(v.high)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- staffing
function StaffingView({ p }: { p: StaffingResult }) {
  const [sid, setSid] = useState(p.outcomes[0]!.scenario_id);
  const o = p.outcomes.find((x) => x.scenario_id === sid) ?? p.outcomes[0]!;
  return (
    <div className="flex flex-col gap-3" data-testid="staffing-result">
      <KeyValueList items={[
        { label: 'Schedule', value: `${p.problem_name} (run ${p.run_id}${p.schedule_scenario_id ? `, scenario ${p.schedule_scenario_id}` : ''})` },
        { label: 'Size', value: `${p.employees} people, ${p.days} days, ${p.scheduled_assignments} assignments, ${p.required_slots} required slots` },
        { label: 'Source schedule shortfall', value: `${p.baseline_shortfall_slots} slot(s) (independent validator)` },
        { label: 'Runs', value: `${p.runs.toLocaleString()} (seed ${p.seed}), replacement: ${p.replacement === 'none' ? 'none' : 'greedy call-in of idle staff'}` },
      ]} />
      <Panel title="Scenario comparison: uncovered staff slots" subtitle="Median [P5 – P95] over simulated runs" flush>
        <div className="overflow-auto">
          <table className="w-full border-collapse" aria-label="Staffing scenario comparison">
            <thead>
              <tr>
                <th className={TH}>Scenario</th><th className={TH}>Before random absences</th><th className={TH}>Uncovered slots</th><th className={TH}>Mean</th>
                <th className={TH}>Max</th><th className={TH}>Share of runs with a shortfall</th><th className={TH}>Absences (mean)</th><th className={TH}>Call-ins (mean)</th><th className={TH}>Validator</th>
              </tr>
            </thead>
            <tbody>
              {p.outcomes.map((x) => (
                <tr key={x.scenario_id}>
                  <td className={TD}>{x.name}</td>
                  <td className={TD}>{x.deterministic_uncovered}</td>
                  <td className={TD}>{band(x.uncovered_slots)}</td>
                  <td className={TD}>{fmt(x.uncovered_slots.mean)}</td>
                  <td className={TD}>{fmt(x.uncovered_slots.maximum)}</td>
                  <td className={TD}>{pct(x.share_runs_with_shortfall)}</td>
                  <td className={TD}>{fmt(x.absences.mean)}</td>
                  <td className={TD}>{fmt(x.replacements.mean)}</td>
                  <td className={TD}>{x.validated_samples ? `${x.validator_rule_violations} new violation(s) in ${x.validated_samples} checked` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <div className="sm:w-1/3">
        <Select label="Scenario details" value={o.scenario_id} onChange={setSid} options={p.outcomes.map((x) => ({ value: x.scenario_id, label: x.name }))} />
      </div>
      <Panel title={`Uncovered slots per day: ${o.name}`}>
        <FanChart label={`Uncovered slots per day (${o.name})`} xLabel="day" yLabel="uncovered slots" step
          points={o.by_day.map((d) => ({ x: d.day + 1, p5: d.p5, p50: d.p50, p95: d.p95, line: d.mean_uncovered }))} lineLabel="mean" />
      </Panel>
      <Panel title={`Distribution of total uncovered slots: ${o.name}`}>
        <HistogramChart hist={o.histogram} label={`Uncovered slots (${o.name})`} markers={[{ value: o.uncovered_slots.p95, label: 'P95', tone: 'danger' }]} />
      </Panel>
      <Panel title="Most affected shifts" flush>
        {o.worst_cells.length === 0 ? <p className="p-3 text-xs text-fg-muted">No shift was ever short in this scenario.</p> : (
          <table className="w-full border-collapse" aria-label="Most affected shifts">
            <thead><tr><th className={TH}>Day</th><th className={TH}>Shift</th><th className={TH}>Required</th><th className={TH}>Scheduled</th><th className={TH}>Mean shortfall</th><th className={TH}>Share of runs short</th></tr></thead>
            <tbody>
              {o.worst_cells.map((c) => (
                <tr key={`${c.day}-${c.shift_id}`}>
                  <td className={TD}>{c.day + 1}</td><td className={TD}>{c.shift_id}</td><td className={TD}>{c.required}</td><td className={TD}>{c.scheduled}</td>
                  <td className={TD}>{fmt(c.mean_shortfall)}</td><td className={TD}>{pct(c.share_runs_short)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- queue
const QUEUE_COLS = ['mean_wait', 'p95_wait', 'utilisation', 'max_backlog', 'end_backlog', 'completed'];

function QueueView({ p }: { p: QueueResult }) {
  const [sid, setSid] = useState('base');
  const o = p.outcomes.find((x) => x.scenario_id === sid) ?? p.outcomes[0]!;
  const labels = Object.fromEntries(p.outcomes[0]!.kpis.map((k) => [k.key, k]));
  const show = (key: string, s: ShortStats) => (labels[key]?.unit === 'share' ? `${pct(s.p50)} [${pct(s.p5)} – ${pct(s.p95)}]` : band(s));
  return (
    <div className="flex flex-col gap-3" data-testid="queue-result">
      <Panel title="Scenario comparison" subtitle={`Median [P5 – P95] over ${p.replications} replications (seed ${p.seed}); times in ${p.time_unit}`} flush>
        <div className="overflow-auto">
          <table className="w-full border-collapse" aria-label="Queue scenario comparison">
            <thead><tr><th className={TH}>Scenario</th>{QUEUE_COLS.map((k) => <th key={k} className={TH}>{labels[k]?.label ?? k}</th>)}</tr></thead>
            <tbody>
              {p.outcomes.map((x) => {
                const kp = Object.fromEntries(x.kpis.map((k) => [k.key, k]));
                return (
                  <tr key={x.scenario_id}>
                    <td className={TD}>{x.name}</td>
                    {QUEUE_COLS.map((k) => <td key={k} className={TD}>{kp[k] ? show(k, kp[k].stats) : 'n/a'}</td>)}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>
      <div className="sm:w-1/3">
        <Select label="Scenario details" value={o.scenario_id} onChange={setSid} options={p.outcomes.map((x) => ({ value: x.scenario_id, label: x.name }))} />
      </div>
      <Panel title={`Backlog over time: ${o.name}`}>
        <FanChart label={`Waiting jobs over time (${o.name})`} xLabel={p.time_unit} yLabel="waiting jobs" lineLabel="servers available"
          points={o.over_time.map((t) => ({ x: t.time, p5: t.backlog_p5, p50: t.backlog_p50, p95: t.backlog_p95, line: t.servers }))} />
      </Panel>
      <Panel title={`Utilisation over time: ${o.name}`} subtitle="Mean busy share of available server time per interval (n/a when no server is available)">
        <FanChart label={`Utilisation over time (${o.name})`} xLabel={p.time_unit} yLabel="utilisation" lineLabel="mean utilisation" step
          points={o.over_time.map((t) => ({ x: t.time, p5: null, p50: null, p95: null, line: t.utilisation_mean }))} />
      </Panel>
      <Panel title={`Waiting times of started jobs: ${o.name}`} subtitle="Jobs still waiting at the horizon are censored and not included">
        <HistogramChart hist={o.wait_histogram} label={`Wait (${o.name})`} />
        <table className="mt-2 w-full border-collapse" aria-label="Waits per class">
          <thead><tr><th className={TH}>Class</th><th className={TH}>Mean wait</th><th className={TH}>P50</th><th className={TH}>P95</th><th className={TH}>Max</th></tr></thead>
          <tbody>
            {Object.entries(o.class_waits).map(([name, s]) => (
              <tr key={name}><td className={TD}>{name}</td><td className={TD}>{fmt(s.mean)}</td><td className={TD}>{fmt(s.p50)}</td><td className={TD}>{fmt(s.p95)}</td><td className={TD}>{fmt(s.maximum)}</td></tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}

export function ResultView({ data }: { data: AnalysisResultWithPayload<SimulationPayload> }) {
  const r = data.result;
  const p = data.payload;
  return (
    <div className="flex flex-col gap-3" data-testid="sim-result-view">
      <Panel title={r.title} subtitle={r.summary ?? undefined} actions={<Badge tone={r.status === 'completed' ? 'success' : 'warning'}>{r.status}</Badge>}>
        <div className="flex flex-col gap-2">
          <KeyValueList items={[
            { label: 'Result', value: r.id, mono: true },
            { label: 'Created', value: formatDateTime(r.created_at) },
            { label: 'Seed', value: String(r.provenance.seed ?? 'none') },
            { label: 'Input fingerprint', value: r.provenance.input_fingerprint.slice(0, 16), mono: true },
            { label: 'Reproducible', value: r.provenance.deterministic ? 'Yes: the same model and seed give the same result' : 'No' },
          ]} />
          <Disclaimer />
        </div>
      </Panel>
      {p.kind === 'parametric' && <ParametricView p={p} />}
      {p.kind === 'staffing' && <StaffingView p={p} />}
      {p.kind === 'queue' && <QueueView p={p} />}
      <Findings findings={r.findings} />
    </div>
  );
}
