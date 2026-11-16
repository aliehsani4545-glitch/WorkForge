import { CheckCircle2, Send } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ExportFormat, Finding } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Button, Checkbox, EmptyState, ErrorState, KeyValueList, Panel, Select } from '@/components/ui';
import { isKeyedJobActive } from '@/hooks/useKeyedJobs';
import { formatBytes } from '@/lib/format';

import { ExportsHistory } from './ExportTab';
import { useReviewCenter } from './ReviewCenterProjectView';
import { EXPORT_FORMATS } from './reviewModel';
import { JobProgress, SaveExportButton, StatusBadge } from './shared';

function FindingSelection({ importId }: { importId: string }) {
  const ctx = useReviewCenter();
  const ready = useBackendStatus().state === 'ready';
  const findings = useBackendApi(() => endpoints.listFindings(ctx.project.id, { import_id: importId }), [ctx.project.id, importId, ctx.revision]);
  const [picked, setPicked] = useState<ReadonlySet<string> | null>(null);
  const [format, setFormat] = useState<ExportFormat>('zip');
  const state = ctx.responseJobs.get(importId);
  const running = isKeyedJobActive(state);

  return (
    <QueryView state={findings} resource="findings" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="This import has no findings" />} compact>
      {(list: Finding[]) => {
        // Only verified findings can be exported (the backend rejects unverified keys with not_verified).
        const verifiedIds = list.filter((f) => f.current_status !== 'PENDING').map((f) => f.id);
        const selected = picked ?? new Set(verifiedIds);
        const setOne = (id: string, on: boolean) => {
          const n = new Set(selected);
          if (on) n.add(id);
          else n.delete(id);
          setPicked(n);
        };
        const keys = verifiedIds.filter((id) => selected.has(id));
        return (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-2 text-xs">
              <Button size="sm" variant="ghost" onClick={() => setPicked(new Set(verifiedIds))}>
                Select all verified
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setPicked(new Set())}>
                Clear
              </Button>
            </div>
            <ul className="flex max-h-80 flex-col gap-1 overflow-auto" aria-label="Findings to include">
              {list.map((f) => (
                <li key={f.id} className="flex items-center gap-2">
                  <Checkbox label={f.finding_id} checked={selected.has(f.id) && f.current_status !== 'PENDING'} disabled={f.current_status === 'PENDING'} onChange={(on) => setOne(f.id, on)} />
                  <StatusBadge status={f.current_status} />
                  <span className="truncate text-xs text-fg-muted">{f.current_status === 'PENDING' ? 'Not verified yet - verify it first' : f.claim.slice(0, 100)}</span>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-64">
                <Select label="Format" value={format} onChange={setFormat} options={EXPORT_FORMATS} />
              </div>
              <Button
                variant="primary"
                icon={<Send size={14} aria-hidden="true" />}
                disabled={!ready || running || keys.length === 0}
                onClick={() => ctx.startResponse(importId, { format, finding_keys: keys })}
              >
                Export verification response ({keys.length})
              </Button>
            </div>
            <JobProgress label="Verification response export" state={state} onCancel={() => void ctx.responseJobs.cancel(importId)} testId="response-progress" />
          </div>
        );
      }}
    </QueryView>
  );
}

export function VerificationResponseTab() {
  const ctx = useReviewCenter();
  const imports = useBackendApi(() => endpoints.listReviewImports(ctx.project.id), [ctx.project.id, ctx.revision]);
  const importId = ctx.selectedImportId;
  const last = ctx.lastResponse;
  const job = importId ? ctx.responseJobs.get(importId)?.job : undefined;
  return (
    <div className="flex flex-col gap-3">
      <Panel title="Verification response" subtitle="Send WorkForge's verification results back to the reviewer for the next round">
        <QueryView state={imports} resource="imports" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="No reviews imported yet" description="Import a review and verify its findings first." />} compact>
          {(list) => (
            <div className="flex flex-col gap-3">
              <div className="w-96 max-w-full">
                <Select
                  label="Import"
                  value={importId}
                  onChange={ctx.setSelectedImportId}
                  options={[{ value: '', label: 'Choose an import…' }, ...list.map((i) => ({ value: i.import_id, label: `${i.review_id} · ${i.reviewer_provider} · round ${i.round}` }))]}
                />
              </div>
              {importId ? <FindingSelection key={importId} importId={importId} /> : <p className="text-xs text-fg-subtle">Choose the import to respond to.</p>}
            </div>
          )}
        </QueryView>
      </Panel>

      {job?.status === 'succeeded' && !last && <ErrorState compact title="Unexpected export result" code="unexpected_result" message="The job succeeded but did not return an export record." />}
      {last && (
        <Panel title="Verification response ready" data-testid="response-success">
          <div className="flex flex-col gap-3">
            <p className="flex items-center gap-2 text-[13px] text-success">
              <CheckCircle2 size={16} aria-hidden="true" /> The verification response was written to the project&apos;s exports folder.
            </p>
            <KeyValueList
              items={[
                { label: 'Response id', value: last.review_id, mono: true },
                { label: 'Round', value: String(last.round) },
                { label: 'SHA-256', value: last.sha256, mono: true },
                { label: 'Size', value: formatBytes(last.size_bytes) },
              ]}
            />
            <SaveExportButton projectId={ctx.project.id} exportId={last.review_id} size="md" />
            <div className="flex flex-col gap-1">
              <p className="text-xs font-semibold text-fg">How to send it back to Claude (or another reviewer)</p>
              <ol className="list-decimal space-y-0.5 pl-5 text-xs text-fg-muted">
                <li>Save the file to disk.</li>
                <li>Return to the same conversation (or start a new one and attach the original package too).</li>
                <li>Attach the verification response and ask the reviewer to follow its instructions for the next round.</li>
                <li>Ask for the updated review as WRP JSON, then import it on the “Import review” tab.</li>
              </ol>
            </div>
          </div>
        </Panel>
      )}
      <ExportsHistory documentType="verification_response" />
    </div>
  );
}
