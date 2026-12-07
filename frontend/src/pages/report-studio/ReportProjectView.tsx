import { Copy, FileText, Plus, RefreshCw, Save, Trash2 } from 'lucide-react';
import { useEffect, useState } from 'react';

import type { ReportFormat } from '@shared/contracts/bridge';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { reportsApi } from '@/api/reportsApi';
import type { ReportDefinition } from '@/api/reportsTypes';
import { resultsApi } from '@/api/resultsApi';
import type { Project } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, Panel, Spinner } from '@/components/ui';
import { ExportButton } from '@/components/export/ExportButton';

import { ReportEditor } from './ReportEditor';
import { ReportPreview } from './ReportPreview';
import { draftProblems, draftToBody, EXCLUDED_MODULES, FORMAT_LABELS, FORMATS, sameDraft, toDraft, type ReportDraft } from './reportModel';

interface ActionError {
  title: string;
  code: string;
  message: string;
  status?: number;
}

function SaveAsMenu({ projectId, reportId, disabled }: { projectId: string; reportId: string; disabled: boolean }) {
  const [busy, setBusy] = useState<ReportFormat | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<ActionError | null>(null);

  const saveAs = async (format: ReportFormat) => {
    setBusy(format);
    setMessage(null);
    setError(null);
    const r = await reportsApi.save(projectId, reportId, format);
    setBusy(null);
    if (!r.ok) setError({ title: `Could not save the ${FORMAT_LABELS[format]} report`, code: r.error.code, message: r.error.message, status: r.status });
    else if (r.data.saved) setMessage(`Saved ${r.data.file_name ?? ''} (${r.data.size_bytes ?? 0} bytes).`);
    else setMessage('Save cancelled.');
  };

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Save as">
        <span className="text-xs font-medium text-fg-muted">Save as</span>
        {FORMATS.map((f) => (
          <Button key={f} size="sm" disabled={disabled || busy !== null} loading={busy === f} onClick={() => void saveAs(f)} aria-label={`Save as ${FORMAT_LABELS[f]}`}>
            {f.toUpperCase()}
          </Button>
        ))}
      </div>
      {disabled && <p className="text-xs text-fg-subtle">Save your changes first: files are rendered from the saved report.</p>}
      {message && (
        <p className="text-xs text-fg-muted" role="status">
          {message}
        </p>
      )}
      {error && <ErrorState compact title={error.title} code={error.code} message={error.message} status={error.status} />}
    </div>
  );
}

