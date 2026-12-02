import { LayoutTemplate, Plus, Workflow as WorkflowIcon } from 'lucide-react';
import { useCallback, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { modelStudioApi } from '@/api/modelStudioApi';
import type { OperationInfo, TemplateInfo, Workflow } from '@/api/modelStudioTypes';
import type { Project, ProjectFile } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, Panel } from '@/components/ui';

import { EmptyRun, RUN_TONE, RunDetail, RunHistory, RunPanel } from './RunViews';
import { WorkflowEditor } from './WorkflowEditor';
import { emptyWorkflow } from './workflowModel';

type Selection = { kind: 'none' } | { kind: 'new' } | { kind: 'workflow'; id: string };

function TemplatesPanel({ projectId, templates, onCreated }: { projectId: string; templates: TemplateInfo[]; onCreated: (w: Workflow) => void }) {
  const ready = useBackendStatus().state === 'ready';
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<{ code: string; message: string; status: number } | null>(null);
  return (
    <Panel title="Templates" subtitle="Runnable multi-engine workflows" actions={<LayoutTemplate size={14} aria-hidden="true" className="text-fg-subtle" />}>
      <ul className="flex flex-col gap-2" aria-label="Workflow templates">
        {templates.map((t) => (
          <li key={t.id} className="flex flex-col gap-1 rounded-md border border-line p-2">
            <p className="text-xs font-medium text-fg">{t.name}</p>
            <p className="text-[11px] text-fg-muted">{t.description}</p>
            <details className="text-[11px] text-fg-subtle">
              <summary className="cursor-pointer">Data flow</summary>
              <ul className="list-disc pl-4">
                {t.data_flow.map((d, i) => (
                  <li key={i}>{d}</li>
                ))}
              </ul>
            </details>
            <Button
              size="sm"
              aria-label={`Use template ${t.name}`}
              loading={busy === t.id}
              disabled={!ready || busy !== null}
              onClick={async () => {
                setBusy(t.id);
                setError(null);
                const r = await modelStudioApi.fromTemplate(projectId, t.id);
                setBusy(null);
                if (r.ok) onCreated(r.data);
                else setError({ code: r.error.code, message: r.error.message, status: r.status });
              }}
            >
              Use template
            </Button>
          </li>
        ))}
      </ul>
      {error && <ErrorState compact title="Could not create the workflow" code={error.code} message={error.message} status={error.status} />}
    </Panel>
  );
}

function WorkflowWorkspace({ project, workflowId, operations, files, onChanged, onDeleted }: { project: Project; workflowId: string; operations: OperationInfo[]; files: readonly ProjectFile[]; onChanged: () => void; onDeleted: () => void }) {
  const [version, setVersion] = useState(0);
  const wf = useBackendApi(() => modelStudioApi.get(project.id, workflowId), [project.id, workflowId, version]);
  const [runNonce, setRunNonce] = useState(0);
  const [runId, setRunId] = useState<string | null>(null);
  const [follow, setFollow] = useState(false);
  const onStarted = useCallback(() => {
    setFollow(true);
    setRunNonce((n) => n + 1);
  }, []);
  const onFinished = useCallback(() => {
    setRunNonce((n) => n + 1);
    onChanged();
  }, [onChanged]);
  const onSelectRun = useCallback((id: string, byUser: boolean) => {
    setRunId(id);
    if (byUser) setFollow(false);
  }, []);
  if (wf.error) return <ErrorState title="Could not load the workflow" code={wf.error.code} message={wf.error.message} status={wf.errorStatus} onRetry={wf.refetch} />;
  if (!wf.data) return <Panel><p className="p-2 text-xs text-fg-subtle">Loading workflow…</p></Panel>;
  const w = wf.data;
  return (
    <div className="grid gap-3 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <WorkflowEditor
        key={`${w.id}:${w.version}`}
        projectId={project.id}
        workflow={w}
        initial={w}
        operations={operations}
        onSaved={() => {
          setVersion((v) => v + 1);
          onChanged();
        }}
        onDeleted={onDeleted}
      />
      <div className="flex min-w-0 flex-col gap-3">
        <RunPanel key={`${w.id}:${w.version}`} projectId={project.id} workflow={w} files={files} onStarted={onStarted} onFinished={onFinished} />
        <RunHistory projectId={project.id} workflowId={w.id} nonce={runNonce} selected={runId} follow={follow} onSelect={onSelectRun} />
        {runId ? <RunDetail key={runId} projectId={project.id} workflowId={w.id} runId={runId} /> : <EmptyRun />}
      </div>
    </div>
  );
}

