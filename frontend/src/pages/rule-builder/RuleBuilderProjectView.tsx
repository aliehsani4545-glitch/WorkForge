import { ListChecks, Play, Plus, RefreshCw } from 'lucide-react';
import { useCallback, useMemo, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ErrorBody, Job, Project, ProjectFile, Rule, RuleTemplate } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { ExportBar } from '@/components/export/ExportButton';
import { Button, Dialog, EmptyState, ErrorState, Input, LoadingState, Panel, cn } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { fmtNum } from '@/pages/data-studio/qualityModel';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';
import { formatDateTime } from '@/lib/format';

import { RuleEditor } from './RuleEditor';
import { RulesList } from './RulesList';
import { RunView } from './RunView';
import { filterRules, runIdFromJob } from './ruleModel';

const RUN_KEY = 'run';
const RUN_TITLES: JobTitles = {
  lost: 'Lost track of the rule run',
  failed: 'Rule run failed',
  startFailed: 'Could not start the rule run',
  cancelFailed: 'Cancel request failed',
};

type EditorState = { mode: 'closed' } | { mode: 'create' } | { mode: 'edit'; rule: Rule };

function DeleteRuleDialog({ projectId, rule, onClose, onDeleted }: { projectId: string; rule: Rule | null; onClose: () => void; onDeleted: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const close = () => {
    setError(null);
    onClose();
  };
  const confirm = async () => {
    if (!rule) return;
    setBusy(true);
    setError(null);
    const r = await endpoints.deleteRule(projectId, rule.id);
    setBusy(false);
    if (r.ok) onDeleted();
    else setError({ ...r.error, status: r.status });
  };
  return (
    <Dialog
      open={rule !== null}
      onClose={close}
      alert
      size="sm"
      dismissible={!busy}
      title="Delete rule"
      description={<>Delete “{rule?.name}”? Past runs keep their results. This cannot be undone.</>}
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => void confirm()} loading={busy}>
            Delete rule
          </Button>
        </>
      }
    >
      {error && <ErrorState compact title="Could not delete the rule" code={error.code} message={error.message} status={error.status} />}
    </Dialog>
  );
}

