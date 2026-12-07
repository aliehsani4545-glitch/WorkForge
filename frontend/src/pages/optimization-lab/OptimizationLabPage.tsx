/**
 * Optimization Lab: write or generate an LP / MIP / constraint model, solve it with local OR-Tools solvers or HiGHS (SciPy)
 * (deterministic by default), and read an honest result: proven optimal only when the solver proves it,
 * otherwise the objective, the best bound and the gap. Results go to the shared results index.
 */
import { FolderKanban, Play, Plus, Save, ShieldCheck, Sigma, Trash2, Wand2 } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { optimizationApi } from '@/api/optimizationApi';
import type { AnalysisOptions, Backend, OptimizationModel, OptimizationResultPayload, OptimizeRequest, ParametricStudy, SolverSettings, ValidateResponse } from '@/api/optimizationTypes';
import { resultsApi } from '@/api/resultsApi';
import type { ErrorBody, Job, Project } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, Checkbox, EmptyState, ErrorState, Input, LoadingState, Panel, Select, Textarea, cn } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from '@/pages/file-explorer/ProjectPicker';
import { errorMessages } from '@/pages/rule-builder/ruleModel';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { ExportBar } from '@/components/export/ExportButton';

import { ModelEditor } from './ModelEditor';
import { DEFAULT_ANALYSIS, DEFAULT_SOLVER, blankModel, parseBaseline, parseNumberList, resultIdFromJob } from './optimizationModel';
import { ResultView } from './ResultView';
import { TemplatePanel } from './TemplatePanel';

const RUN_KEY = 'solve';
const RUN_TITLES: JobTitles = {
  lost: 'Lost track of the solve',
  failed: 'Solve failed',
  startFailed: 'Could not start the solve',
  cancelFailed: 'Cancel request failed',
};
type ApiError = ErrorBody & { status: number };

const RESULT_TONE: Record<string, 'success' | 'info' | 'warning' | 'danger' | 'neutral'> = {
  optimal: 'success', approximate: 'info', feasible: 'info', heuristic: 'warning', infeasible: 'danger', unbounded: 'danger', no_solution: 'warning',
};

function errorDetails(e: ApiError): string {
  const list = errorMessages(e).slice(0, 5);
  return list.length ? `${e.message}: ${list.join('; ')}` : e.message;
}

interface Open {
  key: number;
  model: OptimizationModel;
  id: string | null;
  version: number | null;
  source: string | null;
  dirty: boolean;
}

