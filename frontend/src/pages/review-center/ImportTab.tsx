import { FileUp } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { pickFiles } from '@/api/bridge';
import { endpoints } from '@/api/endpoints';
import type { ReviewImport, ReviewImportRequest } from '@/api/types';
import type { FileGrant } from '@shared/contracts/bridge';
import { QueryView } from '@/components/QueryView';
import { Button, Dialog, EmptyState, ErrorState, KeyValueList, Panel, Select, Table, type Column } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { ImportSummary } from './ImportSummary';
import { useReviewCenter } from './ReviewCenterProjectView';
import { mismatchDetails, schemaErrors, type MismatchDetails } from './reviewModel';
import type { ApiError } from './shared';

function ReviewLinkPicker({ onAttach, onCancel, busy }: { onAttach: (reviewId: string) => void; onCancel: () => void; busy: boolean }) {
  const { project } = useReviewCenter();
  const exports = useBackendApi(() => endpoints.listReviewExports(project.id), [project.id]);
  const imports = useBackendApi(() => endpoints.listReviewImports(project.id), [project.id]);
  const [choice, setChoice] = useState('');
  const options: Array<{ value: string; label: string }> = [{ value: '', label: 'Choose a review…' }];
  for (const e of exports.data ?? []) {
    if (e.document_type === 'review_package' && !options.some((o) => o.value === e.review_id)) options.push({ value: e.review_id, label: `${e.review_id} - export, round ${e.round}` });
  }
  for (const i of imports.data ?? []) {
    if (!options.some((o) => o.value === i.review_id)) options.push({ value: i.review_id, label: `${i.review_id} - import from ${i.reviewer_provider}, round ${i.round}` });
  }
  return (
    <Panel title="Which review does this report belong to?" data-testid="review-link-picker">
      <div className="flex flex-col gap-2">
        <p className="text-xs text-fg-muted">
          The file is a Markdown report without a structured WRP document. Choose the review it belongs to. It is stored as unstructured supporting
          material and is not verified.
        </p>
        {(exports.error || imports.error) && (
          <ErrorState compact title="Could not load reviews" code={(exports.error ?? imports.error)!.code} message={(exports.error ?? imports.error)!.message} />
        )}
        <div className="max-w-md">
          <Select label="Attach to review" value={choice} onChange={setChoice} options={options} />
        </div>
        <div className="flex gap-2">
          <Button variant="primary" disabled={!choice} loading={busy} onClick={() => onAttach(choice)}>
            Attach and import
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </div>
    </Panel>
  );
}

