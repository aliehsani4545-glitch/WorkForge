import { Archive, FolderGit2, Pin, Plus } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { caseApi } from '@/api/caseApi';
import type { Case, CaseDetail, CaseRefIn, RefStatus } from '@/api/caseTypes';
import { endpoints } from '@/api/endpoints';
import { resultsApi } from '@/api/resultsApi';
import type { ErrorBody } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, Checkbox, EmptyState, ErrorState, Input, Table, type BadgeTone, type Column } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

const STATUS_TONE: Record<RefStatus, BadgeTone> = { present: 'success', changed: 'warning', missing: 'danger' };
type ApiError = ErrorBody & { status: number };

function NewCaseForm({ projectId, onCreated }: { projectId: string; onCreated: (d: CaseDetail) => void }) {
  const ready = useBackendStatus().state === 'ready';
  const files = useBackendApi(() => endpoints.listProjectFiles(projectId), [projectId]);
  const results = useBackendApi(() => resultsApi.list(projectId, { limit: 100 }), [projectId]);
  const [name, setName] = useState('');
  const [picked, setPicked] = useState<Record<string, CaseRefIn>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const toggle = (key: string, ref: CaseRefIn) =>
    setPicked((p) => {
      const next = { ...p };
      if (next[key]) delete next[key];
      else next[key] = ref;
      return next;
    });

  const create = async () => {
    setBusy(true);
    setError(null);
    const r = await caseApi.create(projectId, { name: name.trim(), refs: Object.values(picked) });
    setBusy(false);
    if (r.ok) {
      setName('');
      setPicked({});
      onCreated(r.data);
    } else setError({ ...r.error, status: r.status });
  };

  return (
    <section aria-label="New case" className="flex flex-col gap-2 rounded border border-border p-3">
      <Input label="Case name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
      <div className="grid gap-3 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-fg-muted">Files</span>
          {(files.data ?? []).map((f) => (
            <Checkbox key={f.id} label={f.name} checked={!!picked[`file:${f.id}`]}
              onChange={() => toggle(`file:${f.id}`, { kind: 'file', ref: f.id })} />
          ))}
          {files.data?.length === 0 && <span className="text-xs text-fg-subtle">No files attached.</span>}
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-fg-muted">Stored results</span>
          {(results.data ?? []).map((r) => (
            <Checkbox key={r.id} label={`${r.title} (${r.module})`} checked={!!picked[`result:${r.id}`]}
              onChange={() => toggle(`result:${r.id}`, { kind: 'result', ref: r.id })} />
          ))}
          {results.data?.length === 0 && <span className="text-xs text-fg-subtle">No stored results.</span>}
        </div>
      </div>
      {error && <ErrorState compact title="Could not create the case" code={error.code} message={error.message} status={error.status} />}
      <div>
        <Button size="sm" icon={<Plus size={14} aria-hidden="true" />} disabled={!ready || !name.trim()} loading={busy} onClick={() => void create()}>
          Create case
        </Button>
      </div>
    </section>
  );
}

