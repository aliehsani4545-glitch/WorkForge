/**
 * Simulation Lab: build a parametric model, a staffing simulation on a solved schedule or a queue/process
 * simulation; run it as a cancellable backend job with an explicit seed; compare scenarios; browse past
 * results from the shared results index. Everything runs locally; nothing is a forecast.
 */
import { Dices, FolderKanban, History, Play, Plus, Save, Square, Trash2 } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { resultsApi } from '@/api/resultsApi';
import { simulationApi } from '@/api/simulationApi';
import type { ModelDefinition, SimulationModelBody, SimulationPayload } from '@/api/simulationTypes';
import type { ErrorBody, Job, Project } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { JobStatusBadge } from '@/components/JobStatusBadge';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, Input, Panel, ProgressBar, cn } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from '@/pages/file-explorer/ProjectPicker';
import { ExportBar } from '@/components/export/ExportButton';

import { ParametricEditor } from './ParametricEditor';
import { QueueSetup } from './QueueSetup';
import { ResultView } from './ResultView';
import { StaffingSetup } from './StaffingSetup';
import { blankParametric, defaultStaffing, exampleParametric, exampleQueue, resultIdFromJob } from './simModel';

const RUN_KEY = 'simulate';
const TITLES: JobTitles = {
  lost: 'Lost track of the simulation',
  failed: 'Simulation failed',
  startFailed: 'Could not start the simulation',
  cancelFailed: 'Cancel request failed',
};
const KIND_LABEL: Record<ModelDefinition['kind'], string> = { parametric: 'Parametric', staffing: 'Staffing', queue: 'Queue' };
type ApiError = ErrorBody & { status: number };

function detail(e: ErrorBody): string {
  const d = e.details;
  if (Array.isArray(d)) {
    const msgs = d.map((x) => (x && typeof x === 'object' && 'msg' in x ? `${(x as { loc?: string[] }).loc?.slice(-2).join('.') ?? ''}: ${String((x as { msg: unknown }).msg)}` : '')).filter(Boolean);
    if (msgs.length) return `${e.message}: ${msgs.slice(0, 4).join('; ')}`;
  }
  return e.message;
}

function SimulationProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const models = useBackendApi(() => simulationApi.listModels(project.id), [project.id]);
  const history = useBackendApi(() => resultsApi.list(project.id, { module: 'simulation', limit: 100 }), [project.id]);
  const [draft, setDraft] = useState<SimulationModelBody | null>(null);
  const [modelId, setModelId] = useState<string | null>(null);
  const [version, setVersion] = useState<number | null>(null);
  const [dirty, setDirty] = useState(false);
  const [editorKey, setEditorKey] = useState(0);
  const [problems, setProblems] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<{ title: string; e: ApiError } | null>(null);
  const [resultId, setResultId] = useState<string | null>(null);
  const request = useRef<SimulationModelBody | null>(null);
  const requestModel = useRef<{ id: string | null; version: number | null }>({ id: null, version: null });

  const result = useBackendApi(() => resultsApi.get<SimulationPayload>(project.id, resultId ?? ''), [project.id, resultId], { enabled: resultId !== null });
  const current = result.data && result.data.result.id === resultId ? result.data : undefined;

  const refetchHistory = history.refetch;
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    const id = resultIdFromJob(job);
    if (id) setResultId(id);
    refetchHistory();
  }, [refetchHistory]);
  const startJob = useCallback(() => {
    const body = request.current!;
    return simulationApi.startRun(project.id, {
      name: body.name, model_id: requestModel.current.id, model_version: requestModel.current.version, definition: body.definition,
    });
  }, [project.id]);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const jobState = jobs.get(RUN_KEY);
  const running = isKeyedJobActive(jobState);

  const open = (body: SimulationModelBody, id: string | null, v: number | null) => {
    setError(null);
    setDraft(body);
    setModelId(id);
    setVersion(v);
    setDirty(id === null);
    setProblems([]);
    setEditorKey((k) => k + 1);
  };
  const edit = (definition: ModelDefinition) => {
    if (!draft) return;
    setDraft({ ...draft, definition });
    setDirty(true);
  };
  const openSaved = async (id: string) => {
    setBusy('open');
    const r = await simulationApi.getModel(project.id, id);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not open the model', e: { ...r.error, status: r.status } });
    open({ name: r.data.name, description: r.data.description, definition: r.data.definition }, r.data.id, r.data.version);
  };
  const save = async () => {
    if (!draft) return;
    setError(null);
    setBusy('save');
    const r = modelId ? await simulationApi.updateModel(project.id, modelId, draft, version ?? undefined) : await simulationApi.createModel(project.id, draft);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not save the model', e: { ...r.error, status: r.status } });
    setModelId(r.data.id);
    setVersion(r.data.version);
    setDirty(false);
    models.refetch();
  };
  const remove = async () => {
    if (!modelId || !window.confirm('Delete this simulation model? Stored results are kept.')) return;
    setBusy('delete');
    const r = await simulationApi.deleteModel(project.id, modelId);
    setBusy(null);
    if (!r.ok) return setError({ title: 'Could not delete the model', e: { ...r.error, status: r.status } });
    setDraft(null);
    setModelId(null);
    models.refetch();
  };
  const run = () => {
    if (!draft) return;
    setError(null);
    request.current = draft;
    requestModel.current = { id: modelId, version: dirty ? null : version };
    void jobs.start(RUN_KEY);
  };

  const def = draft?.definition;
  const blockers = def?.kind === 'parametric' ? problems : def?.kind === 'staffing' && !def.run_id ? ['Choose a solved schedule run'] : [];

  return (
    <div className="grid gap-3 xl:grid-cols-[250px_1fr]">
      <div className="flex flex-col gap-3">
        <Panel title="Models" flush>
          <div className="flex flex-col gap-2 p-2">
            <Button size="sm" variant="secondary" disabled={!ready} icon={<Dices size={13} aria-hidden="true" />}
              onClick={() => open({ name: 'Workload example', description: '', definition: exampleParametric() }, null, null)}>
              Parametric example
            </Button>
            <Button size="sm" variant="secondary" disabled={!ready} icon={<Plus size={13} aria-hidden="true" />}
              onClick={() => open({ name: 'Parametric model', description: '', definition: blankParametric() }, null, null)}>
              New parametric model
            </Button>
            <Button size="sm" variant="secondary" disabled={!ready} icon={<Plus size={13} aria-hidden="true" />}
              onClick={() => open({ name: 'Staffing simulation', description: '', definition: defaultStaffing('') }, null, null)}>
              New staffing simulation
            </Button>
            <Button size="sm" variant="secondary" disabled={!ready} icon={<Plus size={13} aria-hidden="true" />}
              onClick={() => open({ name: 'Queue example', description: '', definition: exampleQueue() }, null, null)}>
              Queue / process example
            </Button>
            <QueryView state={models} resource="simulation models" compact isEmpty={(d) => d.length === 0} empty={<p className="px-1 text-xs text-fg-muted">No saved models.</p>}>
              {(list) => (
                <ul className="flex flex-col gap-1" aria-label="Simulation models">
                  {list.map((m) => (
                    <li key={m.id}>
                      <button type="button" onClick={() => void openSaved(m.id)} aria-current={m.id === modelId ? 'true' : undefined}
                        className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', m.id === modelId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                        <span className="block font-medium text-fg">{m.name}</span>
                        <span className="block text-fg-muted">{KIND_LABEL[m.kind]} · v{m.version} · {formatDateTime(m.updated_at)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </QueryView>
          </div>
        </Panel>
        <Panel title="History" subtitle="From the results index" flush>
          <div className="p-2">
            <QueryView state={history} resource="simulation results" compact isEmpty={(d) => d.length === 0}
              empty={<EmptyState compact icon={History} title="No simulation results yet" description="Run a model to store its first result." />}>
              {(list) => (
                <ul className="flex flex-col gap-1" aria-label="Simulation results">
                  {list.map((r) => (
                    <li key={r.id}>
                      <button type="button" onClick={() => setResultId(r.id)} aria-current={r.id === resultId ? 'true' : undefined}
                        className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', r.id === resultId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                        <span className="block font-medium text-fg">{r.title}</span>
                        <span className="block text-fg-muted">{r.kind} · {r.status} · {formatDateTime(r.created_at)}</span>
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
        {error && <ErrorState title={error.title} code={error.e.code} message={detail(error.e)} status={error.e.status} />}
        {!draft ? (
          <Panel>
            <EmptyState icon={Dices} title="No model open"
              description="Start from the parametric example, a new model, a staffing simulation on a solved schedule, or the queue example. Saved models and past results are listed on the left." />
          </Panel>
        ) : (
          <>
            <Panel title={`${KIND_LABEL[draft.definition.kind]} model`} subtitle={modelId ? `Saved as v${version}${dirty ? ' (unsaved changes)' : ''}` : 'Not saved yet'} actions={
              <>
                <Button size="sm" variant="secondary" icon={<Save size={13} aria-hidden="true" />} loading={busy === 'save'} disabled={!ready} onClick={() => void save()}>Save</Button>
                {modelId && <Button size="sm" variant="ghost" aria-label="Delete model" icon={<Trash2 size={13} aria-hidden="true" />} loading={busy === 'delete'} onClick={() => void remove()} />}
                {running ? (
                  <Button size="sm" variant="danger" icon={<Square size={13} aria-hidden="true" />} loading={jobState?.cancelling} onClick={() => void jobs.cancel(RUN_KEY)}>Cancel</Button>
                ) : (
                  <Button size="sm" variant="primary" icon={<Play size={13} aria-hidden="true" />} disabled={!ready || blockers.length > 0} onClick={run}>Run simulation</Button>
                )}
              </>
            }>
              <Input label="Model name" value={draft.name} onChange={(e) => { setDraft({ ...draft, name: e.target.value }); setDirty(true); }} />
              {blockers.length > 0 && (
                <ul role="alert" className="mt-2 list-disc pl-5 text-xs text-danger">{blockers.map((b) => <li key={b}>{b}</li>)}</ul>
              )}
              {jobState?.job && (
                <div className="mt-2 flex flex-col gap-1" data-testid="sim-job">
                  <div className="flex items-center gap-2 text-xs text-fg-muted">
                    <JobStatusBadge status={jobState.job.status} />
                    <span>{jobState.job.message ?? ''}</span>
                  </div>
                  {running && <ProgressBar value={jobState.job.progress ?? null} label="Simulation progress" />}
                </div>
              )}
              {jobState?.error && <div className="mt-2"><ErrorState compact title={jobState.error.title} code={jobState.error.code} message={detail(jobState.error)} status={jobState.error.status} /></div>}
            </Panel>
            <div key={editorKey}>
              {draft.definition.kind === 'parametric' && (
                <ParametricEditor model={draft.definition} onChange={edit} projectId={project.id} onValidity={setProblems} />
              )}
              {draft.definition.kind === 'staffing' && <StaffingSetup projectId={project.id} model={draft.definition} onChange={edit} />}
              {draft.definition.kind === 'queue' && <QueueSetup model={draft.definition} onChange={edit} />}
            </div>
          </>
        )}
        {resultId && (
          <QueryView state={result} resource="simulation result">
            {() => (current ? (
              <div className="flex flex-col gap-2">
                <ExportBar projectId={project.id} module="simulation_lab" source={{ kind: 'result', result_id: current.result.id }} />
                <ResultView key={current.result.id} data={current} />
              </div>
            ) : null)}
          </QueryView>
        )}
        {!resultId && <p className="text-xs text-fg-subtle"><Badge>Note</Badge> Results appear here after a run, or pick one from the history.</p>}
      </div>
    </div>
  );
}

export function SimulationLabPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());
  return (
    <div className="flex min-h-full flex-col gap-3 p-4" data-testid="simulation-lab-page">
      <QueryView state={projects} resource="projects" isEmpty={(d) => d.length === 0} empty={
        <Panel>
          <EmptyState icon={FolderKanban} title="No active projects" description="Simulations are stored within a project. Create a project first."
            action={<Button size="sm" variant="primary" onClick={() => navigate('projects')}>Go to Projects</Button>} />
        </Panel>
      }>
        {(list) => {
          const projectId = resolveInitialProject(list, chosen);
          const project = list.find((p) => p.id === projectId);
          if (!project) return null;
          return (
            <>
              <ProjectPicker projects={list} value={project.id} onChange={(id) => { setChosen(id); writeLastProjectId(id); }} />
              <SimulationProjectView key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