function ReportWorkspace({ project, report, onSaved, onDeleted, onDuplicated }: { project: Project; report: ReportDefinition; onSaved: (r: ReportDefinition) => void; onDeleted: () => void; onDuplicated: (r: ReportDefinition) => void }) {
  const ready = useBackendStatus().state === 'ready';
  const [draft, setDraft] = useState<ReportDraft>(() => toDraft(report));
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState<ActionError | null>(null);
  const results = useBackendApi(() => resultsApi.list(project.id, { limit: 200 }), [project.id]);
  const preview = useBackendApi(() => reportsApi.preview(project.id, report.id), [project.id, report.id, report.version]);

  // Reset the draft only when another report or a new version arrives, never on a refetch of the same version
  // (that would discard what the user is typing).
  useEffect(() => setDraft(toDraft(report)), [report.id, report.version]);

  const dirty = !sameDraft(draft, toDraft(report));
  const problems = draftProblems(draft);
  const pickable = (results.data ?? []).filter((r) => !EXCLUDED_MODULES.has(r.module));

  const save = async () => {
    setSaving(true);
    setError(null);
    const r = await reportsApi.update(project.id, report.id, draftToBody(draft, report.version));
    setSaving(false);
    if (!r.ok) {
      setError({ title: r.error.code === 'report_conflict' ? 'The report was changed elsewhere' : 'Could not save the report', code: r.error.code, message: r.error.message, status: r.status });
      return;
    }
    onSaved(r.data);
  };

  const duplicate = async () => {
    setError(null);
    const r = await reportsApi.duplicate(project.id, report.id);
    if (!r.ok) setError({ title: 'Could not duplicate the report', code: r.error.code, message: r.error.message, status: r.status });
    else onDuplicated(r.data);
  };

  const remove = async () => {
    setError(null);
    const r = await reportsApi.remove(project.id, report.id);
    if (!r.ok) setError({ title: 'Could not delete the report', code: r.error.code, message: r.error.message, status: r.status });
    else onDeleted();
  };

  return (
    <div className="grid min-w-0 gap-3 xl:grid-cols-2">
      <Panel
        title="Editor"
        subtitle={`Version ${report.version}${dirty ? ' · unsaved changes' : ''}`}
        actions={
          <>
            <Button size="sm" variant="primary" icon={<Save size={13} />} loading={saving} disabled={!ready || !dirty || problems.length > 0} onClick={() => void save()}>
              Save
            </Button>
            <Button size="sm" variant="ghost" icon={<Copy size={13} />} disabled={!ready} onClick={() => void duplicate()}>
              Duplicate
            </Button>
            {confirmDelete ? (
              <>
                <Button size="sm" variant="danger" onClick={() => void remove()}>
                  Confirm delete
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                  Keep
                </Button>
              </>
            ) : (
              <Button size="sm" variant="ghost" icon={<Trash2 size={13} />} disabled={!ready} onClick={() => setConfirmDelete(true)}>
                Delete
              </Button>
            )}
          </>
        }
      >
        <div className="flex flex-col gap-2">
          {error && <ErrorState compact title={error.title} code={error.code} message={error.message} status={error.status} />}
          {results.error && <ErrorState compact title="Could not load the results index" code={results.error.code} message={results.error.message} status={results.errorStatus} onRetry={results.refetch} />}
          {dirty && problems.length > 0 && (
            <ul className="list-disc pl-5 text-xs text-warning" aria-label="Problems">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          <ReportEditor draft={draft} results={pickable} onChange={setDraft} />
        </div>
      </Panel>
      <Panel
        title="Preview"
        subtitle="Resolved from the saved report and the results index"
        actions={<Button size="icon" variant="ghost" aria-label="Refresh preview" disabled={!ready} onClick={preview.refetch} icon={<RefreshCw size={14} />} />}
      >
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <SaveAsMenu projectId={project.id} reportId={report.id} disabled={!ready || dirty} />
            <ExportButton projectId={project.id} module="report_studio" source={dirty ? null : { kind: 'report', report_id: report.id }}
              label="Export (all formats)" disabledReason="Save the report first; exports read the saved version" />
          </div>
          <QueryView state={preview} resource="report preview" compact>
            {(data) => <ReportPreview report={data} />}
          </QueryView>
        </div>
      </Panel>
    </div>
  );
}

export function ReportProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const [nonce, setNonce] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [current, setCurrent] = useState<ReportDefinition | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<ActionError | null>(null);
  const list = useBackendApi(() => reportsApi.list(project.id), [project.id, nonce]);
  const loaded = useBackendApi(() => reportsApi.get(project.id, selected ?? ''), [project.id, selected], { enabled: selected !== null });

  useEffect(() => {
    const data = loaded.data;
    if (data && data.id === selected) setCurrent((cur) => (cur && cur.id === data.id && cur.version >= data.version ? cur : data));
  }, [loaded.data, selected]);

  const select = (id: string | null, def: ReportDefinition | null = null) => {
    setSelected(id);
    setCurrent(def);
  };

  const create = async () => {
    setCreating(true);
    setError(null);
    const r = await reportsApi.create(project.id, { title: 'Untitled report', description: '', audience: '', sections: [] });
    setCreating(false);
    if (!r.ok) {
      setError({ title: 'Could not create a report', code: r.error.code, message: r.error.message, status: r.status });
      return;
    }
    setNonce((n) => n + 1);
    select(r.data.id, r.data);
  };

  return (
    <div className="grid min-w-0 gap-3 lg:grid-cols-[260px_minmax(0,1fr)]">
      <Panel
        title="Reports"
        actions={
          <Button size="sm" variant="primary" icon={<Plus size={13} />} loading={creating} disabled={!ready} onClick={() => void create()}>
            New report
          </Button>
        }
      >
        {error && <ErrorState compact title={error.title} code={error.code} message={error.message} status={error.status} />}
        <QueryView
          state={list}
          resource="reports"
          compact
          isEmpty={(d) => d.length === 0}
          empty={<EmptyState compact icon={FileText} title="No reports yet" description="Create a report and add text, analysis results, a side-by-side table and the methodology." />}
        >
          {(reports) => (
            <ul className="flex flex-col gap-1" aria-label="Reports">
              {reports.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    aria-current={selected === r.id ? 'true' : undefined}
                    onClick={() => select(r.id)}
                    className={`flex w-full flex-col rounded-md border px-2 py-1.5 text-left text-xs ${selected === r.id ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-3'}`}
                  >
                    <span className="font-medium text-fg">{r.title}</span>
                    <span className="text-fg-subtle">
                      {r.section_count} section(s) · v{r.version} · {new Date(r.updated_at).toLocaleString()}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </QueryView>
      </Panel>
      <div className="min-w-0">
        {selected === null ? (
          <Panel>
            <EmptyState compact icon={FileText} title="No report selected" description="Select a report or create a new one." />
          </Panel>
        ) : loaded.error && !current ? (
          <ErrorState title="Could not load the report" code={loaded.error.code} message={loaded.error.message} status={loaded.errorStatus} onRetry={loaded.refetch} />
        ) : !current ? (
          <Spinner label="Loading report…" />
        ) : (
          <>
            <div className="mb-2 flex items-center gap-2 text-xs text-fg-subtle">
              <Badge>{current.id}</Badge> {project.name}
            </div>
            <ReportWorkspace
              key={current.id}
              project={project}
              report={current}
              onSaved={(r) => {
                setCurrent(r);
                setNonce((n) => n + 1);
              }}
              onDuplicated={(r) => {
                setNonce((n) => n + 1);
                select(r.id, r);
              }}
              onDeleted={() => {
                setNonce((n) => n + 1);
                select(null);
              }}
            />
          </>
        )}
      </div>
    </div>
  );
}
