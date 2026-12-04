import { Play, RotateCw, X } from 'lucide-react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { EvidenceItem, Finding, MethodDescriptor, VerificationRecord } from '@/api/types';
import { Badge, Button, EmptyState, ErrorState, KeyValueList, LoadingState, Panel } from '@/components/ui';
import { isKeyedJobActive } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';

import { AssignMethodForm } from './AssignMethodForm';
import { DecisionsPanel } from './DecisionsPanel';
import { useReviewCenter } from './ReviewCenterProjectView';
import { locationText, prettyJson } from './reviewModel';
import { isOptimizationProposal, OptimizationProposal } from './OptimizationProposal';
import { isScheduleProposal, ScheduleProposal } from './ScheduleProposal';
import { JobProgress, JsonBlock, SectionHeading, StatusBadge, StringList, TextBlock } from './shared';

function evidenceText(e: unknown): string {
  return typeof e === 'string' ? e : prettyJson(e);
}

function ReviewerSide({ finding }: { finding: Finding }) {
  const hasSuggestion = finding.suggested_method || Object.keys(finding.suggested_parameters).length > 0;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <TextBlock label="Reviewer's original wording (untrusted)" text={finding.claim} testId="original-claim" className="border-l-4 border-l-warning" />
      <KeyValueList
        items={[
          { label: 'Reviewer finding id', value: finding.finding_id, mono: true },
          { label: 'Reviewer / provider', value: finding.reviewer_provider ?? '—' },
          { label: 'Round', value: String(finding.round) },
          { label: 'Category', value: finding.category ?? '—' },
          { label: 'Severity', value: finding.severity ?? '—' },
          { label: 'Type', value: finding.finding_type ?? '—' },
          { label: 'Reviewer confidence', value: finding.confidence ?? '—' },
          { label: 'Independently verifiable (reviewer)', value: finding.independently_verifiable == null ? '—' : finding.independently_verifiable ? 'Yes' : 'No' },
          { label: 'Requires human review (reviewer)', value: finding.requires_human_review == null ? '—' : finding.requires_human_review ? 'Yes' : 'No' },
          { label: 'Location', value: locationText(finding.location) },
        ]}
      />
      <div className="flex flex-col gap-1">
        <SectionHeading>Reviewer evidence</SectionHeading>
        {finding.evidence.length === 0 ? <p className="text-xs text-fg-subtle">None given</p> : finding.evidence.map((e, i) => <TextBlock key={i} text={evidenceText(e)} />)}
      </div>
      {finding.reasoning && <TextBlock label="Reviewer reasoning (untrusted)" text={finding.reasoning} />}
      {hasSuggestion && (
        <div className="flex flex-col gap-1">
          <SectionHeading>Suggested verification</SectionHeading>
          <p className="text-xs text-fg">Method: <span className="font-mono">{finding.suggested_method ?? '—'}</span></p>
          <JsonBlock label="Suggested parameters" value={finding.suggested_parameters} />
        </div>
      )}
      <details>
        <summary className="cursor-pointer text-xs text-fg-muted">Raw finding JSON (as imported)</summary>
        <JsonBlock value={finding.raw} testId="raw-json" />
      </details>
    </div>
  );
}

function EvidenceItems({ items }: { items: readonly EvidenceItem[] }) {
  if (items.length === 0) return <p className="text-xs text-fg-subtle">None</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {items.map((e, i) => (
        <li key={i} className="rounded border border-line p-2 text-xs">
          <p className="whitespace-pre-wrap text-fg">{e.description}</p>
          {e.location && <p className="mt-0.5 text-fg-subtle">Location: {locationText(e.location)}</p>}
          {e.values !== undefined && e.values !== null && <pre className="mt-1 overflow-auto font-mono text-[11px] whitespace-pre-wrap text-fg-muted">{prettyJson(e.values)}</pre>}
        </li>
      ))}
    </ul>
  );
}

function CurrentVerification({ record }: { record: VerificationRecord }) {
  const notVerifiable = record.status === 'NOT_VERIFIABLE';
  return (
    <div className="flex flex-col gap-3" data-testid="current-verification">
      <div className="flex flex-col gap-1">
        <SectionHeading>Why this status</SectionHeading>
        <p className="text-[13px] whitespace-pre-wrap text-fg">{record.status_reason}</p>
      </div>
      <KeyValueList
        items={[
          { label: 'Tested proposition', value: record.tested_proposition ?? '—' },
          { label: 'Method', value: record.method_id ? `${record.method_id}${record.method_version ? ` v${record.method_version}` : ''}` : 'None', mono: true },
          { label: 'Decided by', value: record.decided_by === 'system' ? 'WorkForge (system)' : 'User' },
          { label: 'Verified', value: formatDateTime(record.created_at) },
        ]}
      />
      <JsonBlock label="Parameters" value={record.parameters} />
      <JsonBlock label="Criteria" value={record.criteria ?? null} />
      <div className="flex flex-col gap-1">
        <SectionHeading>Evidence</SectionHeading>
        <EvidenceItems items={record.evidence} />
      </div>
      <JsonBlock label="Calculation details" value={record.calculation_details} />
      <JsonBlock label="Data references" value={record.data_references} />
      <div className="flex flex-col gap-1">
        <SectionHeading>Limitations</SectionHeading>
        <StringList items={record.limitations} />
      </div>
      <div className="flex flex-col gap-1">
        <SectionHeading>{notVerifiable ? 'What is needed to verify it' : 'Additional requirements'}</SectionHeading>
        <StringList items={record.additional_requirements} />
      </div>
    </div>
  );
}

