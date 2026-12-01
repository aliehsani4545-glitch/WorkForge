/**
 * Change impact of a saved scenario on the saved model: group composition, staffing capacity,
 * rotation frequency, fairness and, for models imported from Excel, the workbook formulas that read
 * the person block. Nothing is solved; every figure says what it is based on.
 */
import { GitCompareArrows } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { FormulaDependent, ScheduleImpactRecord, ScheduleImpactRequest } from '@/api/scheduleImpactTypes';
import type { SchedScenario, SchedulingProblem } from '@/api/schedulingTypes';
import type { Job } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { Badge, Button, Checkbox, ErrorState, Select } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

import { changeLabel } from './ScheduleEditor';
import { Risks } from './ScheduleRunView';
import { fmt } from './scheduleModel';

const KEY = 'impact';
const TITLES: JobTitles = {
  lost: 'Lost track of the impact analysis',
  failed: 'Impact analysis failed',
  startFailed: 'Could not start the impact analysis',
  cancelFailed: 'Cancel request failed',
};

export function impactIdFromJob(job: Job): string | null {
  const r = job.result as { impact_id?: unknown } | null | undefined;
  return r && typeof r.impact_id === 'string' ? r.impact_id : null;
}

const KIND_LABEL: Record<FormulaDependent['kind'], string> = {
  range_ends_at_last_person: 'Range ends at the last person',
  range_extends_past_block: 'Range continues past the block',
  partial_block: 'Range over some people',
  whole_lines: 'Whole column / row',
  per_person_family: 'Per-person formulas',
  specific_person: 'One person',
  indirect: 'Indirect',
};

function BeforeAfter({ b, a, digits = 0 }: { b: number | null | undefined; a: number | null | undefined; digits?: number }) {
  const changed = b !== a;
  return <span className={changed ? 'font-semibold text-fg' : 'text-fg-muted'}>{fmt(b, digits)} → {fmt(a, digits)}</span>;
}

