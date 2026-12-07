import { PlayCircle, RefreshCw } from 'lucide-react';
import { useMemo, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Finding, FindingFilters, ReviewImport, VerificationStatus } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { ExportBar } from '@/components/export/ExportButton';
import { Button, EmptyState, ErrorState, Panel, Select, cn } from '@/components/ui';
import { isKeyedJobActive } from '@/hooks/useKeyedJobs';

import { FindingDetail } from './FindingDetail';
import { findingsView } from './findingsView';
import { ExternalFindingsTable, InternalFindingsTable } from './FindingsTables';
import { useReviewCenter } from './ReviewCenterProjectView';
import { QUEUES, STATUS_LABELS, STATUS_ORDER, isVerificationStatus } from './reviewModel';
import { JobProgress, StatusBadge } from './shared';

interface FilterState {
  status: VerificationStatus | '';
  severity: string;
  category: string;
  provider: string;
  round: string;
}

const NO_FILTERS: FilterState = { status: '', severity: '', category: '', provider: '', round: '' };

function distinct(values: ReadonlyArray<string | null | undefined>): string[] {
  return [...new Set(values.filter((v): v is string => typeof v === 'string' && v !== ''))].sort();
}

function opts(label: string, values: readonly string[]) {
  return [{ value: '', label }, ...values.map((v) => ({ value: v, label: v }))];
}