function VerificationTimeline({ records }: { records: readonly VerificationRecord[] }) {
  const sorted = [...records].sort((a, b) => a.created_at.localeCompare(b.created_at));
  if (sorted.length === 0) return <p className="text-xs text-fg-subtle">Not verified yet.</p>;
  return (
    <ol className="flex flex-col gap-1.5 border-l-2 border-line pl-3" aria-label="Verification history">
      {sorted.map((r) => (
        <li key={r.verification_id} className="text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={r.status} />
            <Badge tone={r.decided_by === 'system' ? 'neutral' : 'accent'}>{r.decided_by}</Badge>
            <span className="font-mono text-fg-muted">{r.method_id ?? 'no method'}</span>
            <span className="text-fg-subtle">{formatDateTime(r.created_at)}</span>
          </div>
          <p className="mt-0.5 whitespace-pre-wrap text-fg-muted">{r.status_reason}</p>
        </li>
      ))}
    </ol>
  );
}

export function FindingDetail({ findingKey, methods, onClose }: { findingKey: string; methods: readonly MethodDescriptor[] | undefined; onClose: () => void }) {
  const ctx = useReviewCenter();
  const ready = useBackendStatus().state === 'ready';
  const detail = useBackendApi(() => endpoints.getFinding(ctx.project.id, findingKey), [ctx.project.id, findingKey, ctx.revision]);
  const jobState = ctx.verifyJobs.get(findingKey);
  const verifying = isKeyedJobActive(jobState);
  const data = detail.data && detail.data.finding.id === findingKey ? detail.data : undefined;

  const body = () => {
    if (detail.error) return <ErrorState compact title="Could not load the finding" code={detail.error.code} message={detail.error.message} status={detail.errorStatus} onRetry={detail.refetch} />;
    if (!data) return <LoadingState label="Loading finding…" />;
    const { finding, verifications, decisions } = data;
    const latest = verifications.find((v) => v.verification_id === finding.latest_verification_id) ?? [...verifications].sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1);
    return (
      <div className="grid gap-4 xl:grid-cols-2">
        <ReviewerSide finding={finding} />
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SectionHeading>WorkForge verification</SectionHeading>
            <StatusBadge status={finding.current_status} />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              icon={latest ? <RotateCw size={12} aria-hidden="true" /> : <Play size={12} aria-hidden="true" />}
              disabled={!ready || verifying}
              onClick={() => ctx.startVerify(findingKey, {})}
            >
              {latest ? 'Re-verify' : 'Verify'}
            </Button>
            <JobProgress label="Verification" state={jobState} onCancel={() => void ctx.verifyJobs.cancel(findingKey)} testId="verify-progress" />
          </div>
          {latest ? <CurrentVerification record={latest} /> : <EmptyState compact title="Pending" description="Not verified yet. Run Verify, or assign a method below." />}
          <div className="flex flex-col gap-1">
            <SectionHeading>Verification history</SectionHeading>
            <VerificationTimeline records={verifications} />
          </div>
          <div className="flex flex-col gap-1 border-t border-line pt-3">
            <SectionHeading>Assign method</SectionHeading>
            {methods ? (
              <AssignMethodForm
                methods={methods}
                finding={finding}
                disabled={!ready || verifying}
                onSubmit={(method_id, parameters) => ctx.startVerify(findingKey, { method_id, parameters })}
              />
            ) : (
              <p className="text-xs text-fg-subtle">Method catalogue unavailable.</p>
            )}
          </div>
          {isOptimizationProposal(finding) && (
            <div className="border-t border-line pt-3">
              <OptimizationProposal projectId={ctx.project.id} finding={finding} />
            </div>
          )}
          {isScheduleProposal(finding) && (
            <div className="border-t border-line pt-3">
              <ScheduleProposal projectId={ctx.project.id} finding={finding} />
            </div>
          )}
          <div className="border-t border-line pt-3">
            <DecisionsPanel projectId={ctx.project.id} findingKey={findingKey} decisions={decisions} onDecided={ctx.bump} />
          </div>
        </div>
      </div>
    );
  };

  return (
    <Panel
      title="Finding detail"
      data-testid="finding-detail"
      actions={
        <Button size="icon" variant="ghost" aria-label="Close finding detail" onClick={onClose}>
          <X size={14} aria-hidden="true" />
        </Button>
      }
    >
      {body()}
    </Panel>
  );
}
