import { Files, History, Play, RefreshCw } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { resultsApi } from '@/api/resultsApi';
import { statisticsApi } from '@/api/statisticsApi';
import type { StatisticsReport, StatisticsRunResult, TableSchema } from '@/api/statisticsTypes';
import type { Job, Project, ProjectFile, TableRef } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, LoadingState, Panel, Spinner } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { FileTablePicker } from '@/pages/data-studio/FileTablePicker';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { ExportBar } from '@/components/export/ExportButton';

import { AnalysisForm } from './AnalysisForm';
import { ResultView } from './ResultView';
import { DEFAULT_DRAFT, parseDraft, type StatsDraft } from './statsModel';

const TITLES: JobTitles = {
  lost: 'Lost track of the statistics job',
  failed: 'Statistical analysis failed',
  startFailed: 'Could not start the analysis',
  cancelFailed: 'Cancel request failed',
};
const RUN_KEY = 'run';

/** Latest Data Intelligence quality report of the selected table, shown as context before running. */
function QualityContextPanel({ projectId, fileId, tableId, columns }: { projectId: string; fileId: string; tableId: string; columns: string[] }) {
  const { navigate } = useNavigation();
  const q = useBackendApi(() => endpoints.getQuality(projectId, fileId, tableId), [projectId, fileId, tableId]);
  if (q.loading && !q.data && !q.error) return <Spinner label="Loading data quality report…" />;
  if (q.error?.code === 'not_analyzed')
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface-2 p-2 text-xs text-fg-muted" data-testid="quality-context">
        No Data Intelligence quality report for this table yet. Missing values, duplicates and outliers have not been reviewed.
        <Button size="sm" variant="ghost" onClick={() => navigate('data-studio')}>
          Open Data Studio
        </Button>
      </div>
    );
  if (q.error) return <ErrorState compact title="Could not load the data quality report" code={q.error.code} message={q.error.message} status={q.errorStatus} onRetry={q.refetch} />;
  if (!q.data) return null;
  const rec = q.data;
  const sel = new Set(columns);
  const relevant = rec.report.findings.filter((f) => f.severity !== 'info' && (sel.size === 0 || f.columns.length === 0 || f.columns.some((c) => sel.has(c))));
  const serious = relevant.filter((f) => f.severity === 'critical' || f.severity === 'high' || f.severity === 'medium');
  return (
    <div className={`flex flex-col gap-1 rounded-md border p-2 text-xs ${serious.length ? 'border-warning bg-warning-soft' : 'border-line bg-surface-2'}`} data-testid="quality-context">
      <p className="font-medium text-fg">
        Data quality report {rec.quality_id} · {new Date(rec.created_at).toLocaleString()} · {rec.report.row_count} rows
      </p>
      {relevant.length === 0 ? (
        <p className="text-fg-muted">No quality warnings {sel.size ? 'for the selected columns' : 'for this table'}.</p>
      ) : (
        <>
          {serious.length > 0 && <p className="text-warning">These quality issues may affect the analysis of the selected columns:</p>}
          <ul className="list-disc pl-5 text-fg-muted">
            {relevant.slice(0, 6).map((f) => (
              <li key={f.finding_id}>
                <span className="font-medium">{f.severity}</span> · {f.claim}
              </li>
            ))}
          </ul>
          {relevant.length > 6 && <p className="text-fg-subtle">and {relevant.length - 6} more in Data Studio.</p>}
        </>
      )}
    </div>
  );
}

