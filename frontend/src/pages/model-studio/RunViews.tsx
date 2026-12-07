import { ChevronDown, ChevronRight, ExternalLink, History, Play } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { modelStudioApi } from '@/api/modelStudioApi';
import type { RecordKind, RunStatus, StepRun, StepStatus, Workflow, WorkflowParameter, WorkflowRun, WorkflowRunStarted } from '@/api/modelStudioTypes';
import { resultsApi } from '@/api/resultsApi';
import { statisticsApi } from '@/api/statisticsApi';
import type { Job, ProjectFile } from '@/api/types';
import { usePolling } from '@/api/useApi';
import { useNavigation } from '@/app/navigation';
import type { SectionId } from '@/app/sections';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, ErrorState, KeyValueList, LoadingState, Panel, Spinner, type BadgeTone } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { ExportBar } from '@/components/export/ExportButton';

const CONTROL = 'w-full rounded-md border border-line-strong bg-surface px-2 text-[13px] text-fg h-8';

export const RUN_TONE: Record<RunStatus, BadgeTone> = { running: 'info', completed: 'success', partial: 'warning', failed: 'danger', cancelled: 'neutral' };
const STEP_TONE: Record<StepStatus, BadgeTone> = { pending: 'neutral', running: 'info', succeeded: 'success', failed: 'danger', skipped: 'warning', cancelled: 'neutral' };

const TITLES: JobTitles = {
  lost: 'Lost track of the workflow run',
  failed: 'The workflow run failed',
  startFailed: 'Could not start the workflow',
  cancelFailed: 'Cancel request failed',
};

// ---------------------------------------------------------------- run form
function TableInput({ projectId, fileId, value, onChange, label, id }: { projectId: string; fileId: string; value: string; onChange: (v: string) => void; label: string; id: string }) {
  const tables = useBackendApi(() => endpoints.listFileTables(projectId, fileId), [projectId, fileId]);
  if (!tables.data) return <input id={id} aria-label={label} className={CONTROL} value={value} onChange={(e) => onChange(e.target.value)} />;
  return (
    <select id={id} aria-label={label} className={CONTROL} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose a table…</option>
      {tables.data.map((t) => (
        <option key={t} value={t}>
          {t}
        </option>
      ))}
    </select>
  );
}