/** Model Studio for one project. Keyed by project id. */
export function ModelStudioProjectView({ project }: { project: Project }) {
  const operations = useBackendApi(() => modelStudioApi.operations(project.id), [project.id]);
  const templates = useBackendApi(() => modelStudioApi.templates(project.id), [project.id]);
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  const [nonce, setNonce] = useState(0);
  const list = useBackendApi(() => modelStudioApi.list(project.id), [project.id, nonce]);
  const [sel, setSel] = useState<Selection>({ kind: 'none' });
  const refresh = useCallback(() => setNonce((n) => n + 1), []);
  const opened = (w: Workflow) => {
    refresh();
    setSel({ kind: 'workflow', id: w.id });
  };

  return (
    <div className="grid gap-3 xl:grid-cols-[18rem_minmax(0,1fr)]" data-testid="model-studio-project">
      <div className="flex min-w-0 flex-col gap-3">
        <Panel
          title="Workflows"
          subtitle={project.name}
          actions={
            <Button size="sm" variant="ghost" icon={<Plus size={12} aria-hidden="true" />} onClick={() => setSel({ kind: 'new' })}>
              New
            </Button>
          }
        >
          <QueryView state={list} resource="workflows" compact isEmpty={(d) => d.length === 0} empty={<p className="text-xs text-fg-subtle">No workflows yet. Start from a template or create a new one.</p>}>
            {(items) => (
              <ul className="flex flex-col gap-1" aria-label="Workflows">
                {items.map((w) => (
                  <li key={w.id}>
                    <button
                      type="button"
                      onClick={() => setSel({ kind: 'workflow', id: w.id })}
                      aria-current={sel.kind === 'workflow' && sel.id === w.id ? 'true' : undefined}
                      className={`flex w-full flex-col items-start gap-0.5 rounded px-2 py-1 text-left text-xs hover:bg-surface-2 ${sel.kind === 'workflow' && sel.id === w.id ? 'bg-accent-soft' : ''}`}
                    >
                      <span className="font-medium text-fg">{w.name}</span>
                      <span className="flex items-center gap-1.5 text-fg-subtle">
                        v{w.version} · {w.step_count} steps
                        {w.last_run_status && <Badge tone={RUN_TONE[w.last_run_status as keyof typeof RUN_TONE] ?? 'neutral'}>{w.last_run_status}</Badge>}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </QueryView>
        </Panel>
        <QueryView state={templates} resource="templates" compact>
          {(t) => <TemplatesPanel projectId={project.id} templates={t} onCreated={opened} />}
        </QueryView>
      </div>
      <div className="min-w-0">
        <QueryView state={operations} resource="operations">
          {(ops) => {
            if (sel.kind === 'new')
              return <WorkflowEditor key="new" projectId={project.id} workflow={null} initial={emptyWorkflow()} operations={ops} onSaved={opened} />;
            if (sel.kind === 'workflow')
              return (
                <WorkflowWorkspace
                  key={sel.id}
                  project={project}
                  workflowId={sel.id}
                  operations={ops}
                  files={files.data ?? []}
                  onChanged={refresh}
                  onDeleted={() => {
                    refresh();
                    setSel({ kind: 'none' });
                  }}
                />
              );
            return (
              <Panel>
                <EmptyState
                  icon={WorkflowIcon}
                  title="No workflow selected"
                  description="Open a workflow, start from a template, or create a new one. A workflow chains engine operations; later steps can use the results of earlier ones."
                />
              </Panel>
            );
          }}
        </QueryView>
      </div>
    </div>
  );
}