function SolvePanel({ model, solver, setSolver, analysis, setAnalysis, baseline, setBaseline, param, setParam }: {
  model: OptimizationModel;
  solver: SolverSettings; setSolver: (s: SolverSettings) => void;
  analysis: AnalysisOptions; setAnalysis: (a: AnalysisOptions) => void;
  baseline: string; setBaseline: (s: string) => void;
  param: { constraint: string; values: string }; setParam: (p: { constraint: string; values: string }) => void;
}) {
  const baselineError = parseBaseline(baseline).error;
  const paramError = param.constraint && param.values ? parseNumberList(param.values).error : null;
  return (
    <div className="grid gap-3 border-t border-line pt-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Solver settings" role="group">
      <Select label="Time limit" value={String(solver.time_limit_seconds)} onChange={(v) => setSolver({ ...solver, time_limit_seconds: Number(v) })}
        options={[{ value: '1', label: '1 s' }, { value: '5', label: '5 s' }, { value: '10', label: '10 s' }, { value: '30', label: '30 s' }, { value: '60', label: '60 s' }, { value: '300', label: '5 min' }]} />
      <Select<Backend> label="Solver" value={solver.backend} onChange={(v) => setSolver({ ...solver, backend: v })} options={[
        { value: 'auto', label: 'Automatic' }, { value: 'glop', label: 'GLOP (LP, simplex)' }, { value: 'pdlp', label: 'PDLP (LP, first-order)' },
        { value: 'cp_sat', label: 'CP-SAT (integer, constraints)' }, { value: 'scip', label: 'SCIP (MIP)' }, { value: 'cbc', label: 'CBC (MIP)' }, { value: 'highs', label: 'HiGHS (SciPy, LP and MIP)' }]} />
      <Select label="Goal" value={solver.mode} onChange={(v) => setSolver({ ...solver, mode: v })} options={[
        { value: 'optimize', label: 'Optimise' }, { value: 'first_feasible', label: 'First feasible solution' }]} />
      <Select label="Accepted gap" value={String(solver.relative_gap)} onChange={(v) => setSolver({ ...solver, relative_gap: Number(v) })} options={[
        { value: '0', label: '0 (prove optimal)' }, { value: '0.0001', label: '0.01 %' }, { value: '0.01', label: '1 %' }, { value: '0.05', label: '5 %' }]} />
      <Input label="Random seed" type="number" value={String(solver.random_seed)} onChange={(e) => setSolver({ ...solver, random_seed: Math.max(0, Math.trunc(Number(e.target.value) || 0)) })} />
      <Select label="Alternative solutions" value={String(analysis.alternatives)} onChange={(v) => setAnalysis({ ...analysis, alternatives: Number(v) })} options={[
        { value: '0', label: 'None' }, { value: '1', label: '1' }, { value: '3', label: '3' }, { value: '5', label: '5' }]} />
      <div className="flex flex-col gap-1.5 pt-5">
        <Checkbox label="Deterministic (one worker, fixed seed)" checked={solver.deterministic}
          onChange={(c) => setSolver({ ...solver, deterministic: c, workers: c ? 1 : Math.max(solver.workers, 4) })} />
        <Checkbox label="Explain infeasibility" checked={analysis.diagnose_infeasibility} onChange={(c) => setAnalysis({ ...analysis, diagnose_infeasibility: c })} />
        <Checkbox label="Sensitivity (LP shadow prices)" checked={analysis.sensitivity} onChange={(c) => setAnalysis({ ...analysis, sensitivity: c })} />
      </div>
      <div className="flex flex-col gap-2">
        <Select label="Parametric: vary limit of" value={param.constraint} onChange={(v) => setParam({ ...param, constraint: v })}
          options={[{ value: '', label: 'No study' }, ...model.constraints.map((c) => ({ value: c.name, label: c.name }))]} />
        {param.constraint && <Input label="Values to try" hint="Comma-separated" value={param.values} error={paramError} onChange={(e) => setParam({ ...param, values: e.target.value })} />}
      </div>
      {model.objectives.length >= 2 && (
        <Select label="Trade-off curve" value={analysis.tradeoff ? `${analysis.tradeoff.primary}|${analysis.tradeoff.secondary}` : ''}
          onChange={(v) => { const [primary, secondary] = v.split('|'); setAnalysis({ ...analysis, tradeoff: primary && secondary ? { primary, secondary, points: 7 } : null }); }}
          options={[{ value: '', label: 'No curve' }, ...model.objectives.flatMap((a) => model.objectives.filter((b) => b.name !== a.name)
            .map((b) => ({ value: `${a.name}|${b.name}`, label: `${a.name} vs ${b.name}` })))]} />
      )}
      <div className="sm:col-span-2 xl:col-span-4">
        <Textarea label="Baseline to compare (optional)" rows={2} value={baseline} error={baselineError} onChange={(e) => setBaseline(e.target.value)}
          hint='Current plan, one value per line: "x[a,b] = 1". It is checked against every constraint and compared with the optimum.' />
      </div>
    </div>
  );
}

function OptimizationProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const examples = useBackendApi(() => optimizationApi.examples(), []);
  const models = useBackendApi(() => optimizationApi.listModels(project.id), [project.id]);
  const history = useBackendApi(() => resultsApi.list(project.id, { module: 'optimization', limit: 100 }), [project.id]);
  const [open, setOpen] = useState<Open | null>(null);
  const [templates, setTemplates] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<{ title: string; e: ApiError } | null>(null);
  const [validation, setValidation] = useState<ValidateResponse | null>(null);
  const [solver, setSolver] = useState<SolverSettings>(DEFAULT_SOLVER);
  const [analysis, setAnalysis] = useState<AnalysisOptions>(DEFAULT_ANALYSIS);
  const [baseline, setBaseline] = useState('');
  const [param, setParam] = useState({ constraint: '', values: '' });
  const [resultId, setResultId] = useState<string | null>(null);
  const counter = useRef(0);
  const request = useRef<OptimizeRequest | null>(null);

  const result = useBackendApi(() => resultsApi.get<OptimizationResultPayload>(project.id, resultId ?? ''), [project.id, resultId], { enabled: resultId !== null });
  const current = result.data && result.data.result.id === resultId ? result.data : undefined;

  const refetchHistory = history.refetch;
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    const id = resultIdFromJob(job);
    if (id) setResultId(id);
    refetchHistory();
  }, [refetchHistory]);
  const startJob = useCallback(() => optimizationApi.solve(project.id, request.current!), [project.id]);
  const jobs = useKeyedJobs(startJob, onFinished, RUN_TITLES);
  const jobState = jobs.get(RUN_KEY);
  const solving = isKeyedJobActive(jobState);

  const show = (model: OptimizationModel, id: string | null = null, version: number | null = null, source: string | null = null, dirty = true) => {
    counter.current += 1;
    setOpen({ key: counter.current, model, id, version, source, dirty });
    setValidation(null);
    setError(null);
    setTemplates(false);
    setParam({ constraint: '', values: '' });
    setBaseline('');
  };
  const edit = (model: OptimizationModel) => {
    setOpen((o) => (o ? { ...o, model, dirty: true } : o));
    setValidation(null);
  };
  const openModel = async (id: string) => {
    setBusy('open');
    const r = await optimizationApi.getModel(project.id, id);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not open the model', e: { ...r.error, status: r.status } });
    show(r.data.model, r.data.id, r.data.version, r.data.source ?? null, false);
  };
  const save = async () => {
    if (!open) return;
    setError(null);
    setBusy('save');
    const body = { name: open.model.name, model: open.model, source: open.source };
    const r = open.id ? await optimizationApi.updateModel(project.id, open.id, body, open.version ?? undefined) : await optimizationApi.createModel(project.id, body);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not save the model', e: { ...r.error, status: r.status } });
    setOpen({ ...open, id: r.data.id, version: r.data.version, dirty: false });
    models.refetch();
  };
  const remove = async () => {
    if (!open?.id || !window.confirm('Delete this optimization model? Stored results keep their own copy.')) return;
    setBusy('delete');
    const r = await optimizationApi.deleteModel(project.id, open.id);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not delete the model', e: { ...r.error, status: r.status } });
    setOpen(null);
    models.refetch();
  };
  const validate = async () => {
    if (!open) return;
    setError(null);
    setBusy('validate');
    const r = await optimizationApi.validate(open.model, solver);
    setBusy(null);
    if (!r.ok) return setError({ title: 'The model is not valid', e: { ...r.error, status: r.status } });
    setValidation(r.data);
  };
  const solve = () => {
    if (!open) return;
    const b = parseBaseline(baseline);
    if (b.error) return setError({ title: 'Baseline not understood', e: { code: 'baseline_invalid', message: b.error, status: 0 } });
    const parametric: ParametricStudy[] = [];
    if (param.constraint && param.values.trim()) {
      const p = parseNumberList(param.values);
      if (p.error) return setError({ title: 'Parametric values not understood', e: { code: 'parametric_invalid', message: p.error, status: 0 } });
      parametric.push({ target: 'rhs', constraint: param.constraint, values: p.values.slice(0, 50) });
    }
    setError(null);
    request.current = {
      model: open.model,
      solver,
      analysis: { ...analysis, baseline: b.values, parametric },
      model_id: open.id && !open.dirty ? open.id : null,
      model_version: open.id && !open.dirty ? open.version : null,
    };
    void jobs.start(RUN_KEY);
  };

  return (
    <div className="grid gap-3 xl:grid-cols-[250px_1fr]">
      <div className="flex flex-col gap-3">
        <Panel title="Models" flush actions={
          <Button size="sm" variant="ghost" icon={<Plus size={13} aria-hidden="true" />} onClick={() => show(blankModel())} disabled={!ready}>New</Button>
        }>
          <div className="flex flex-col gap-2 p-2">
            <Button size="sm" variant="secondary" icon={<Wand2 size={13} aria-hidden="true" />} onClick={() => setTemplates(true)} disabled={!ready}>From project data…</Button>
            <QueryView state={models} resource="models" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No saved models.</p>}>
              {(list) => (
                <ul className="flex flex-col gap-1" aria-label="Optimization models">
                  {list.map((m) => (
                    <li key={m.id}>
                      <button type="button" onClick={() => void openModel(m.id)} aria-current={m.id === open?.id ? 'true' : undefined}
                        className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', m.id === open?.id ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                        <span className="block font-medium text-fg">{m.name}</span>
                        <span className="block text-fg-muted">{m.variables} var. · {m.constraints} constr. · v{m.version}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </QueryView>
          </div>
        </Panel>
        <Panel title="Examples" flush>
          <div className="p-2">
            <QueryView state={examples} resource="examples" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No examples.</p>}>
              {(list) => (
                <ul className="flex flex-col gap-1" aria-label="Example models">
                  {list.map((ex) => (
                    <li key={ex.id}>
                      <button type="button" onClick={() => show(ex.model)} title={ex.description}
                        className="w-full rounded-md border border-line px-2 py-1.5 text-left text-xs hover:bg-surface-2">
                        <span className="block font-medium text-fg">{ex.title}</span>
                        <span className="block text-fg-muted">{ex.known_optimum === null ? 'no optimum (see description)' : `known optimum ${ex.known_optimum}`}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </QueryView>
          </div>
        </Panel>
      </div>

      <div className="flex min-w-0 flex-col gap-3">
        {error && <ErrorState compact title={error.title} code={error.e.code} message={errorDetails(error.e)} status={error.e.status} />}
        {templates ? (
          <TemplatePanel projectId={project.id} onClose={() => setTemplates(false)} onBuilt={(r) => show(r.model, null, null, r.source)} />
        ) : !open ? (
          <Panel>
            <EmptyState icon={Sigma} title="No model open"
              description="Start a new model, open an example or a saved model, or build one from project data (cost tables, capacities, task lists, a scheduling model). Models are linear: variables, linear constraints (hard or soft with a penalty) and one or more objectives." />
          </Panel>
        ) : (
          <Panel
            title={open.model.name}
            subtitle={<>{open.id ? `Saved model v${open.version}` : 'Not saved'}{open.dirty && <Badge tone="warning" className="ml-2">unsaved changes</Badge>}{open.source && <span className="ml-2">· {open.source}</span>}</>}
            actions={
              <>
                {open.id && <Button size="icon" variant="ghost" aria-label="Delete model" onClick={() => void remove()} disabled={busy !== null}><Trash2 size={14} aria-hidden="true" /></Button>}
                <Button size="sm" variant="secondary" icon={<Save size={13} aria-hidden="true" />} onClick={() => void save()} loading={busy === 'save'} disabled={!ready}>Save</Button>
              </>
            }
          >
            <div className="flex flex-col gap-3">
              <ModelEditor key={open.key} model={open.model} onChange={edit} />
              <SolvePanel model={open.model} solver={solver} setSolver={setSolver} analysis={analysis} setAnalysis={setAnalysis}
                baseline={baseline} setBaseline={setBaseline} param={param} setParam={setParam} />
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="secondary" icon={<ShieldCheck size={14} aria-hidden="true" />} onClick={() => void validate()} loading={busy === 'validate'} disabled={!ready}>Validate</Button>
                {solving ? (
                  <AnalyzeProgress name="model" state={jobState!} onCancel={() => void jobs.cancel(RUN_KEY)} testId="solve-progress" />
                ) : (
                  <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={solve} disabled={!ready}>Solve</Button>
                )}
                {validation && (
                  <p className="text-xs text-fg-muted" data-testid="validation-result">
                    Valid {validation.summary.problem_class}: {validation.summary.variables} variables, {validation.summary.hard_constraints} hard and {validation.summary.soft_constraints} soft constraints. Solver: {validation.backend_name} ({validation.reason}).
                  </p>
                )}
              </div>
              {jobState?.error && !solving && <ErrorState compact title={jobState.error.title} code={jobState.error.code} message={errorDetails(jobState.error)} status={jobState.error.status} />}
              {jobState?.job?.status === 'cancelled' && !jobState.error && <p className="text-xs text-warning">Solve cancelled; nothing was stored.</p>}
              <p className="text-[11px] text-fg-subtle">Solved locally with OR-Tools. “Proven optimal” only when the solver proves it; otherwise the result shows the objective, the best bound and the gap. Every solution is re-checked against the model independently of the solver. Solving never changes your files.</p>
            </div>
          </Panel>
        )}

        <div className="grid gap-3 xl:grid-cols-[250px_1fr]">
          <Panel title="History" flush>
            <div className="max-h-[520px] overflow-auto p-2">
              <QueryView state={history} resource="results" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No solves yet.</p>}>
                {(list) => (
                  <ul className="flex flex-col gap-1" aria-label="Optimization results">
                    {list.map((r) => (
                      <li key={r.id}>
                        <button type="button" onClick={() => setResultId(r.id)} aria-current={r.id === resultId ? 'true' : undefined}
                          className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', r.id === resultId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                          <span className="flex items-center gap-1.5 font-medium text-fg"><Badge tone={RESULT_TONE[r.quality ?? ''] ?? 'neutral'}>{r.quality ?? r.status}</Badge>{formatDateTime(r.created_at)}</span>
                          <span className="block truncate text-fg-muted">{r.title}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </QueryView>
            </div>
          </Panel>
          <Panel title="Result">
            {resultId === null ? (
              <EmptyState compact icon={Sigma} title="No result selected" description="Solve a model or pick a result from the history." />
            ) : result.error ? (
              <ErrorState compact title="Could not load the result" code={result.error.code} message={result.error.message} status={result.errorStatus} onRetry={result.refetch} />
            ) : current ? (
              <div className="flex flex-col gap-2">
                <ExportBar projectId={project.id} module="optimization_lab" source={{ kind: 'result', result_id: current.result.id }} />
                <ResultView key={current.result.id} result={current.result} payload={current.payload} />
              </div>
            ) : (
              <LoadingState label="Loading result…" />
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}

export function OptimizationLabPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());
  return (
    <div className="flex min-h-full flex-col gap-3 p-4" data-testid="optimization-lab-page">
      <QueryView state={projects} resource="projects" isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState icon={FolderKanban} title="No active projects" description="Optimization models and results belong to a project. Create a project first."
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
              <OptimizationProjectView key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