function VerifyAllBar({ imp }: { imp: ReviewImport }) {
  const ctx = useReviewCenter();
  const ready = useBackendStatus().state === 'ready';
  const state = ctx.verifyAllJobs.get(imp.import_id);
  const running = isKeyedJobActive(state);
  const result = ctx.verifyAllResults[imp.import_id];
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="primary" icon={<PlayCircle size={14} aria-hidden="true" />} disabled={!ready || running} onClick={() => ctx.startVerifyAll(imp.import_id)}>
        Verify all pending
      </Button>
      <JobProgress label="Verify all pending" state={state} onCancel={() => void ctx.verifyAllJobs.cancel(imp.import_id)} testId="verify-all-progress" />
      {!running && state?.job?.status === 'succeeded' && result && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-fg" data-testid="verify-all-result">
          <span>Verified {result.verified} finding(s):</span>
          {STATUS_ORDER.filter((s) => result.by_status[s]).map((s) => (
            <span key={s} className="inline-flex items-center gap-1">
              <StatusBadge status={s} /> {result.by_status[s]}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function FindingsTab() {
  const ctx = useReviewCenter();
  const pid = ctx.project.id;
  const [filters, setFilters] = useState<FilterState>(NO_FILTERS);
  const [selected, setSelected] = useState<string | null>(null);

  const imports = useBackendApi(() => endpoints.listReviewImports(pid), [pid, ctx.revision]);
  const all = useBackendApi(() => endpoints.listFindings(pid, ctx.selectedImportId ? { import_id: ctx.selectedImportId } : {}), [pid, ctx.revision, ctx.selectedImportId]);
  const query: FindingFilters = {
    status: filters.status,
    severity: filters.severity,
    category: filters.category,
    provider: filters.provider,
    round: filters.round === '' ? '' : Number(filters.round),
    import_id: ctx.selectedImportId,
  };
  const queryKey = JSON.stringify(query);
  const findings = useBackendApi(() => endpoints.listFindings(pid, query), [pid, ctx.revision, queryKey]);
  const internal = useBackendApi(() => endpoints.internalFindings(pid), [pid, ctx.revision]);
  const methods = useBackendApi(() => endpoints.listReviewMethods(), []);

  const base: readonly Finding[] = all.data ?? [];
  const counts = useMemo(() => {
    const c: Partial<Record<VerificationStatus, number>> = {};
    for (const f of base) c[f.current_status] = (c[f.current_status] ?? 0) + 1;
    return c;
  }, [base]);
  const importList = imports.data ?? [];
  const selectedImport = importList.find((i) => i.import_id === ctx.selectedImportId);
  const set = (p: Partial<FilterState>) => setFilters((f) => ({ ...f, ...p }));

  return (
    <div className="flex flex-col gap-3">
      <ExportBar projectId={pid} module="review_center" source={{ kind: 'review_findings' }} getView={() => findingsView(filters, ctx.selectedImportId)} />
      <Panel
        title="Findings & verification"
        subtitle="External reviewer claims are untrusted until WorkForge verifies them with its own deterministic methods"
        actions={
          <Button size="icon" variant="ghost" aria-label="Refresh findings" onClick={ctx.bump}>
            <RefreshCw size={14} aria-hidden="true" />
          </Button>
        }
      >
        <div className="flex flex-col gap-3">
          {imports.error && <ErrorState compact title="Could not load imports" code={imports.error.code} message={imports.error.message} status={imports.errorStatus} onRetry={imports.refetch} />}
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-80">
              <Select
                label="Import"
                value={ctx.selectedImportId}
                onChange={ctx.setSelectedImportId}
                options={[{ value: '', label: 'All imports' }, ...importList.map((i) => ({ value: i.import_id, label: `${i.review_id} · ${i.reviewer_provider} · round ${i.round}` }))]}
              />
            </div>
            {selectedImport ? <VerifyAllBar imp={selectedImport} /> : <span className="pb-1.5 text-xs text-fg-subtle">Choose an import to verify all of its pending findings.</span>}
          </div>

          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Queues">
            {QUEUES.map((q) => (
              <button
                key={q.status}
                type="button"
                aria-pressed={filters.status === q.status}
                onClick={() => set({ status: filters.status === q.status ? '' : q.status })}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs',
                  filters.status === q.status ? 'border-accent bg-accent-soft text-fg' : 'border-line text-fg-muted hover:bg-surface-2',
                )}
              >
                {q.label}
                <span className="tabular text-fg-subtle">{counts[q.status] ?? 0}</span>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            <Select
              label="Status"
              value={filters.status}
              onChange={(v) => set({ status: isVerificationStatus(v) ? v : '' })}
              options={[{ value: '', label: 'Any status' }, ...STATUS_ORDER.map((s) => ({ value: s, label: STATUS_LABELS[s] }))]}
            />
            <Select label="Severity" value={filters.severity} onChange={(v) => set({ severity: v })} options={opts('Any severity', distinct([...base.map((f) => f.severity), filters.severity]))} />
            <Select label="Category" value={filters.category} onChange={(v) => set({ category: v })} options={opts('Any category', distinct([...base.map((f) => f.category), filters.category]))} />
            <Select
              label="Reviewer / provider"
              value={filters.provider}
              onChange={(v) => set({ provider: v })}
              options={opts('Any reviewer', distinct([...importList.map((i) => i.reviewer_provider), ...base.map((f) => f.reviewer_provider), filters.provider]))}
            />
            <Select
              label="Round"
              value={filters.round}
              onChange={(v) => set({ round: v })}
              options={opts('Any round', distinct([...importList.map((i) => String(i.round)), ...base.map((f) => String(f.round)), filters.round]).sort((a, b) => Number(a) - Number(b)))}
            />
          </div>
        </div>
      </Panel>

      <div className="grid gap-3 2xl:grid-cols-2">
        <Panel title="External findings" subtitle="From imported reviews" flush>
          <div className="max-h-[520px] overflow-auto p-2">
            <QueryView
              state={findings}
              resource="findings"
              isEmpty={(d) => d.length === 0}
              empty={<EmptyState compact title="No findings match" description={importList.length === 0 ? 'Import a review first.' : 'Change the filters or the queue.'} />}
              compact
            >
              {(list) => <ExternalFindingsTable findings={list} selectedKey={selected} onSelect={(f) => setSelected(f.id)} />}
            </QueryView>
          </div>
        </Panel>
        <Panel title="WorkForge internal findings" subtitle="Produced by WorkForge's own engines" flush>
          <div className="max-h-[520px] overflow-auto p-2">
            <QueryView state={internal} resource="internal findings" isEmpty={(d) => d.length === 0} empty={<EmptyState compact title="No internal findings" description="Inspect files and run analyses to produce findings." />} compact>
              {(list) => <InternalFindingsTable findings={list} />}
            </QueryView>
          </div>
        </Panel>
      </div>

      {methods.error && <ErrorState compact title="Could not load verification methods" code={methods.error.code} message={methods.error.message} status={methods.errorStatus} onRetry={methods.refetch} />}
      {selected && <FindingDetail key={selected} findingKey={selected} methods={methods.data} onClose={() => setSelected(null)} />}
    </div>
  );
}
