import { CheckCircle2 } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ReviewExportRecord } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, ErrorState, KeyValueList, Panel, Table, type Column } from '@/components/ui';
import { formatBytes, formatDateTime } from '@/lib/format';

import { ExportForm } from './ExportForm';
import { EXPORT_KEY, useReviewCenter } from './ReviewCenterProjectView';
import { SaveExportButton } from './shared';

export function SendToClaudeSteps() {
  return (
    <div className="flex flex-col gap-1" data-testid="send-steps">
      <p className="text-xs font-semibold text-fg">How to send this to Claude (or another reviewer)</p>
      <ol className="list-decimal space-y-0.5 pl-5 text-xs text-fg-muted">
        <li>Save the package to disk with “Save to disk…”.</li>
        <li>Open claude.ai (or the reviewer of your choice) in your browser and start a new conversation.</li>
        <li>Attach the ZIP package (or the JSON / Markdown file).</li>
        <li>Paste the content of REVIEWER_INSTRUCTIONS.md from the package, or tell the reviewer to follow it.</li>
        <li>Ask for the review as WRP JSON (WorkForge Review Protocol), plus an optional Markdown report.</li>
        <li>Save the reviewer&apos;s JSON to a file and import it on the “Import review” tab.</li>
      </ol>
      <p className="text-[11px] text-fg-subtle">WorkForge never uploads anything. You decide what leaves this computer.</p>
    </div>
  );
}

function ExportSuccess({ record, onDismiss }: { record: ReviewExportRecord; onDismiss: () => void }) {
  const { project } = useReviewCenter();
  return (
    <Panel
      title="Export ready"
      data-testid="export-success"
      actions={
        <Button size="sm" variant="ghost" onClick={onDismiss}>
          New export
        </Button>
      }
    >
      <div className="flex flex-col gap-3">
        <p className="flex items-center gap-2 text-[13px] text-success">
          <CheckCircle2 size={16} aria-hidden="true" /> The review package was written to the project&apos;s exports folder.
        </p>
        <KeyValueList
          items={[
            { label: 'Review id', value: record.review_id, mono: true },
            { label: 'Round', value: String(record.round) },
            { label: 'SHA-256', value: record.sha256, mono: true },
            { label: 'Size', value: formatBytes(record.size_bytes) },
            { label: 'File', value: record.file_name, mono: true },
          ]}
        />
        <SaveExportButton projectId={project.id} exportId={record.review_id} size="md" />
        <SendToClaudeSteps />
      </div>
    </Panel>
  );
}

export function ExportsHistory({ documentType }: { documentType?: ReviewExportRecord['document_type'] }) {
  const { project, revision } = useReviewCenter();
  const exports = useBackendApi(() => endpoints.listReviewExports(project.id), [project.id, revision]);
  const columns: ReadonlyArray<Column<ReviewExportRecord>> = [
    { key: 'id', header: 'Review id', render: (r) => <span className="font-mono text-xs">{r.review_id}</span> },
    {
      key: 'type',
      header: 'Type',
      render: (r) => <Badge tone={r.document_type === 'review_package' ? 'info' : 'accent'}>{r.document_type === 'review_package' ? 'Review package' : 'Verification response'}</Badge>,
    },
    { key: 'round', header: 'Round', render: (r) => r.round, align: 'right' },
    { key: 'mode', header: 'Mode / format', render: (r) => (r.document_type === 'verification_response' ? r.format : `${r.mode} · ${r.format}`) },
    { key: 'size', header: 'Size', render: (r) => formatBytes(r.size_bytes), align: 'right' },
    { key: 'created', header: 'Created', render: (r) => formatDateTime(r.created_at) },
    { key: 'save', header: 'Save', render: (r) => <SaveExportButton projectId={project.id} exportId={r.review_id} label="Save…" /> },
  ];
  return (
    <Panel title="Exports history" subtitle="Review packages and verification responses, newest first" flush>
      <div className="p-2">
        <QueryView state={exports} resource="exports" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="No exports yet" />} compact>
          {(list) => {
            const rows = documentType ? list.filter((r) => r.document_type === documentType) : list;
            return rows.length === 0 ? <EmptyState compact title="No exports of this type yet" /> : <Table caption="Exports history" columns={columns} rows={rows} rowKey={(r) => r.review_id} />;
          }}
        </QueryView>
      </div>
    </Panel>
  );
}

export function ExportTab() {
  const ctx = useReviewCenter();
  const files = useBackendApi(() => endpoints.listProjectFiles(ctx.project.id), [ctx.project.id]);
  const job = ctx.exportJobs.get(EXPORT_KEY)?.job;
  const badResult = job?.status === 'succeeded' && ctx.lastExport === null;
  return (
    <div className="flex flex-col gap-3">
      {ctx.lastExport ? (
        <ExportSuccess
          record={ctx.lastExport}
          onDismiss={() => {
            ctx.clearLastExport();
            ctx.exportJobs.clear(EXPORT_KEY);
          }}
        />
      ) : (
        <QueryView state={files} resource="files">
          {(list) => <ExportForm files={list} />}
        </QueryView>
      )}
      {badResult && <ErrorState compact title="Unexpected export result" code="unexpected_result" message="The export job succeeded but did not return an export record." />}
      <ExportsHistory />
    </div>
  );
}