function ColumnInput({ projectId, fileId, tableId, multiple, value, onChange, label, id }: { projectId: string; fileId: string; tableId: string; multiple: boolean; value: unknown; onChange: (v: unknown) => void; label: string; id: string }) {
  const schema = useBackendApi(() => statisticsApi.columns(projectId, fileId, tableId), [projectId, fileId, tableId]);
  const cols = schema.data?.columns.map((c) => c.name);
  if (!cols) {
    const text = Array.isArray(value) ? value.join(', ') : String(value ?? '');
    return (
      <input
        id={id}
        aria-label={label}
        className={CONTROL}
        value={text}
        onChange={(e) => onChange(multiple ? e.target.value.split(',').map((x) => x.trim()).filter(Boolean) : e.target.value)}
      />
    );
  }
  if (multiple) {
    const sel = Array.isArray(value) ? (value as string[]) : [];
    return (
      <div role="group" aria-label={label} className="flex flex-wrap gap-3 text-xs text-fg-muted">
        {cols.map((c) => (
          <label key={c} className="inline-flex items-center gap-1">
            <input type="checkbox" checked={sel.includes(c)} onChange={(e) => onChange(e.target.checked ? [...sel, c] : sel.filter((x) => x !== c))} />
            {c}
          </label>
        ))}
      </div>
    );
  }
  return (
    <select id={id} aria-label={label} className={CONTROL} value={String(value ?? '')} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose a column…</option>
      {cols.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
    </select>
  );
}

function ParameterInput({ p, all, projectId, files, values, onChange }: { p: WorkflowParameter; all: readonly WorkflowParameter[]; projectId: string; files: readonly ProjectFile[]; values: Record<string, unknown>; onChange: (v: unknown) => void }) {
  const id = `ms-param-${p.name}`;
  const label = p.label || p.name;
  const value = values[p.name];
  // Tables and columns are offered from the workflow's (first) file and table parameters, when they are set.
  const fileName = all.find((x) => x.type === 'file')?.name;
  const tableName = all.find((x) => x.type === 'table')?.name;
  const fileValue = fileName ? values[fileName] : undefined;
  const fileId = typeof fileValue === 'string' && files.some((f) => f.id === fileValue) ? fileValue : '';
  const tableValue = tableName ? values[tableName] : undefined;
  let control;
  if (p.type === 'file') {
    control = (
      <select id={id} className={CONTROL} value={String(value ?? '')} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">Choose a file…</option>
        {files.map((f) => (
          <option key={f.id} value={f.id}>
            {f.name}
          </option>
        ))}
      </select>
    );
  } else if (p.type === 'table' && fileId) {
    control = <TableInput id={id} label={label} projectId={projectId} fileId={fileId} value={String(value ?? '')} onChange={(v) => onChange(v || undefined)} />;
  } else if ((p.type === 'column' || p.type === 'columns') && fileId && typeof tableValue === 'string' && tableValue) {
    control = <ColumnInput id={id} label={label} projectId={projectId} fileId={fileId} tableId={tableValue} multiple={p.type === 'columns'} value={value} onChange={onChange} />;
  } else if (p.type === 'boolean') {
    control = <input id={id} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
  } else if (p.type === 'number' || p.type === 'integer') {
    control = (
      <input id={id} type="number" step={p.type === 'integer' ? 1 : 'any'} className={CONTROL} value={typeof value === 'number' ? value : ''} onChange={(e) => onChange(e.target.value === '' ? undefined : Number(e.target.value))} />
    );
  } else if (p.type === 'columns') {
    control = (
      <input id={id} className={CONTROL} placeholder="comma-separated" value={Array.isArray(value) ? value.join(', ') : ''} onChange={(e) => onChange(e.target.value.split(',').map((x) => x.trim()).filter(Boolean))} />
    );
  } else {
    control = <input id={id} className={CONTROL} value={String(value ?? '')} onChange={(e) => onChange(e.target.value || undefined)} />;
  }
  return (
    <div className="flex flex-col gap-0.5">
      <label htmlFor={id} className="text-xs font-medium text-fg-muted" title={p.description}>
        {label}
        {p.default === null || p.default === undefined ? ' *' : ''}
      </label>
      {control}
      {p.description && <p className="text-[11px] text-fg-subtle">{p.description}</p>}
    </div>
  );
}

export function RunPanel({ projectId, workflow, files, onStarted, onFinished }: { projectId: string; workflow: Workflow; files: readonly ProjectFile[]; onStarted: () => void; onFinished: (job: Job) => void }) {
  const ready = useBackendStatus().state === 'ready';
  const params = workflow.parameters ?? [];
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(params.filter((p) => p.default !== null && p.default !== undefined).map((p) => [p.name, p.default])),
  );
  const valuesRef = useRef(values);
  valuesRef.current = values;
  const onStartedRef = useRef(onStarted);
  onStartedRef.current = onStarted;
  const startJob = useCallback(async () => {
    const parameters = Object.fromEntries(Object.entries(valuesRef.current).filter(([, v]) => v !== undefined && v !== ''));
    const r = await modelStudioApi.run(projectId, workflow.id, { parameters, expected_version: workflow.version });
    if (r.ok) onStartedRef.current();
    return r;
  }, [projectId, workflow.id, workflow.version]);
  const finished = useCallback((_k: string, job: Job) => onFinished(job), [onFinished]);
  const jobs = useKeyedJobs(startJob, finished, TITLES);
  const s = jobs.get(workflow.id);
  const active = isKeyedJobActive(s);
  const missing = params.filter((p) => (p.default === null || p.default === undefined) && (values[p.name] === undefined || values[p.name] === ''));
  const result = s?.job?.status === 'succeeded' ? (s.job.result as WorkflowRunStarted) : null;

  return (
    <Panel title="Run" subtitle={`Version ${workflow.version} · ${params.length} parameter(s)`}>
      <div className="flex flex-col gap-3">
        {params.length > 0 ? (
          <div className="grid gap-2 md:grid-cols-2">
            {params.map((p) => (
              <ParameterInput key={p.name} p={p} all={params} projectId={projectId} files={files} values={values} onChange={(v) => setValues((cur) => ({ ...cur, [p.name]: v }))} />
            ))}
          </div>
        ) : (
          <p className="text-xs text-fg-subtle">This workflow has no parameters; every step value is fixed.</p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          {active ? (
            <AnalyzeProgress name={workflow.name} state={s!} onCancel={() => void jobs.cancel(workflow.id)} testId="workflow-progress" />
          ) : (
            <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => void jobs.start(workflow.id)} disabled={!ready || missing.length > 0}>
              Run workflow
            </Button>
          )}
          {missing.length > 0 && !active && <span className="text-xs text-fg-subtle">Set: {missing.map((p) => p.label || p.name).join(', ')}</span>}
        </div>
        {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
        {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Run cancelled. Steps that finished keep their stored results.</p>}
        {result && !active && (
          <p className="text-xs text-fg-muted" data-testid="run-finished">
            Run finished: <Badge tone={RUN_TONE[result.status]}>{result.status}</Badge>
          </p>
        )}
      </div>
    </Panel>
  );
}

// ---------------------------------------------------------------- history
export function RunHistory({
  projectId,
  workflowId,
  nonce,
  selected,
  follow,
  onSelect,
}: {
  projectId: string;
  workflowId: string;
  nonce: number;
  selected: string | null;
  /** Select the newest run whenever the list changes (after starting a run). */
  follow: boolean;
  onSelect: (id: string, byUser: boolean) => void;
}) {
  const runs = useBackendApi(() => modelStudioApi.listRuns(projectId, workflowId), [projectId, workflowId, nonce]);
  const newest = runs.data?.[0]?.id;
  useEffect(() => {
    if (follow && newest && newest !== selected) onSelect(newest, false);
  }, [follow, newest, selected, onSelect]);
  return (
    <Panel title="Run history" actions={<History size={14} aria-hidden="true" className="text-fg-subtle" />}>
      <QueryView state={runs} resource="runs" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">No runs of this workflow yet.</p>}>
        {(items) => (
          <ul className="flex max-h-80 flex-col gap-1 overflow-auto" aria-label="Workflow runs">
            {items.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => onSelect(r.id, true)}
                  aria-current={selected === r.id ? 'true' : undefined}
                  className={`flex w-full flex-col items-start gap-0.5 rounded px-2 py-1 text-left text-xs hover:bg-surface-2 ${selected === r.id ? 'bg-accent-soft' : ''}`}
                >
                  <span className="flex items-center gap-1.5">
                    <Badge tone={RUN_TONE[r.status]}>{r.status}</Badge>
                    <span className="text-fg">
                      {r.steps_succeeded} of {r.step_count} steps
                    </span>
                  </span>
                  <span className="text-fg-subtle">
                    {new Date(r.created_at).toLocaleString()} · v{r.workflow_version}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}

// ---------------------------------------------------------------- run detail
const RECORD_SECTION: Record<Exclude<RecordKind, 'result'>, { section: SectionId; label: string }> = {
  quality_record: { section: 'data-studio', label: 'Data Studio' },
  rule_run: { section: 'rule-builder', label: 'Rule Builder' },
  schedule_run: { section: 'scheduling-lab', label: 'Scheduling Lab' },
  xray_record: { section: 'workbook-xray', label: 'Workbook X-Ray' },
};

function formatValue(v: unknown): string {
  if (v === null || v === undefined) return 'not computable';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toPrecision(6).replace(/\.?0+$/, '');
  return String(v);
}

function StepResult({ projectId, resultId }: { projectId: string; resultId: string }) {
  const r = useBackendApi(() => resultsApi.get(projectId, resultId), [projectId, resultId]);
  if (r.error) return <ErrorState compact title="Could not load the step result" code={r.error.code} message={r.error.message} status={r.errorStatus} onRetry={r.refetch} />;
  if (!r.data) return <Spinner label="Loading result…" />;
  const res = r.data.result;
  return (
    <div className="flex flex-col gap-2" data-testid="step-result">
      <p className="text-xs text-fg">
        <span className="font-medium">{res.title}</span> · {res.module} / {res.kind} · <Badge tone={res.status === 'completed' ? 'success' : 'warning'}>{res.status.replace('_', ' ')}</Badge>
      </p>
      {res.summary && <p className="text-xs text-fg-muted">{res.summary}</p>}
      {res.metrics.length > 0 && (
        <table className="w-full text-xs" aria-label={`Metrics of ${res.id}`}>
          <thead>
            <tr className="text-left text-fg-subtle">
              <th className="font-medium">Metric</th>
              <th className="font-medium">Value</th>
              <th className="font-medium">Basis</th>
            </tr>
          </thead>
          <tbody>
            {res.metrics.slice(0, 30).map((m) => (
              <tr key={m.key} className="border-t border-line">
                <td className="py-0.5 pr-2" title={m.key}>
                  {m.label}
                </td>
                <td className="pr-2 font-mono">
                  {formatValue(m.value)}
                  {m.unit && m.value !== null ? ` ${m.unit}` : ''}
                </td>
                <td className="text-fg-subtle">{m.basis}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {res.metrics.length > 30 && <p className="text-[11px] text-fg-subtle">and {res.metrics.length - 30} more metrics in the stored result.</p>}
      {res.findings.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-xs" aria-label={`Findings of ${res.id}`}>
          {res.findings.slice(0, 12).map((f) => (
            <li key={f.id}>
              <Badge tone={f.severity === 'high' || f.severity === 'critical' ? 'danger' : f.severity === 'medium' ? 'warning' : 'neutral'}>{f.finding_class}</Badge> <span className="text-fg-muted">{f.statement}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function StepRow({ projectId, step, index }: { projectId: string; step: StepRun; index: number }) {
  const { navigate } = useNavigation();
  const [open, setOpen] = useState(false);
  const rec = step.record;
  return (
    <li className="flex flex-col gap-1 rounded-md border border-line p-2" data-testid="run-step" aria-label={`Run step ${index + 1}: ${step.title}`}>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge tone={STEP_TONE[step.status]}>{step.status}</Badge>
        <span className="font-medium text-fg">
          {index + 1}. {step.title}
        </span>
        <code className="text-fg-subtle">{step.operation}</code>
        {step.depends_on.length > 0 && <span className="text-fg-subtle">needs {step.depends_on.join(', ')}</span>}
        {step.status === 'running' && <Spinner size={12} />}
        {rec && (
          <Button size="sm" variant="ghost" icon={open ? <ChevronDown size={11} aria-hidden="true" /> : <ChevronRight size={11} aria-hidden="true" />} onClick={() => setOpen((o) => !o)}>
            {open ? 'Hide result' : `Show result ${rec.ref}`}
          </Button>
        )}
      </div>
      {step.summary && <p className="text-xs text-fg-muted">{step.summary}</p>}
      {step.result_status && step.result_status !== 'completed' && <p className="text-xs text-warning">The engine reported its result as {step.result_status.replace('_', ' ')}.</p>}
      {step.error && (
        <p className="text-xs text-danger" role="alert">
          {step.error.code}: {step.error.message}
        </p>
      )}
      {open && rec && (
        <div className="rounded border border-line bg-surface-2 p-2">
          {rec.kind === 'result' ? (
            <StepResult projectId={projectId} resultId={rec.ref} />
          ) : (
            <div className="flex flex-col gap-2" data-testid="step-record">
              <p className="text-xs text-fg-muted">
                Stored by {step.module} as {rec.kind.replace('_', ' ')} <code>{rec.ref}</code> (not a results-index entry).
              </p>
              <KeyValueList items={Object.entries(step.figures).map(([k, v]) => ({ label: k.replace(/_/g, ' '), value: formatValue(v), mono: true }))} />
              <Button size="sm" variant="ghost" icon={<ExternalLink size={11} aria-hidden="true" />} onClick={() => navigate(RECORD_SECTION[rec.kind as Exclude<RecordKind, 'result'>].section)}>
                Open {RECORD_SECTION[rec.kind as Exclude<RecordKind, 'result'>].label}
              </Button>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

export function RunDetail({ projectId, workflowId, runId }: { projectId: string; workflowId: string; runId: string }) {
  const initial = useBackendApi(() => modelStudioApi.getRun(projectId, workflowId, runId), [projectId, workflowId, runId]);
  const [live, setLive] = useState<WorkflowRun | null>(null);
  const run = live && live.id === runId ? live : initial.data;
  usePolling(
    async () => {
      const r = await modelStudioApi.getRun(projectId, workflowId, runId);
      if (!r.ok) return false;
      setLive(r.data);
      return r.data.status === 'running';
    },
    800,
    run?.status === 'running',
  );
  if (initial.error) return <ErrorState title="Could not load the run" code={initial.error.code} message={initial.error.message} status={initial.errorStatus} onRetry={initial.refetch} />;
  if (!run) return <LoadingState label="Loading run…" />;
  return (
    <Panel title={`Run ${run.id}`} subtitle={`${run.workflow_name} · version ${run.workflow_version} · ${new Date(run.created_at).toLocaleString()}`} data-testid="run-detail">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge tone={RUN_TONE[run.status]} dot>
            {run.status}
          </Badge>
          {run.status_explanation && <span className="text-fg-muted">{run.status_explanation}</span>}
        </div>
        <KeyValueList
          items={[
            ...Object.entries(run.parameters).map(([k, v]) => ({ label: `Parameter ${k}`, value: Array.isArray(v) ? v.join(', ') : String(v), mono: true })),
            { label: 'Run result', value: run.result_id ?? (run.status === 'running' ? 'stored when the run ends' : 'not stored'), mono: true },
          ]}
        />
        <ExportBar projectId={projectId} module="model_studio" source={run.result_id ? { kind: 'result', result_id: run.result_id } : null}
          disabledReason="The run result is stored when the run ends" />
        <ol className="flex flex-col gap-2" aria-label="Run steps">
          {run.steps.map((s, i) => (
            <StepRow key={s.step_id} projectId={projectId} step={s} index={i} />
          ))}
        </ol>
      </div>
    </Panel>
  );
}

export function EmptyRun() {
  return (
    <Panel>
      <p className="p-2 text-xs text-fg-subtle">Run the workflow, or open a past run from the history.</p>
    </Panel>
  );
}