function CaseView({ projectId, caseId, onChanged }: { projectId: string; caseId: string; onChanged: () => void }) {
  const ready = useBackendStatus().state === 'ready';
  const [version, setVersion] = useState<number | undefined>(undefined);
  const [refresh, setRefresh] = useState(0);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const state = useBackendApi(() => caseApi.get(projectId, caseId, version), [projectId, caseId, version, refresh]);

  const repin = async (d: CaseDetail) => {
    setBusy(true);
    setError(null);
    const refs: CaseRefIn[] = d.resolved.filter((x) => x.status !== 'missing')
      .map(({ ref }) => ({ kind: ref.kind, ref: ref.ref, table_id: ref.table_id ?? null, role: ref.role ?? null }));
    const r = await caseApi.addVersion(projectId, caseId, { refs, note: note.trim(), expected_version: d.case.latest_version });
    setBusy(false);
    if (r.ok) {
      setNote('');
      setVersion(undefined);
      setRefresh((n) => n + 1);
      onChanged();
    } else setError({ ...r.error, status: r.status });
  };

  const archive = async (c: Case) => {
    const r = await caseApi.update(projectId, caseId, { archived: !c.archived });
    if (r.ok) onChanged();
    else setError({ ...r.error, status: r.status });
  };

  return (
    <QueryView state={state} resource="case" compact>
      {(d) => {
        const latest = d.version.version === d.case.latest_version;
        const cols: ReadonlyArray<Column<CaseDetail['resolved'][number]>> = [
          { key: 'status', header: 'Status', render: (x) => <Badge tone={STATUS_TONE[x.status]}>{x.status}</Badge> },
          { key: 'kind', header: 'Kind', render: (x) => <span className="text-xs">{x.ref.kind.replace('_', ' ')}</span> },
          { key: 'label', header: 'Item', render: (x) => <span className="text-xs">{x.ref.label}{x.ref.role ? ` · ${x.ref.role}` : ''}</span> },
          { key: 'why', header: 'Explanation', render: (x) => <span className="text-xs text-fg-muted">{x.explanation}</span> },
        ];
        return (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-medium">
                {d.case.name} <span className="font-mono text-xs text-fg-muted">v{d.version.version}{latest ? ' (latest)' : ''}</span>
              </h3>
              <Button size="sm" variant="ghost" icon={<Archive size={12} aria-hidden="true" />} onClick={() => void archive(d.case)}>
                {d.case.archived ? 'Unarchive' : 'Archive'}
              </Button>
            </div>
            <p className="text-xs text-fg-muted">
              {d.counts.present ?? 0} unchanged · {d.counts.changed ?? 0} changed · {d.counts.missing ?? 0} missing since this version was pinned.
            </p>
            {d.resolved.length === 0
              ? <EmptyState compact icon={FolderGit2} title="This version pins no items" />
              : <Table caption="Pinned items" columns={cols} rows={d.resolved} rowKey={(x) => `${x.ref.kind}:${x.ref.ref}:${x.ref.table_id ?? ''}`} />}
            {latest && (
              <div className="flex flex-wrap items-end gap-2">
                <Input label="Note for the new version" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
                <Button size="sm" variant="secondary" icon={<Pin size={12} aria-hidden="true" />} disabled={!ready || !note.trim()} loading={busy}
                  onClick={() => void repin(d)}>
                  Pin current state as v{d.case.latest_version + 1}
                </Button>
              </div>
            )}
            {error && <ErrorState compact title="Case update failed" code={error.code} message={error.message} status={error.status} />}
            <section aria-label="Version history" className="text-xs">
              <h4 className="font-medium text-fg-muted">History</h4>
              <ul className="flex flex-col gap-1">
                {d.versions.map((v) => (
                  <li key={v.id}>
                    <button type="button" className="underline-offset-2 hover:underline" onClick={() => setVersion(v.version)}>
                      v{v.version}
                    </button>{' '}
                    <span className="font-mono text-fg-subtle">{formatDateTime(v.created_at)}</span> · {v.note} · {v.ref_count} item(s)
                  </li>
                ))}
              </ul>
            </section>
          </div>
        );
      }}
    </QueryView>
  );
}

/**
 * Analytical cases: a named set of the files, tables and results one analysis is about, pinned with their
 * fingerprints. Each change is a new permanent version; reading a case shows what changed since it was pinned.
 */
export function CasesPanel({ projectId }: { projectId: string }) {
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const cases = useBackendApi(() => caseApi.list(projectId, true), [projectId, refresh]);
  const cols: ReadonlyArray<Column<Case>> = [
    {
      key: 'name', header: 'Case', render: (c) => (
        <button type="button" className="text-left text-xs hover:underline" onClick={() => setSelected(c.id)}>
          {c.name} {c.archived && <Badge tone="neutral">archived</Badge>}
        </button>
      ),
    },
    { key: 'v', header: 'Version', align: 'right', render: (c) => <span className="font-mono text-xs">v{c.latest_version}</span> },
    { key: 'u', header: 'Updated', render: (c) => <span className="font-mono text-xs">{formatDateTime(c.updated_at)}</span> },
  ];
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-fg-muted">
          A case pins references, never copies. Fingerprints are recorded by WorkForge; versions cannot be changed or deleted.
        </p>
        <Button size="sm" variant="secondary" icon={<Plus size={14} aria-hidden="true" />} onClick={() => setCreating((v) => !v)}>
          New case
        </Button>
      </div>
      {creating && (
        <NewCaseForm projectId={projectId} onCreated={(d) => { setCreating(false); setSelected(d.case.id); setRefresh((n) => n + 1); }} />
      )}
      <QueryView state={cases} resource="cases" compact isEmpty={(l) => l.length === 0}
        empty={<EmptyState compact icon={FolderGit2} title="No cases yet" />}>
        {(list) => <Table caption="Cases" columns={cols} rows={list} rowKey={(c) => c.id} />}
      </QueryView>
      {selected && <CaseView key={selected} projectId={projectId} caseId={selected} onChanged={() => setRefresh((n) => n + 1)} />}
    </div>
  );
}
