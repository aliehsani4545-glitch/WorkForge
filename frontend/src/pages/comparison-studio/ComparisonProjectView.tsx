import { GitCompare, History, Play } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { comparisonApi } from '@/api/comparisonApi';
import type { ComparisonKind, ComparisonRequest, ComparisonRunResult } from '@/api/comparisonTypes';
import type { Job, Project } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, LoadingState, Panel, Tabs } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { ExportBar } from '@/components/export/ExportButton';

import { ComparisonResultView } from './ComparisonResultView';
import { DatasetsForm, GraphsForm, ModelsForm, ResultsForm, ReviewsForm, SchedulesForm, WorkbooksForm } from './ComparisonForms';
import { KIND_LABELS } from './comparisonModel';

const TITLES: JobTitles = {
  lost: 'Lost track of the comparison job',
  failed: 'Comparison failed',
  startFailed: 'Could not start the comparison',
  cancelFailed: 'Cancel request failed',
};
const RUN_KEY = 'compare';
const KINDS: ComparisonKind[] = ['results', 'datasets', 'workbooks', 'schedules', 'graphs', 'models', 'reviews'];
const KIND_HELP: Record<ComparisonKind, string> = {
  results: 'Stored analysis results, metric by metric (same key, unit and compatible basis only).',
  datasets: 'Two tables: schema differences, per-column summaries and distribution tests (Data Intelligence).',
  workbooks: 'Two workbooks: formula diff (Workbook X-Ray) and cached values per cell, read-only.',
  schedules: 'Scheduling runs or scenarios: coverage, violations, fairness and objective side by side.',
  reviews: 'Two imported external reviews: finding pairs decided by independent verification.',
  graphs: 'Two Graph Studio graphs: relationships added, removed or changed (only when the edges mean the same thing).',
  models: 'Two saved models: changed assumptions, constraints and objectives (models of different kinds are not compared).',
};

function HistoryPanel({ projectId, nonce, selected, onSelect }: { projectId: string; nonce: number; selected: string | null; onSelect: (id: string) => void }) {
  const list = useBackendApi(() => comparisonApi.history(projectId, 100), [projectId, nonce]);
  return (
    <Panel title="History" subtitle="Stored comparisons (results index)" actions={<History size={14} aria-hidden="true" className="text-fg-subtle" />}>
      <QueryView state={list} resource="comparison history" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">No comparisons in this project yet.</p>}>
        {(items) => (
          <ul className="flex max-h-[32rem] flex-col gap-1 overflow-auto" aria-label="Comparison history">
            {items.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => onSelect(r.id)}
                  aria-current={selected === r.id ? 'true' : undefined}
                  className={`flex w-full flex-col items-start gap-0.5 rounded px-2 py-1 text-left text-xs hover:bg-surface-2 ${selected === r.id ? 'bg-accent-soft' : ''}`}
                >
                  <span className="font-medium text-fg">{r.title}</span>
                  <span className="flex items-center gap-1.5 text-fg-subtle">
                    <Badge tone={r.status === 'completed' ? 'success' : 'warning'}>{r.kind.replace('_comparison', '')}</Badge>
                    {new Date(r.created_at).toLocaleString()} · {r.finding_count} findings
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

function StoredComparison({ projectId, resultId }: { projectId: string; resultId: string }) {
  const r = useBackendApi(() => comparisonApi.get(projectId, resultId), [projectId, resultId]);
  if (r.error) return <ErrorState title="Could not load the comparison" code={r.error.code} message={r.error.message} status={r.errorStatus} onRetry={r.refetch} />;
  if (!r.data) return <LoadingState label="Loading comparison…" />;
  return (
    <div className="flex flex-col gap-2">
      <ExportBar projectId={projectId} module="comparison_studio" source={{ kind: 'result', result_id: r.data.result.id }} />
      <ComparisonResultView result={r.data.result} report={r.data.payload} />
    </div>
  );
}

/** Comparison Studio for one project. Keyed by project id. */
export function ComparisonProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const [kind, setKind] = useState<ComparisonKind>('results');
  const [request, setRequest] = useState<ComparisonRequest | null>(null);
  const [resultId, setResultId] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const requestRef = useRef(request);
  requestRef.current = request;

  const onFinished = useCallback((_key: string, job: Job) => {
    if (job.status === 'succeeded' && job.result) setResultId((job.result as ComparisonRunResult).result_id);
    setNonce((n) => n + 1);
  }, []);
  const startJob = useCallback(() => {
    const r = requestRef.current;
    if (!r) return Promise.resolve({ ok: false as const, status: 422, error: { code: 'invalid_request', message: 'Choose the inputs first.' } });
    return comparisonApi.start(project.id, r);
  }, [project.id]);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const s = jobs.get(RUN_KEY);
  const active = isKeyedJobActive(s);
  const onRequest = useCallback((r: ComparisonRequest | null) => setRequest(r), []);
  const formProps = { projectId: project.id, onRequest };

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="flex min-w-0 flex-col gap-3">
        <Panel title="Compare" subtitle={`Project ${project.name}`}>
          <Tabs
            label="Comparison kind"
            items={KINDS.map((k) => ({ value: k, label: KIND_LABELS[k] }))}
            value={kind}
            onChange={(k) => {
              setKind(k);
              setRequest(null);
            }}
          >
            <div className="flex flex-col gap-3 pt-3">
              <p className="text-xs text-fg-muted">{KIND_HELP[kind]}</p>
              {kind === 'results' && <ResultsForm key="results" {...formProps} />}
              {kind === 'datasets' && <DatasetsForm key="datasets" {...formProps} />}
              {kind === 'workbooks' && <WorkbooksForm key="workbooks" {...formProps} />}
              {kind === 'schedules' && <SchedulesForm key="schedules" {...formProps} />}
              {kind === 'reviews' && <ReviewsForm key="reviews" {...formProps} />}
              {kind === 'graphs' && <GraphsForm key="graphs" {...formProps} />}
              {kind === 'models' && <ModelsForm key="models" {...formProps} />}
              <div className="flex flex-wrap items-center gap-3">
                {active ? (
                  <AnalyzeProgress name={KIND_LABELS[kind]} state={s!} onCancel={() => void jobs.cancel(RUN_KEY)} testId="comparison-progress" />
                ) : (
                  <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => void jobs.start(RUN_KEY)} disabled={!ready || !request || request.kind !== kind}>
                    Run comparison
                  </Button>
                )}
                {!request && !active && <span className="text-xs text-fg-subtle">Choose the inputs to compare.</span>}
              </div>
              {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
              {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Comparison cancelled.</p>}
            </div>
          </Tabs>
        </Panel>
        {resultId ? (
          <StoredComparison key={resultId} projectId={project.id} resultId={resultId} />
        ) : (
          <Panel>
            <EmptyState compact icon={GitCompare} title="No comparison selected" description="Run a comparison, or open a stored one from the history." />
          </Panel>
        )}
      </div>
      <HistoryPanel projectId={project.id} nonce={nonce} selected={resultId} onSelect={setResultId} />
    </div>
  );
}
