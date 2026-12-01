/** Results of one schedule run: status, conflicts, risks, fairness, schedule grid, scenarios, resilience. */
import { useState } from 'react';

import type { OptimisationQuality, OptimisationReport, RiskItem, ScheduleResult, ScheduleRun } from '@/api/schedulingTypes';
import { Badge, Tabs, cn } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { SEVERITY_TONE, STATUS_TONE, dayLabel, fmt, isWeekend } from './scheduleModel';

type Tab = 'overview' | 'schedule' | 'fairness' | 'scenarios' | 'resilience';

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md border border-line px-3 py-2" title={hint}>
      <div className="text-[11px] text-fg-muted">{label}</div>
      <div className="text-sm font-semibold text-fg tabular-nums">{value}</div>
    </div>
  );
}

export function Risks({ risks }: { risks: RiskItem[] }) {
  if (risks.length === 0) return <p className="text-xs text-fg-muted">No risks detected by the documented checks.</p>;
  return (
    <ul className="flex flex-col gap-2" aria-label="Risk register">
      {risks.map((r) => (
        <li key={r.id} className="rounded-md border border-line p-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={SEVERITY_TONE[r.severity]}>{r.severity}</Badge>
            <span className="font-medium text-fg">{r.title}</span>
            <span className="text-fg-subtle">{r.id} · {r.kind === 'existing_defect' ? 'existing defect' : 'potential risk'} · {r.category}</span>
          </div>
          <p className="mt-1 text-fg-muted">{r.description}</p>
          {r.evidence.length > 0 && <p className="mt-1 text-fg-subtle">Evidence: {r.evidence.join('; ')}</p>}
          <p className="mt-1 text-fg">Mitigation: {r.mitigation}</p>
        </li>
      ))}
    </ul>
  );
}

const QUALITY_LABEL: Record<OptimisationQuality, string> = {
  proven_optimal: 'proven optimal',
  optimised: 'optimised (not proven optimal)',
  partially_optimised: 'partially optimised (stopped early)',
  not_optimised: 'not fairness-optimised',
};
const QUALITY_TONE: Record<OptimisationQuality, 'success' | 'info' | 'warning' | 'neutral'> = {
  proven_optimal: 'success',
  optimised: 'info',
  partially_optimised: 'warning',
  not_optimised: 'warning',
};
const PHASE_LABEL: Record<string, string> = {
  construction: 'Construction',
  feasibility_search: 'Feasibility search (CP-SAT)',
  local_search: 'Local search',
  cp_sat_polish: 'CP-SAT polish and bound',
};