function ImpactView({ rec, problem }: { rec: ScheduleImpactRecord; problem: SchedulingProblem }) {
  const { navigate } = useNavigation();
  const r = rec.report;
  const name = (id: string) => problem.employees.find((e) => e.id === id)?.name ?? id;
  const c = r.capacity;
  const wb = r.workbook;
  const persons = [...r.fairness.persons]
    .filter((p) => p.status !== 'unchanged' || (p.demand_target_before ?? 0) !== (p.demand_target_after ?? 0))
    .sort((x, y) => Math.abs((y.demand_target_after ?? 0) - (y.demand_target_before ?? 0)) - Math.abs((x.demand_target_after ?? 0) - (x.demand_target_before ?? 0)))
    .slice(0, 12);
  return (
    <div className="flex flex-col gap-3 text-xs" data-testid="impact-record">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono">{rec.impact_id}</span>
        <span className="text-fg-muted">{formatDateTime(rec.created_at)} · {r.changes.map((ch) => changeLabel(ch, name)).join('; ')}</span>
      </div>
      <ul className="list-disc pl-5 text-fg" aria-label="Impact summary">{r.summary.map((s) => <li key={s}>{s}</li>)}</ul>
      {r.applied_warnings.length > 0 && <ul className="list-disc pl-5 text-warning">{r.applied_warnings.map((w) => <li key={w}>{w}</li>)}</ul>}

      <section aria-label="Impact risks">
        <h4 className="mb-1 font-semibold text-fg">Consequences</h4>
        <Risks risks={r.risks} />
      </section>

      <section aria-label="Group composition">
        <h4 className="mb-1 font-semibold text-fg">Group composition</h4>
        <p className="text-fg-muted">Teams: {r.composition.teams.map((t) => `${t.team ?? 'no team'} ${t.before} → ${t.after}`).join(' · ') || 'none'}</p>
        {r.composition.qualifications.filter((q) => q.status_after !== 'unused' || q.holders_before !== q.holders_after).length > 0 && (
          <table className="mt-1 w-full text-left">
            <thead><tr className="text-fg-subtle"><th>Qualification</th><th>Holders</th><th>Peak need / day</th><th>Status</th></tr></thead>
            <tbody>
              {r.composition.qualifications.filter((q) => q.status_after !== 'unused' || q.holders_before !== q.holders_after).map((q) => (
                <tr key={q.qualification}>
                  <td>{q.qualification}</td>
                  <td><BeforeAfter b={q.holders_before} a={q.holders_after} /></td>
                  <td>{q.peak_daily_need}</td>
                  <td>{q.status_before === q.status_after ? q.status_after : `${q.status_before} → ${q.status_after}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section aria-label="Staffing capacity">
        <h4 className="mb-1 font-semibold text-fg">Staffing capacity</h4>
        <ul className="list-disc pl-5 text-fg-muted">
          <li>Required shifts <BeforeAfter b={c.required_shifts_before} a={c.required_shifts_after} />; most the staff can work <BeforeAfter b={c.capacity_before} a={c.capacity_after} /> (an upper bound, not a schedule).</li>
          <li>Available person-days <BeforeAfter b={c.available_person_days_before} a={c.available_person_days_after} />; zero-slack cells <BeforeAfter b={c.tight_cells_before} a={c.tight_cells_after} />; impossible cells <BeforeAfter b={c.impossible_cells_before} a={c.impossible_cells_after} />.</li>
        </ul>
      </section>

      <section aria-label="Rotation frequency">
        <h4 className="mb-1 font-semibold text-fg">Rotation frequency</h4>
        <p className="text-[11px] text-fg-subtle">{r.rotation.explanation}</p>
        {r.rotation.items.length === 0 ? <p className="text-fg-muted">No demand to derive a rotation from.</p> : (
          <table className="mt-1 w-full text-left">
            <thead><tr className="text-fg-subtle"><th>Shifts</th><th>Per full-time person / 4 weeks</th><th>Every … weeks</th><th>Eligible FTE</th></tr></thead>
            <tbody>
              {r.rotation.items.map((i) => (
                <tr key={i.key}>
                  <td>{i.label}</td>
                  <td><BeforeAfter b={i.per_fte_per_4_weeks_before} a={i.per_fte_per_4_weeks_after} digits={2} /></td>
                  <td><BeforeAfter b={i.interval_weeks_before} a={i.interval_weeks_after} digits={2} /></td>
                  <td><BeforeAfter b={i.eligible_fte_before} a={i.eligible_fte_after} digits={1} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section aria-label="Fairness impact">
        <h4 className="mb-1 font-semibold text-fg">Fairness</h4>
        <p className="text-fg-muted">Demand target of a full-time person: <BeforeAfter b={r.fairness.target_per_fte_before} a={r.fairness.target_per_fte_after} digits={1} /> weighted hours (from minimum demand).{r.fairness.run_id ? ` Deviations use the loads of run ${r.fairness.run_id}, re-shared after the change.` : ''}</p>
        {r.fairness.run_note && <p className="text-warning">{r.fairness.run_note}</p>}
        {persons.length > 0 && (
          <table className="mt-1 w-full text-left">
            <thead><tr className="text-fg-subtle"><th>Person</th><th>Change</th><th>Target (weighted h)</th>{r.fairness.run_id && <th>Deviation in run</th>}</tr></thead>
            <tbody>
              {persons.map((p) => (
                <tr key={p.employee_id}>
                  <td>{name(p.employee_id)}</td>
                  <td>{p.status}</td>
                  <td><BeforeAfter b={p.demand_target_before} a={p.demand_target_after} digits={1} /></td>
                  {r.fairness.run_id && <td><BeforeAfter b={p.run_deviation_before} a={p.run_deviation_after} digits={1} /></td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section aria-label="Workbook formulas">
        <h4 className="mb-1 font-semibold text-fg">Workbook formulas</h4>
        {wb.status !== 'analysed' ? (
          <p className="text-fg-muted">Not analysed: {wb.reason}</p>
        ) : (
          <>
            <p className="text-fg-muted">{wb.file_name}, sheet {wb.sheet}: person block {wb.person_block} ({wb.person_lines} people, last line {wb.last_person_line}); {wb.formulas_scanned} formulas scanned in {wb.seconds} s.</p>
            {wb.dependents.length > 0 && (
              <table className="mt-1 w-full text-left">
                <thead><tr className="text-fg-subtle"><th>Kind</th><th>Sheet</th><th>Formula cells</th><th>People read</th><th>Example</th></tr></thead>
                <tbody>
                  {wb.dependents.map((d) => (
                    <tr key={`${d.kind}-${d.sheet}-${d.level}`} title={d.explanation}>
                      <td>{KIND_LABEL[d.kind]}{d.kind === 'indirect' ? ` (level ${d.level})` : ''}{d.counts_people ? ' · counts people' : ''}</td>
                      <td>{d.sheet}</td>
                      <td className="tabular-nums">{d.formula_cells}</td>
                      <td className="tabular-nums">{d.kind === 'indirect' ? '–' : d.person_lines_read}</td>
                      <td className="font-mono">{d.example_cell}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <ul className="mt-1 list-disc pl-5 text-fg-subtle">{wb.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            <div><Button size="sm" variant="ghost" onClick={() => navigate('workbook-xray')}>Open Workbook X-Ray</Button></div>
          </>
        )}
      </section>
    </div>
  );
}

export function ImpactPanel({ projectId, modelId, problem, scenarios, runId, dirty }: {
  projectId: string;
  modelId: string;
  problem: SchedulingProblem;
  scenarios: SchedScenario[];
  runId: string | null;
  dirty: boolean;
}) {
  const ready = useBackendStatus().state === 'ready';
  const [scenarioId, setScenarioId] = useState<string>(scenarios[0]?.id ?? '');
  const [useRun, setUseRun] = useState(true);
  const [shownId, setShownId] = useState<string | null>(null);
  const request = useRef<ScheduleImpactRequest | null>(null);
  const impacts = useBackendApi(() => endpoints.listScheduleImpacts(projectId, modelId), [projectId, modelId]);
  const refetch = impacts.refetch;
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    setShownId(impactIdFromJob(job));
    refetch();
  }, [refetch]);
  const startJob = useCallback(() => endpoints.startScheduleImpact(projectId, modelId, request.current!), [projectId, modelId]);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const state = jobs.get(KEY);
  const busy = isKeyedJobActive(state);
  const selected = scenarios.find((s) => s.id === scenarioId) ?? scenarios[0];
  const analyse = () => {
    if (!selected) return;
    request.current = { changes: selected.changes, run_id: useRun && runId ? runId : null, include_workbook: true };
    void jobs.start(KEY);
  };
  const list = impacts.data ?? [];
  const shown = list.find((i) => i.impact_id === shownId) ?? list[0] ?? null;

  return (
    <section aria-label="Change impact" className="flex flex-col gap-2 border-t border-line pt-3">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-fg"><GitCompareArrows size={14} aria-hidden="true" /> Change impact</h3>
      <p className="text-[11px] text-fg-subtle">What a scenario changes before anything is solved: teams and qualifications, capacity, how often weekends and tagged shifts come round, fairness targets and, for models imported from Excel, which workbook formulas read the people. Solve the scenario to see an actual schedule.</p>
      {scenarios.length === 0 ? (
        <p className="text-xs text-fg-muted">Add a scenario in the Scenarios tab (for example one more employee), save the model, then analyse its impact here.</p>
      ) : dirty ? (
        <p className="text-xs text-warning">Save the model first: the analysis uses the saved version.</p>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-64">
            <Select label="Scenario" value={selected?.id ?? ''} onChange={setScenarioId} options={scenarios.map((s) => ({ value: s.id, label: s.name }))} />
          </div>
          {runId && <div className="pb-1.5"><Checkbox label="Use the selected run's loads" checked={useRun} onChange={setUseRun} /></div>}
          {busy ? (
            <AnalyzeProgress name="impact" state={state!} onCancel={() => void jobs.cancel(KEY)} testId="impact-progress" />
          ) : (
            <Button variant="secondary" onClick={analyse} disabled={!ready || !selected}>Analyse impact</Button>
          )}
        </div>
      )}
      {state?.error && !busy && <ErrorState compact title={state.error.title} code={state.error.code} message={state.error.message} status={state.error.status} />}
      {shown && <ImpactView key={shown.impact_id} rec={shown} problem={problem} />}
      {list.length > 1 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-fg-muted">Earlier analyses of this model ({list.length - 1})</summary>
          <ul className="mt-1 flex flex-col gap-1">
            {list.filter((i) => i !== shown).map((i) => (
              <li key={i.impact_id}><button type="button" className="text-left underline" onClick={() => setShownId(i.impact_id)}>{i.impact_id} · {formatDateTime(i.created_at)}</button></li>
            ))}
          </ul>
        </details>
      )}
      {shown && <p className="text-[11px] text-fg-subtle"><Badge tone="neutral">offline</Badge> Deterministic; the workbook is only read.</p>}
    </section>
  );
}