function HistoryPanel({ projectId, nonce, selected, onSelect }: { projectId: string; nonce: number; selected: string | null; onSelect: (id: string) => void }) {
  const list = useBackendApi(() => resultsApi.list(projectId, { module: 'statistics', limit: 100 }), [projectId, nonce]);
  return (
    <Panel title="History" subtitle="Past statistics results (results index)" actions={<History size={14} aria-hidden="true" className="text-fg-subtle" />}>
      <QueryView
        state={list}
        resource="statistics history"
        compact
        isEmpty={(d) => d.length === 0}
        empty={<p className="text-xs text-fg-subtle">No statistics results in this project yet.</p>}
      >
        {(items) => (
          <ul className="flex max-h-[28rem] flex-col gap-1 overflow-auto" aria-label="Statistics history">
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
                    <Badge tone={r.status === 'completed' ? 'success' : r.status === 'partial' ? 'warning' : 'danger'}>{r.status.replace('_', ' ')}</Badge>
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

function StoredResult({ projectId, resultId }: { projectId: string; resultId: string }) {
  const r = useBackendApi(() => resultsApi.get<StatisticsReport>(projectId, resultId), [projectId, resultId]);
  if (r.error) return <ErrorState title="Could not load the result" code={r.error.code} message={r.error.message} status={r.errorStatus} onRetry={r.refetch} />;
  if (!r.data) return <LoadingState label="Loading result…" />;
  if (r.data.result.module !== 'statistics') return <ErrorState title="Not a statistics result" code="wrong_module" message={r.data.result.module} />;
  return (
    <div className="flex flex-col gap-2">
      <ExportBar projectId={projectId} module="statistics_lab" source={{ kind: 'result', result_id: r.data.result.id }} />
      <ResultView result={r.data.result} report={r.data.payload} />
    </div>
  );
}

function SchemaForm({
  projectId,
  selection,
  draft,
  onDraft,
}: {
  projectId: string;
  selection: TableRef;
  draft: StatsDraft;
  onDraft: (d: StatsDraft) => void;
}) {
  const schema = useBackendApi(() => statisticsApi.columns(projectId, selection.file_id, selection.table_id), [projectId, selection.file_id, selection.table_id]);
  const parsed = parseDraft(draft, selection.file_id, selection.table_id);
  return (
    <QueryView state={schema} resource="table columns" compact isEmpty={(d: TableSchema) => d.columns.length === 0} empty={<p className="text-xs text-fg-subtle">This table has no columns.</p>}>
      {(s) => (
        <div className="flex flex-col gap-3">
          <p className="text-xs text-fg-muted" data-testid="table-shape">
            {s.row_count.toLocaleString()} rows · {s.columns.length} columns
          </p>
          <QualityContextPanel
            projectId={projectId}
            fileId={selection.file_id}
            tableId={selection.table_id}
            columns={[...draft.variables, ...draft.groupBy, ...draft.predictors, ...(draft.xColumn ? [draft.xColumn] : [])]}
          />
          <AnalysisForm columns={s.columns} draft={draft} onChange={onDraft} errors={parsed.ok ? {} : parsed.errors} />
        </div>
      )}
    </QueryView>
  );
}

function StatisticsFiles({ project, files }: { project: Project; files: readonly ProjectFile[] }) {
  const ready = useBackendStatus().state === 'ready';
  const [selection, setSelection] = useState<TableRef>({ file_id: files[0]?.id ?? '', table_id: '' });
  const [draft, setDraft] = useState<StatsDraft>(DEFAULT_DRAFT);
  const [resultId, setResultId] = useState<string | null>(null);
  const [historyNonce, setHistoryNonce] = useState(0);
  const parsed = selection.table_id ? parseDraft(draft, selection.file_id, selection.table_id) : null;
  const parsedRef = useRef(parsed);
  parsedRef.current = parsed;

  const onFinished = useCallback((_key: string, job: Job) => {
    if (job.status === 'succeeded' && job.result) setResultId((job.result as StatisticsRunResult).result_id);
    setHistoryNonce((n) => n + 1);
  }, []);
  const startJob = useCallback(
    () => {
      const p = parsedRef.current;
      if (!p || !p.ok) return Promise.resolve({ ok: false as const, status: 422, error: { code: 'invalid_request', message: 'Fix the form first.' } });
      return statisticsApi.run(project.id, p.request);
    },
    [project.id],
  );
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const s = jobs.get(RUN_KEY);
  const active = isKeyedJobActive(s);

  const onSelection = useCallback((ref: TableRef) => {
    setSelection(ref);
    // Column choices belong to one table.
    setDraft((d) => ({ ...d, variables: [], groupBy: [], xColumn: '', predictors: [] }));
  }, []);

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="flex min-w-0 flex-col gap-3">
        <Panel title="Analyse a table" subtitle={`${files.length} files in ${project.name}`}>
          <div className="flex flex-col gap-3">
            <FileTablePicker projectId={project.id} files={files} value={selection} onChange={onSelection} />
            {selection.file_id && selection.table_id && (
              <SchemaForm key={`${selection.file_id}:${selection.table_id}`} projectId={project.id} selection={selection} draft={draft} onDraft={setDraft} />
            )}
            <div className="flex flex-wrap items-center gap-3">
              {active ? (
                <AnalyzeProgress name={draft.analysis} state={s!} onCancel={() => void jobs.cancel(RUN_KEY)} testId="statistics-progress" />
              ) : (
                <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => void jobs.start(RUN_KEY)} disabled={!ready || !parsed?.ok}>
                  Run analysis
                </Button>
              )}
              {parsed && !parsed.ok && !active && <span className="text-xs text-fg-subtle">Choose the variables the analysis needs.</span>}
            </div>
            {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
            {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Analysis cancelled.</p>}
          </div>
        </Panel>
        {resultId ? (
          <StoredResult key={resultId} projectId={project.id} resultId={resultId} />
        ) : (
          <Panel>
            <EmptyState compact icon={Play} title="No result selected" description="Run an analysis, or open a past result from the history." />
          </Panel>
        )}
      </div>
      <HistoryPanel projectId={project.id} nonce={historyNonce} selected={resultId} onSelect={setResultId} />
    </div>
  );
}

/** Statistics Lab for one project. Keyed by project id. */
export function StatisticsProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  return (
    <>
      <div className="flex items-center justify-end">
        <Button size="sm" variant="ghost" icon={<RefreshCw size={13} aria-hidden="true" />} onClick={files.refetch} disabled={!ready}>
          Refresh files
        </Button>
      </div>
      <QueryView
        state={files}
        resource="files"
        isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState
              icon={Files}
              title="No files attached"
              description="Attach CSV, Excel, JSON or Parquet files to this project in File Explorer, then analyse their tables here."
              action={
                <Button size="sm" variant="primary" onClick={() => navigate('file-explorer')}>
                  Go to File Explorer
                </Button>
              }
            />
          </Panel>
        }
      >
        {(list) => <StatisticsFiles key={list.map((f) => f.id).join(',')} project={project} files={list} />}
      </QueryView>
    </>
  );
}