/** What the optimiser measured: quality label, objective vs proven bound, and each phase. */
function OptimisationPanel({ report }: { report: OptimisationReport }) {
  return (
    <section aria-label="Optimisation report" className="rounded-md border border-line p-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-fg">Fairness optimisation</span>
        <Badge tone={QUALITY_TONE[report.quality]}>{QUALITY_LABEL[report.quality]}</Badge>
        {report.deterministic ? <span className="text-fg-subtle">reproducible with the same input and seed</span>
          : <span className="text-warning">not guaranteed reproducible (a wall-clock guard fired)</span>}
      </div>
      <p className="mt-1 text-fg-muted">{report.explanation}</p>
      <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-4">
        <Stat label="Objective (lower is fairer)" value={fmt(report.objective, 0)} hint="Recomputed from the returned schedule. 10 units = one weighted hour (or one shift) of deviation at weight 1." />
        <Stat label="Proven lower bound" value={report.lower_bound === null ? 'none' : fmt(report.lower_bound, 0)} hint="No schedule can score below this. 'none' = CP-SAT did not produce a bound within the limit." />
        <Stat label="Gap to bound" value={report.gap_percent === null ? 'unknown' : `${fmt(report.gap_percent, 1)} %`} hint="The true optimum lies between the bound and the objective. A large gap often reflects a weak bound, not a poor schedule." />
        {report.construction_objective != null && <Stat label="Before improvement" value={fmt(report.construction_objective, 0)} />}
      </div>
      <table className="mt-2 w-full text-left" aria-label="Optimisation phases">
        <thead><tr className="text-fg-muted"><th className="pr-2 font-medium">Phase</th><th className="pr-2 font-medium">Time</th><th className="pr-2 font-medium">Objective</th><th className="font-medium">Outcome</th></tr></thead>
        <tbody>
          {report.phases.map((ph, i) => (
            <tr key={i} className="align-top">
              <td className="pr-2 text-fg">{PHASE_LABEL[ph.name] ?? ph.name}</td>
              <td className="pr-2 tabular-nums">{fmt(ph.seconds, 2)} s</td>
              <td className="pr-2 tabular-nums">{ph.objective == null ? '–' : fmt(ph.objective, 0)}</td>
              <td className="text-fg-muted">{ph.outcome}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Overview({ result }: { result: ScheduleResult }) {
  const f = result.fairness;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS_TONE[result.status]} dot>{result.status}</Badge>
        <span className="text-xs text-fg-muted">{result.status_explanation}</span>
      </div>
      {result.optimisation && <OptimisationPanel report={result.optimisation} />}
      {result.hard_violations.length > 0 && (
        <div role="alert" className="rounded-md border border-danger p-2 text-xs text-danger">
          Independent re-check found {result.hard_violations.length} hard-rule violation(s). Do not use this schedule.
        </div>
      )}
      {f && (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <Stat label="Assignments" value={String(result.assignments.length)} />
          <Stat label="Mean |deviation| (w·h)" value={fmt(f.mean_abs_deviation)} hint="Average distance from each person's capacity-proportional share" />
          <Stat label="Worst deviation (w·h)" value={fmt(f.max_abs_deviation)} />
          <Stat label="Gini (load per capacity)" value={fmt(f.gini, 3)} hint="0 = perfectly proportional" />
          <Stat label="Weekend gap" value={fmt(f.weekend_gap)} />
          {Object.entries(f.tag_gaps).map(([t, g]) => <Stat key={t} label={`“${t}” gap`} value={fmt(g)} />)}
          <Stat label="Avoided-shift assignments" value={String(f.preference_violations)} />
          {f.changes_from_baseline !== null && <Stat label="Changed vs baseline" value={String(f.changes_from_baseline)} />}
          <Stat label="Zero-slack cells" value={String(result.tight_cells)} />
          <Stat label="Solve time" value={`${fmt(result.wall_time_seconds, 2)} s`} />
        </div>
      )}
      {result.conflicts.length > 0 && (
        <div>
          <h4 className="mb-1 text-xs font-semibold text-fg">Why the hard rules cannot all hold</h4>
          <ul className="list-disc pl-5 text-xs text-fg-muted" aria-label="Conflicts">
            {result.conflicts.map((c, i) => (
              <li key={i}><span className="text-fg-subtle">[{c.source === 'precheck' ? 'pre-check' : 'solver'}]</span> {c.message}</li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-fg-subtle">Solver conflicts are a sufficient set of rules that cannot hold together, not necessarily the smallest one.</p>
        </div>
      )}
      <div>
        <h4 className="mb-1 text-xs font-semibold text-fg">Risk register</h4>
        <Risks risks={result.risks} />
      </div>
      {result.notes.length > 0 && <ul className="text-[11px] text-fg-subtle">{result.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
    </div>
  );
}

function ScheduleGrid({ run, result }: { run: ScheduleRun; result: ScheduleResult }) {
  const p = run.request.problem;
  if (result.assignments.length === 0) return <p className="text-xs text-fg-muted">No schedule to show.</p>;
  const cell = new Map(result.assignments.map((a) => [`${a.employee_id}|${a.day}`, a.shift_id]));
  const days = Array.from({ length: p.days }, (_, d) => d);
  const absent = (empId: string, d: number) => p.employees.find((e) => e.id === empId)?.absences.some((r) => d >= r.from_day && d <= r.to_day);
  const employees = p.employees.filter((e) => result.employees.some((m) => m.employee_id === e.id) || result.assignments.some((a) => a.employee_id === e.id));
  return (
    <div className="overflow-auto" data-testid="schedule-grid">
      <table className="border-collapse text-[11px]">
        <thead>
          <tr>
            <th className="sticky left-0 bg-surface px-2 text-left font-medium text-fg-muted">Employee</th>
            {days.map((d) => (
              <th key={d} className={cn('px-1 font-normal text-fg-muted', isWeekend(p.start_date, d, p.rules.weekend_days) && 'bg-surface-2')}>
                <span className="block whitespace-nowrap">{dayLabel(p.start_date, d).split(' ')[0]}</span>
                <span className="block">{d + 1}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {employees.map((e) => (
            <tr key={e.id} className="border-t border-line/50">
              <th className="sticky left-0 bg-surface px-2 text-left font-medium whitespace-nowrap text-fg">{e.name}</th>
              {days.map((d) => {
                const s = cell.get(`${e.id}|${d}`);
                return (
                  <td key={d} className={cn('min-w-6 px-1 text-center font-mono', isWeekend(p.start_date, d, p.rules.weekend_days) && 'bg-surface-2', s && 'text-fg', !s && absent(e.id, d) && 'text-warning')}>
                    {s ?? (absent(e.id, d) ? '×' : '·')}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-[11px] text-fg-subtle">Codes are shift ids; × = absent; · = off.</p>
    </div>
  );
}

function FairnessTable({ result }: { result: ScheduleResult }) {
  if (result.employees.length === 0) return <p className="text-xs text-fg-muted">No metrics without a schedule.</p>;
  const tags = Object.keys(result.employees[0]!.tag_counts);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs" aria-label="Fairness per employee">
        <thead>
          <tr className="text-left text-fg-muted">
            {['Employee', 'Team', 'FTE', 'Avail. days', 'Shifts', 'Hours', 'Load (w·h)', 'Fair share', 'Deviation', 'Weekend', ...tags, 'Longest run'].map((h) => (
              <th key={h} className="border-b border-line px-1 py-1 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {result.employees.map((m) => (
            <tr key={m.employee_id} className="border-b border-line/50 tabular-nums">
              <td className="px-1 py-0.5 text-fg">{m.name}</td>
              <td className="px-1">{m.team ?? '—'}</td>
              <td className="px-1">{fmt(m.fte, 2)}</td>
              <td className="px-1">{m.available_days}</td>
              <td className="px-1">{m.shifts}</td>
              <td className="px-1">{fmt(m.hours)}</td>
              <td className="px-1">{fmt(m.weighted_load)}</td>
              <td className="px-1">{fmt(m.target_load)}</td>
              <td className={cn('px-1', Math.abs(m.deviation) > 0.15 * Math.max(m.target_load, 1) ? 'text-warning' : 'text-fg-muted')}>{m.deviation > 0 ? '+' : ''}{fmt(m.deviation)}</td>
              <td className="px-1">{m.weekend_shifts} / {fmt(m.weekend_target)}</td>
              {tags.map((t) => <td key={t} className="px-1">{m.tag_counts[t]}</td>)}
              <td className="px-1">{m.longest_run}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-[11px] text-fg-subtle">Fair share = assigned workload plus counted history, shared by FTE × available days (history is excluded from the share column). w·h = hours × intensity.</p>
    </div>
  );
}

function Scenarios({ run }: { run: ScheduleRun }) {
  if (run.scenarios.length === 0) return <p className="text-xs text-fg-muted">This run had no scenarios.</p>;
  const rows = [{ name: 'Baseline', warnings: [] as string[], result: run.baseline }, ...run.scenarios.map((s) => ({ name: s.name, warnings: s.warnings, result: s.result }))];
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs" aria-label="Scenario comparison">
        <thead>
          <tr className="text-left text-fg-muted">
            {['Scenario', 'Status', 'Assignments', 'Mean |dev|', 'Worst dev', 'Gini', 'Weekend gap', 'Conflicts', 'Critical/high risks'].map((h) => (
              <th key={h} className="border-b border-line px-1 py-1 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-b border-line/50 tabular-nums">
              <td className="px-1 py-1 text-fg">
                {r.name}
                {r.warnings.map((w, i) => <span key={i} className="block text-[11px] text-warning">{w}</span>)}
              </td>
              <td className="px-1"><Badge tone={STATUS_TONE[r.result.status]}>{r.result.status}</Badge></td>
              <td className="px-1">{r.result.assignments.length}</td>
              <td className="px-1">{fmt(r.result.fairness?.mean_abs_deviation)}</td>
              <td className="px-1">{fmt(r.result.fairness?.max_abs_deviation)}</td>
              <td className="px-1">{fmt(r.result.fairness?.gini, 3)}</td>
              <td className="px-1">{fmt(r.result.fairness?.weekend_gap)}</td>
              <td className="px-1">{r.result.conflicts.length}</td>
              <td className="px-1">{r.result.risks.filter((x) => x.severity === 'critical' || x.severity === 'high').length}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.filter((r) => r.result.status === 'infeasible').map((r) => (
        <div key={r.name} className="mt-2 text-xs">
          <span className="font-medium text-fg">{r.name}:</span>
          <ul className="list-disc pl-5 text-fg-muted">{r.result.conflicts.slice(0, 8).map((c, i) => <li key={i}>{c.message}</li>)}</ul>
        </div>
      ))}
    </div>
  );
}

function Resilience({ run }: { run: ScheduleRun }) {
  if (!run.resilience) return <p className="text-xs text-fg-muted">Resilience analysis was not requested for this run.</p>;
  const critical = run.resilience.filter((r) => r.feasible_without === false);
  return (
    <div className="flex flex-col gap-2 text-xs">
      <p className="text-fg-muted">Each employee removed for the whole horizon, then checked for feasibility (no objective).</p>
      <p className="text-fg">{critical.length === 0 ? 'No single absence makes the plan infeasible.' : `${critical.length} key person(s): without them no valid schedule exists.`}</p>
      <ul className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3" aria-label="Resilience">
        {run.resilience.map((r) => (
          <li key={r.employee_id} className="flex items-center gap-2">
            <Badge tone={r.feasible_without === false ? 'danger' : r.feasible_without ? 'success' : 'warning'}>
              {r.feasible_without === false ? 'critical' : r.feasible_without ? 'covered' : 'undecided'}
            </Badge>
            <span className="text-fg">{r.name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ScheduleRunView({ run }: { run: ScheduleRun }) {
  const [tab, setTab] = useState<Tab>('overview');
  return (
    <div className="flex flex-col gap-2" data-testid="schedule-run-view">
      <p className="text-[11px] text-fg-subtle">
        {run.problem_name} · {formatDateTime(run.created_at)} · fingerprint <span className="font-mono">{run.problem_fingerprint.slice(0, 12)}</span> · seed {run.request.solver.random_seed} · {run.request.solver.workers} worker(s)
      </p>
      <Tabs label="Run results" value={tab} onChange={setTab} items={[
        { value: 'overview', label: 'Overview' },
        { value: 'schedule', label: 'Schedule' },
        { value: 'fairness', label: 'Fairness' },
        { value: 'scenarios', label: `Scenarios (${run.scenarios.length})` },
        { value: 'resilience', label: 'Resilience' },
      ]}>
        <div className="pt-3">
          {tab === 'overview' && <Overview result={run.baseline} />}
          {tab === 'schedule' && <ScheduleGrid run={run} result={run.baseline} />}
          {tab === 'fairness' && <FairnessTable result={run.baseline} />}
          {tab === 'scenarios' && <Scenarios run={run} />}
          {tab === 'resilience' && <Resilience run={run} />}
        </div>
      </Tabs>
    </div>
  );
}