function RunsSection({ projectId, fileName, selectedRunId, onSelectRun, runsState }: {
  projectId: string;
  fileName: (id: string) => string | undefined;
  selectedRunId: string | null;
  onSelectRun: (id: string) => void;
  runsState: ReturnType<typeof useBackendApi<import('@/api/types').RuleRunSummary[]>>;
}) {
  const run = useBackendApi(() => endpoints.getRuleRun(projectId, selectedRunId ?? ''), [projectId, selectedRunId], { enabled: selectedRunId !== null });
  const current = run.data && run.data.run_id === selectedRunId ? run.data : undefined;
  return (
    <div className="grid gap-3 xl:grid-cols-[260px_1fr]">
      <Panel title="Run history" flush>
        <div className="max-h-[480px] overflow-auto p-2">
          <QueryView state={runsState} resource="runs" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="No runs yet" />} compact>
            {(runs) => (
              <ul className="flex flex-col gap-1" aria-label="Rule runs">
                {runs.map((r) => (
                  <li key={r.run_id}>
                    <button
                      type="button"
                      onClick={() => onSelectRun(r.run_id)}
                      aria-current={r.run_id === selectedRunId ? 'true' : undefined}
                      className={cn(
                        'w-full rounded-md border px-2 py-1.5 text-left text-xs',
                        r.run_id === selectedRunId ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2',
                      )}
                    >
                      <span className="block font-medium text-fg">{formatDateTime(r.created_at)}</span>
                      <span className="block text-fg-muted">
                        {r.hard_violations} hard · penalty {fmtNum(r.soft_penalty)} · {r.rules_passed}✓ {r.rules_violated}✗ {r.rules_errored}!
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </QueryView>
        </div>
      </Panel>
      <Panel title="Run results">
        {selectedRunId === null ? (
          <EmptyState compact icon={ListChecks} title="No run selected" description="Run rules or pick a run from the history." />
        ) : run.error ? (
          <ErrorState compact title="Could not load the run" code={run.error.code} message={run.error.message} status={run.errorStatus} onRetry={run.refetch} />
        ) : current ? (
          <div className="flex flex-col gap-3">
            <ExportBar projectId={projectId} module="rule_builder" source={{ kind: 'rule_run', run_id: current.run_id }} />
            <RunView run={current} fileName={fileName} />
          </div>
        ) : (
          <LoadingState label="Loading run…" />
        )}
      </Panel>
    </div>
  );
}

function RuleBuilderContent({ project, files, templates }: { project: Project; files: readonly ProjectFile[]; templates: readonly RuleTemplate[] | undefined }) {
  const ready = useBackendStatus().state === 'ready';
  const rules = useBackendApi(() => endpoints.listRules(project.id), [project.id]);
  const runs = useBackendApi(() => endpoints.listRuleRuns(project.id), [project.id]);
  const [query, setQuery] = useState('');
  const [editor, setEditor] = useState<EditorState>({ mode: 'closed' });
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [toggling, setToggling] = useState<ReadonlySet<string>>(new Set());
  const [toggleError, setToggleError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [deleting, setDeleting] = useState<Rule | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [badRunResult, setBadRunResult] = useState(false);
  const runIds = useRef<string[]>([]);

  const fileName = useCallback((id: string) => files.find((f) => f.id === id)?.name, [files]);
  const visible = useMemo(() => filterRules(rules.data ?? [], query), [rules.data, query]);
  const knownIds = new Set((rules.data ?? []).map((r) => r.id));
  const selectedIds = [...selected].filter((id) => knownIds.has(id));
  const enabledCount = (rules.data ?? []).filter((r) => r.enabled).length;

  const refetchRuns = runs.refetch;
  const onRunFinished = useCallback(
    (_key: string, job: Job) => {
      if (job.status !== 'succeeded') return;
      const id = runIdFromJob(job);
      setBadRunResult(id === null);
      if (id) setRunId(id);
      refetchRuns();
    },
    [refetchRuns],
  );
  const startRun = useCallback(() => endpoints.startRuleRun(project.id, { rule_ids: runIds.current }), [project.id]);
  const jobs = useKeyedJobs(startRun, onRunFinished, RUN_TITLES);
  const runState = jobs.get(RUN_KEY);
  const running = isKeyedJobActive(runState);

  const run = (ids: string[]) => {
    runIds.current = ids;
    setBadRunResult(false);
    void jobs.start(RUN_KEY);
  };

  const toggleEnabled = async (r: Rule) => {
    setToggling((s) => new Set(s).add(r.id));
    setToggleError(null);
    const res = await endpoints.updateRule(project.id, r.id, { enabled: !r.enabled });
    setToggling((s) => {
      const n = new Set(s);
      n.delete(r.id);
      return n;
    });
    if (!res.ok) setToggleError({ ...res.error, status: res.status });
    rules.refetch();
  };

  return (
    <>
      {editor.mode !== 'closed' && (
        <RuleEditor
          key={editor.mode === 'edit' ? `${editor.rule.id}:${editor.rule.version}` : 'new'}
          projectId={project.id}
          files={files}
          templates={templates}
          rule={editor.mode === 'edit' ? editor.rule : null}
          onCancel={() => setEditor({ mode: 'closed' })}
          onSaved={() => {
            setEditor({ mode: 'closed' });
            rules.refetch();
          }}
        />
      )}

      <Panel
        title="Rules"
        subtitle={rules.data ? `${rules.data.length} rules · ${enabledCount} enabled · ordered by priority` : undefined}
        actions={
          <>
            <Button size="icon" variant="ghost" aria-label="Refresh rules" onClick={rules.refetch} disabled={!ready}>
              <RefreshCw size={14} aria-hidden="true" />
            </Button>
            <Button size="sm" variant="primary" icon={<Plus size={13} aria-hidden="true" />} onClick={() => setEditor({ mode: 'create' })} disabled={editor.mode !== 'closed'}>
              New rule
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-72">
              <Input label="Search rules" type="search" placeholder="Name, kind, tag, explanation…" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <div className="flex items-center gap-2 pb-0.5">
              {running ? (
                <AnalyzeProgress name="rules" state={runState!} onCancel={() => void jobs.cancel(RUN_KEY)} testId="run-progress" />
              ) : (
                <>
                  <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => run([])} disabled={!ready || enabledCount === 0}>
                    Run all enabled ({enabledCount})
                  </Button>
                  <Button variant="secondary" icon={<Play size={14} aria-hidden="true" />} onClick={() => run(selectedIds)} disabled={!ready || selectedIds.length === 0}>
                    Run selected ({selectedIds.length})
                  </Button>
                </>
              )}
            </div>
          </div>
          {runState?.error && !running && <ErrorState compact title={runState.error.title} code={runState.error.code} message={runState.error.message} status={runState.error.status} />}
          {runState?.job?.status === 'cancelled' && !runState.error && <p className="text-xs text-warning">Rule run cancelled.</p>}
          {badRunResult && <ErrorState compact title="Unexpected run result" code="unexpected_result" message="The job succeeded but did not return a run id." />}
          {toggleError && <ErrorState compact title="Could not change the rule" code={toggleError.code} message={toggleError.message} status={toggleError.status} />}
          <QueryView
            state={rules}
            resource="rules"
            isEmpty={(d) => d.length === 0}
            empty={
              <EmptyState
                compact
                icon={ListChecks}
                title="No rules yet"
                description="Create a rule from scratch or start from a template."
                action={
                  <Button size="sm" variant="primary" onClick={() => setEditor({ mode: 'create' })} disabled={editor.mode !== 'closed'}>
                    New rule
                  </Button>
                }
              />
            }
          >
            {() => (
              <RulesList
                rules={visible}
                fileName={fileName}
                selected={selected}
                onSelect={(id, on) =>
                  setSelected((s) => {
                    const n = new Set(s);
                    if (on) n.add(id);
                    else n.delete(id);
                    return n;
                  })
                }
                onToggleEnabled={(r) => void toggleEnabled(r)}
                toggling={toggling}
                onEdit={(r) => setEditor({ mode: 'edit', rule: r })}
                onDelete={setDeleting}
                disabled={!ready}
              />
            )}
          </QueryView>
        </div>
      </Panel>

      <RunsSection projectId={project.id} fileName={fileName} selectedRunId={runId} onSelectRun={setRunId} runsState={runs} />

      <DeleteRuleDialog
        projectId={project.id}
        rule={deleting}
        onClose={() => setDeleting(null)}
        onDeleted={() => {
          setDeleting(null);
          rules.refetch();
        }}
      />
    </>
  );
}

/** Rule Builder for one project. Keyed by project id. */
export function RuleBuilderProjectView({ project }: { project: Project }) {
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  const templates = useBackendApi(() => endpoints.listRuleTemplates(), []);
  return (
    <QueryView state={files} resource="files">
      {(list) => (
        <>
          {list.length === 0 && (
            <Panel>
              <EmptyState compact icon={ListChecks} title="No files attached" description="Rules are bound to a table of an attached file. Attach data files in File Explorer to create or run rules." />
            </Panel>
          )}
          {templates.error && (
            <ErrorState compact title="Could not load rule templates" code={templates.error.code} message={templates.error.message} status={templates.errorStatus} onRetry={templates.refetch} />
          )}
          <RuleBuilderContent project={project} files={list} templates={templates.data} />
        </>
      )}
    </QueryView>
  );
}
