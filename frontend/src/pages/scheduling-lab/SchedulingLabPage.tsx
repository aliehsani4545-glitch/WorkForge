/**
 * Scheduling Lab: build a staffing model, check it, solve it with WorkForge's local
 * CP-SAT engine, compare scenarios and inspect fairness and risks. Everything runs
 * on the local backend; nothing leaves the machine.
 */
import { CalendarClock, FileSpreadsheet, FolderKanban, Play, Plus, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ErrorBody, Job, Project } from '@/api/types';
import type { PrecheckReport, ScheduleModel, ScheduleModelBody } from '@/api/schedulingTypes';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, Checkbox, EmptyState, ErrorState, LoadingState, Panel, Select, cn } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from '@/pages/file-explorer/ProjectPicker';
import { errorMessages } from '@/pages/rule-builder/ruleModel';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { ExportBar } from '@/components/export/ExportButton';

import { ExportPanel } from './ExportPanel';
import { ImpactPanel } from './ImpactPanel';
import { ImportPanel } from './ImportPanel';
import { ScheduleEditor } from './ScheduleEditor';
import { ScheduleRunView } from './ScheduleRunView';
import { STATUS_TONE, blankProblem, bodyFromProblem, fmt, scheduleRunIdFromJob } from './scheduleModel';

const RUN_KEY = 'solve';
const RUN_TITLES: JobTitles = {
  lost: 'Lost track of the solve',
  failed: 'Solve failed',
  startFailed: 'Could not start the solve',
  cancelFailed: 'Cancel request failed',
};
type ApiError = ErrorBody & { status: number };

function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function errorDetails(e: ApiError): string {
  const list = errorMessages(e).slice(0, 5);
  return list.length ? `${e.message}: ${list.join('; ')}` : e.message;
}

function PrecheckView({ report }: { report: PrecheckReport }) {
  return (
    <div className="flex flex-col gap-1 text-xs" data-testid="precheck-result">
      <p className="text-fg">
        {report.conflicts.length === 0 ? 'No necessary condition is violated.' : `${report.conflicts.length} conflict(s) make the model infeasible:`}{' '}
        <span className="text-fg-muted">Required shifts {report.total_required_shifts}; upper bound on coverable shifts {report.total_available_shift_capacity}; zero-slack cells {report.tight_cells}.</span>
      </p>
      {report.conflicts.length > 0 && <ul className="list-disc pl-5 text-danger">{report.conflicts.slice(0, 10).map((c, i) => <li key={i}>{c.message}</li>)}</ul>}
      {report.risks.filter((r) => r.category !== 'feasibility').map((r) => <p key={r.id} className="text-warning">{r.title}: {r.description}</p>)}
      <p className="text-[11px] text-fg-subtle">Pre-checks are necessary conditions only; the solver decides feasibility.</p>
    </div>
  );
}

function SchedulingProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const models = useBackendApi(() => endpoints.listScheduleModels(project.id), [project.id]);
  const runs = useBackendApi(() => endpoints.listScheduleRuns(project.id), [project.id]);
  const [draft, setDraft] = useState<ScheduleModelBody | null>(null);
  const [modelId, setModelId] = useState<string | null>(null);
  const [version, setVersion] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<{ title: string; e: ApiError } | null>(null);
  const [precheck, setPrecheck] = useState<PrecheckReport | null>(null);
  const [timeLimit, setTimeLimit] = useState('10');
  const [resilience, setResilience] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [source, setSource] = useState<ScheduleModel['source']>(null);
  const request = useRef<ScheduleModelBody | null>(null);

  const run = useBackendApi(() => endpoints.getScheduleRun(project.id, runId ?? ''), [project.id, runId], { enabled: runId !== null });
  const currentRun = run.data && run.data.id === runId ? run.data : undefined;

  const refetchRuns = runs.refetch;
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    const id = scheduleRunIdFromJob(job);
    if (id) setRunId(id);
    refetchRuns();
  }, [refetchRuns]);
  const startJob = useCallback(() => {
    const body = request.current!;
    return endpoints.startScheduleRun(project.id, {
      problem: body.problem,
      scenarios: body.scenarios,
      solver: { time_limit_seconds: Number(timeLimit), random_seed: 0, workers: 1 },
      analyze_resilience: resilience,
    });
  }, [project.id, timeLimit, resilience]);
  const jobs = useKeyedJobs(startJob, onFinished, RUN_TITLES);
  const jobState = jobs.get(RUN_KEY);
  const solving = isKeyedJobActive(jobState);

  const edit = (b: ScheduleModelBody) => {
    setDraft(b);
    setDirty(true);
    setPrecheck(null);
  };
  const openNew = async (fromExample: boolean) => {
    setError(null);
    if (fromExample) {
      setBusy('example');
      const r = await endpoints.schedulingExample();
      setBusy(null);
      if (!r.ok) return setError({ title: 'Could not load the example', e: { ...r.error, status: r.status } });
      setDraft(bodyFromProblem(r.data));
    } else {
      setDraft(bodyFromProblem(blankProblem(todayIso())));
    }
    setModelId(null);
    setVersion(null);
    setSource(null);
    setDirty(true);
    setPrecheck(null);
  };
  const openModel = async (id: string) => {
    setError(null);
    setBusy('open');
    const r = await endpoints.getScheduleModel(project.id, id);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not open the model', e: { ...r.error, status: r.status } });
    setDraft({ name: r.data.name, problem: r.data.problem, scenarios: r.data.scenarios });
    setSource(r.data.source ?? null);
    setModelId(r.data.id);
    setVersion(r.data.version);
    setDirty(false);
    setPrecheck(null);
  };
  const save = async () => {
    if (!draft) return;
    setError(null);
    setBusy('save');
    const body = { ...draft, name: draft.problem.name };
    const r = modelId ? await endpoints.updateScheduleModel(project.id, modelId, body, version ?? undefined) : await endpoints.createScheduleModel(project.id, body);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not save the model', e: { ...r.error, status: r.status } });
    setModelId(r.data.id);
    setVersion(r.data.version);
    setDirty(false);
    models.refetch();
  };
  const remove = async () => {
    if (!modelId || !window.confirm('Delete this scheduling model? Past runs keep their own copy.')) return;
    setBusy('delete');
    const r = await endpoints.deleteScheduleModel(project.id, modelId);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not delete the model', e: { ...r.error, status: r.status } });
    setDraft(null);
    setModelId(null);
    models.refetch();
  };
  const check = async () => {
    if (!draft) return;
    setError(null);
    setBusy('precheck');
    const r = await endpoints.schedulingPrecheck(draft.problem);
    setBusy(null);
    if (!r.ok) return setError({ title: 'The model is not valid', e: { ...r.error, status: r.status } });
    setPrecheck(r.data);
  };
  const solve = () => {
    if (!draft) return;
    setError(null);
    request.current = draft;
    void jobs.start(RUN_KEY);
  };

  return (
    <div className="grid gap-3 xl:grid-cols-[240px_1fr]">
      <Panel title="Models" flush actions={
        <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} onClick={() => void openNew(false)} disabled={!ready}>New</Button>
      }>
        <div className="flex flex-col gap-2 p-2">
          <Button size="sm" variant="secondary" onClick={() => void openNew(true)} loading={busy === 'example'} disabled={!ready}>
            Load example (20 people, 4 weeks)
          </Button>
          <Button size="sm" variant="secondary" icon={<FileSpreadsheet size={13} aria-hidden="true" />} onClick={() => setImporting(true)} disabled={!ready}>
            Import from Excel
          </Button>
          <QueryView state={models} resource="models" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No saved models.</p>}>
            {(list) => (
              <ul className="flex flex-col gap-1" aria-label="Scheduling models">
                {list.map((m) => (
                  <li key={m.id}>
                    <button type="button" onClick={() => void openModel(m.id)} aria-current={m.id === modelId ? 'true' : undefined}
                      className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', m.id === modelId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                      <span className="block font-medium text-fg">{m.name}</span>
                      <span className="block text-fg-muted">{m.employees} staff · {m.shifts} shifts · {m.days} days · v{m.version}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </QueryView>
        </div>
      </Panel>

      <div className="flex min-w-0 flex-col gap-3">
        {error && <ErrorState compact title={error.title} code={error.e.code} message={errorDetails(error.e)} status={error.e.status} />}
        {importing ? (
          <ImportPanel projectId={project.id} onClose={() => setImporting(false)}
            onImported={(id) => { setImporting(false); models.refetch(); void openModel(id); }} />
        ) : !draft ? (
          <Panel>
            <EmptyState icon={CalendarClock} title="No model open"
              description="Open a saved model, start a new one, or load the example. WorkForge models staff, shifts, demand, hard rules and a fairness policy, then solves it locally with a deterministic optimiser." />
          </Panel>
        ) : (
          <Panel
            title={draft.problem.name}
            subtitle={<>{modelId ? `Saved model v${version}` : 'Not saved'}{dirty && <Badge tone="warning" className="ml-2">unsaved changes</Badge>}{modelId && source && <span className="ml-2" data-testid="model-source">· imported from {source.file_name}, sheet {source.sheet} {source.range} (SHA-256 {source.sha256.slice(0, 12)}…)</span>}</>}
            actions={
              <>
                {modelId && <Button size="icon" variant="ghost" aria-label="Delete model" onClick={() => void remove()} disabled={busy !== null}><Trash2 size={14} aria-hidden="true" /></Button>}
                <Button size="sm" variant="secondary" icon={<Save size={13} aria-hidden="true" />} onClick={() => void save()} loading={busy === 'save'} disabled={!ready || draft.problem.employees.length === 0}>Save</Button>
              </>
            }
          >
            <div className="flex flex-col gap-3">
              <ScheduleEditor body={draft} onChange={edit} />
              <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3">
                <Button variant="secondary" icon={<ShieldCheck size={14} aria-hidden="true" />} onClick={() => void check()} loading={busy === 'precheck'} disabled={!ready || draft.problem.employees.length === 0}>
                  Pre-check
                </Button>
                <div className="w-36">
                  <Select label="Time limit" value={timeLimit} onChange={setTimeLimit} options={[
                    { value: '5', label: '5 s' }, { value: '10', label: '10 s' }, { value: '30', label: '30 s' }, { value: '60', label: '60 s' }, { value: '180', label: '3 min' },
                  ]} />
                </div>
                <div className="pb-1.5"><Checkbox label="Resilience (re-solve without each person)" checked={resilience} onChange={setResilience} /></div>
                {solving ? (
                  <AnalyzeProgress name="schedule" state={jobState!} onCancel={() => void jobs.cancel(RUN_KEY)} testId="solve-progress" />
                ) : (
                  <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={solve} disabled={!ready || draft.problem.employees.length === 0}>
                    Solve{draft.scenarios.length ? ` + ${draft.scenarios.length} scenario(s)` : ''}
                  </Button>
                )}
              </div>
              {jobState?.error && !solving && <ErrorState compact title={jobState.error.title} code={jobState.error.code} message={errorDetails(jobState.error)} status={jobState.error.status} />}
              {jobState?.job?.status === 'cancelled' && !jobState.error && <p className="text-xs text-warning">Solve cancelled; nothing was stored.</p>}
              {precheck && <PrecheckView report={precheck} />}
              {modelId && <ImpactPanel key={modelId} projectId={project.id} modelId={modelId} problem={draft.problem} scenarios={draft.scenarios} runId={runId} dirty={dirty} />}
              <p className="text-[11px] text-fg-subtle">Deterministic: fixed seed and fixed work budgets. Each solve builds a schedule that meets every hard rule, improves fairness with a seeded local search, then lets CP-SAT try to improve it and compute a proven lower bound, all within the time limit (baseline and each scenario). The result says how far fairness was optimised: “proven optimal” only when CP-SAT proves it, otherwise the objective, the bound and the gap between them. If no valid schedule is found the run is labelled not fairness-optimised. Solving never changes your files.</p>
            </div>
          </Panel>
        )}

        <div className="grid gap-3 xl:grid-cols-[240px_1fr]">
          <Panel title="Run history" flush>
            <div className="max-h-[520px] overflow-auto p-2">
              <QueryView state={runs} resource="runs" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No runs yet.</p>}>
                {(list) => (
                  <ul className="flex flex-col gap-1" aria-label="Schedule runs">
                    {list.map((r) => (
                      <li key={r.id}>
                        <button type="button" onClick={() => setRunId(r.id)} aria-current={r.id === runId ? 'true' : undefined}
                          className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', r.id === runId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                          <span className="flex items-center gap-1.5 font-medium text-fg"><Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>{formatDateTime(r.created_at)}</span>
                          <span className="block text-fg-muted">{r.problem_name} · {r.scenario_count} scen. · worst dev {fmt(r.max_abs_deviation)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </QueryView>
            </div>
          </Panel>
          <Panel title="Run results">
            {runId === null ? (
              <EmptyState compact icon={CalendarClock} title="No run selected" description="Solve a model or pick a run from the history." />
            ) : run.error ? (
              <ErrorState compact title="Could not load the run" code={run.error.code} message={run.error.message} status={run.errorStatus} onRetry={run.refetch} />
            ) : currentRun ? (
              <>
                <ExportBar projectId={project.id} module="scheduling_lab" source={{ kind: 'schedule_run', run_id: currentRun.id }} />
                <ScheduleRunView run={currentRun} />
                <ExportPanel projectId={project.id} run={currentRun} model={modelId ? { id: modelId, source } : null} />
              </>
            ) : (
              <LoadingState label="Loading run…" />
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}

export function SchedulingLabPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());
  return (
    <div className="flex min-h-full flex-col gap-3 p-4" data-testid="scheduling-lab-page">
      <QueryView state={projects} resource="projects" isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState icon={FolderKanban} title="No active projects" description="Scheduling models and runs belong to a project. Create a project first."
              action={<Button size="sm" variant="primary" onClick={() => navigate('projects')}>Go to Projects</Button>} />
          </Panel>
        }
      >
        {(list) => {
          const projectId = resolveInitialProject(list, chosen);
          const project = list.find((p) => p.id === projectId);
          if (!project) return null;
          return (
            <>
              <ProjectPicker projects={list} value={project.id} onChange={(id) => { setChosen(id); writeLastProjectId(id); }} />
              <SchedulingProjectView key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