function MismatchDialog({ details, projectId, busy, onConfirm, onCancel }: { details: MismatchDetails | null; projectId: string; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  return (
    <Dialog
      open={details !== null}
      onClose={onCancel}
      alert
      dismissible={!busy}
      title="This review names a different project"
      description="The review document was written for another project. Importing it here may attach findings about other files."
      footer={
        <>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button variant="danger" onClick={onConfirm} loading={busy}>
            Import anyway
          </Button>
        </>
      }
    >
      <KeyValueList
        items={[
          { label: 'Project in the document', value: details?.document_project_id ?? 'not stated', mono: true },
          { label: 'This project', value: projectId, mono: true },
          { label: 'Review id', value: details?.review_id ?? '—', mono: true },
        ]}
      />
    </Dialog>
  );
}

const IMPORT_COLUMNS: ReadonlyArray<Column<ReviewImport>> = [
  { key: 'review', header: 'Review id', render: (i) => <span className="font-mono text-xs">{i.review_id}</span> },
  { key: 'provider', header: 'Provider', render: (i) => i.reviewer_provider },
  { key: 'round', header: 'Round', render: (i) => i.round, align: 'right' },
  { key: 'findings', header: 'Findings', render: (i) => i.finding_count, align: 'right' },
  { key: 'rejected', header: 'Rejected', render: (i) => i.rejected_findings.length, align: 'right' },
  { key: 'imported', header: 'Imported', render: (i) => formatDateTime(i.imported_at) },
];

export function ImportTab() {
  const ctx = useReviewCenter();
  const ready = useBackendStatus().state === 'ready';
  const imports = useBackendApi(() => endpoints.listReviewImports(ctx.project.id), [ctx.project.id, ctx.revision]);
  const [grant, setGrant] = useState<FileGrant | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [mismatch, setMismatch] = useState<MismatchDetails | null>(null);
  const [needsLink, setNeedsLink] = useState(false);
  const [acceptMismatch, setAcceptMismatch] = useState(false);
  const [attachTo, setAttachTo] = useState<string | null>(null);
  const [shownId, setShownId] = useState<string | null>(null);
  const shownDetail = useBackendApi(() => endpoints.getReviewImport(ctx.project.id, shownId ?? ''), [ctx.project.id, shownId], { enabled: shownId !== null });
  const shown = shownId && shownDetail.data?.import_id === shownId ? shownDetail.data : null;

  const submit = async (g: FileGrant, opts: { accept: boolean; attach: string | null }) => {
    setBusy(true);
    setError(null);
    const body: ReviewImportRequest = { grant_id: g.grant_id, accept_project_mismatch: opts.accept, attach_to_review_id: opts.attach };
    const r = await endpoints.importReview(ctx.project.id, body);
    setBusy(false);
    if (r.ok) {
      setMismatch(null);
      setNeedsLink(false);
      setGrant(null);
      setShownId(null);
      ctx.setLastImport(r.data);
      ctx.setSelectedImportId(r.data.import_id);
      ctx.bump();
      return;
    }
    if (r.error.code === 'project_mismatch') {
      setMismatch(mismatchDetails(r.error.details));
      return;
    }
    setMismatch(null);
    if (r.error.code === 'review_link_required') {
      setNeedsLink(true);
      return;
    }
    setNeedsLink(false);
    setError({ ...r.error, status: r.status });
  };

  const choose = async () => {
    setError(null);
    const r = await pickFiles({ kind: 'review', multiple: false });
    if (!r.ok) {
      setError({ ...r.error, status: r.status });
      return;
    }
    const g = r.data[0];
    if (!g) return; // cancelled
    setGrant(g);
    setAcceptMismatch(false);
    setAttachTo(null);
    ctx.setLastImport(null);
    await submit(g, { accept: false, attach: null });
  };

  const details = error?.code === 'schema_invalid' ? schemaErrors(error.details) : [];
  const summary = shown ?? ctx.lastImport;

  return (
    <div className="flex flex-col gap-3">
      <Panel title="Import a review" subtitle="WRP JSON, a ZIP containing it, or a Markdown report">
        <div className="flex flex-col gap-2">
          <p className="text-xs text-fg-muted">
            Choose the file the reviewer returned. It is stored unchanged with its SHA-256, validated against the WorkForge Review Protocol schema and
            treated as untrusted data: nothing in it is executed or applied to your files, rules or models.
          </p>
          <div className="flex items-center gap-2">
            <Button variant="primary" icon={<FileUp size={14} aria-hidden="true" />} onClick={() => void choose()} loading={busy} disabled={!ready}>
              Choose file…
            </Button>
            {grant && <span className="text-xs text-fg-muted">{grant.name}</span>}
          </div>
          {error && error.code === 'already_imported' && (
            <ErrorState compact title="Already imported" code={error.code} message={`This exact file was imported into this project before. ${error.message}`} status={error.status} />
          )}
          {error && error.code !== 'already_imported' && (
            <ErrorState compact title={error.code === 'schema_invalid' ? 'The review does not match the WRP schema' : 'Could not import the review'} code={error.code} message={error.message} status={error.status} />
          )}
          {details.length > 0 && (
            <ul className="max-h-60 list-disc overflow-auto pl-5 text-xs text-fg" data-testid="schema-errors">
              {details.map((d, i) => (
                <li key={i}>
                  <span className="font-mono">{d.path || '(root)'}</span>: {d.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Panel>

      {needsLink && grant && (
        <ReviewLinkPicker
          busy={busy}
          onCancel={() => setNeedsLink(false)}
          onAttach={(id) => {
            setAttachTo(id);
            void submit(grant, { accept: acceptMismatch, attach: id });
          }}
        />
      )}

      <MismatchDialog
        details={mismatch}
        projectId={ctx.project.id}
        busy={busy}
        onCancel={() => setMismatch(null)}
        onConfirm={() => {
          if (!grant) return;
          setAcceptMismatch(true);
          void submit(grant, { accept: true, attach: attachTo });
        }}
      />

      {shownDetail.error && shownId && (
        <ErrorState compact title="Could not load the import" code={shownDetail.error.code} message={shownDetail.error.message} status={shownDetail.errorStatus} onRetry={shownDetail.refetch} />
      )}
      {summary && <ImportSummary imp={summary} />}

      <Panel title="Imported reviews" flush>
        <div className="p-2">
          <QueryView state={imports} resource="imports" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="No reviews imported yet" />} compact>
            {(list) => (
              <Table caption="Imported reviews" columns={IMPORT_COLUMNS} rows={list} rowKey={(i) => i.import_id} onRowClick={(i) => setShownId(i.import_id)} selectedKey={shownId ?? summary?.import_id ?? null} />
            )}
          </QueryView>
        </div>
      </Panel>
    </div>
  );
}
