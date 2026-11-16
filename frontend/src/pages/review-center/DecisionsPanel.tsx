import { useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { DECISION_NOTE_MAX, type DecisionKind, type UserDecision, type UserDecisionCreate, type VerificationStatus } from '@/api/types';
import { Badge, Button, ErrorState, Select, Textarea } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { STATUS_LABELS, STATUS_ORDER, isVerificationStatus, prettyJson } from './reviewModel';
import { SectionHeading, type ApiError } from './shared';

const DECISION_LABELS: Record<DecisionKind, string> = {
  accept: 'Accepted',
  reject: 'Rejected',
  defer: 'Deferred',
  assign_method: 'Method assigned',
  override_status: 'Status overridden',
  note: 'Note',
};

export function DecisionsPanel({ projectId, findingKey, decisions, onDecided }: { projectId: string; findingKey: string; decisions: readonly UserDecision[]; onDecided: () => void }) {
  const ready = useBackendStatus().state === 'ready';
  const [note, setNote] = useState('');
  const [override, setOverride] = useState<VerificationStatus | ''>('');
  const [busy, setBusy] = useState<DecisionKind | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const trimmed = note.trim();
  const send = async (body: UserDecisionCreate) => {
    setBusy(body.decision);
    setError(null);
    const r = await endpoints.createDecision(projectId, findingKey, body);
    setBusy(null);
    if (!r.ok) {
      setError({ ...r.error, status: r.status });
      return;
    }
    setNote('');
    setOverride('');
    onDecided();
  };
  const simple = (decision: DecisionKind) => void send({ decision, payload: {}, note: trimmed || null });
  const disabled = !ready || busy !== null;

  return (
    <div className="flex flex-col gap-2" data-testid="decisions">
      <SectionHeading>Your decision</SectionHeading>
      <p className="rounded-md border border-line bg-surface-2 px-2 py-1.5 text-xs text-fg">
        Decisions never modify your files, rules or models. They are recorded (append-only) next to the finding.
      </p>
      <Textarea label="Note" rows={2} maxLength={DECISION_NOTE_MAX} value={note} onChange={(e) => setNote(e.target.value)} hint="Optional for Accept / Reject / Defer; required for Note and Override status." />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={() => simple('accept')} loading={busy === 'accept'} disabled={disabled}>
          Accept
        </Button>
        <Button size="sm" variant="secondary" onClick={() => simple('reject')} loading={busy === 'reject'} disabled={disabled}>
          Reject
        </Button>
        <Button size="sm" variant="secondary" onClick={() => simple('defer')} loading={busy === 'defer'} disabled={disabled}>
          Defer
        </Button>
        <Button size="sm" variant="secondary" onClick={() => simple('note')} loading={busy === 'note'} disabled={disabled || !trimmed}>
          Add note
        </Button>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-60">
          <Select
            label="Override status to"
            value={override}
            onChange={(v) => setOverride(isVerificationStatus(v) ? v : '')}
            options={[{ value: '', label: 'Choose a status…' }, ...STATUS_ORDER.filter((s) => s !== 'PENDING').map((s) => ({ value: s, label: STATUS_LABELS[s] }))]}
          />
        </div>
        <Button
          size="sm"
          variant="secondary"
          disabled={disabled || !override || !trimmed}
          loading={busy === 'override_status'}
          onClick={() => {
            if (!override || !trimmed) return;
            void send({ decision: 'override_status', payload: { status: override }, note: trimmed });
          }}
        >
          Override status
        </Button>
        {(!override || !trimmed) && <span className="pb-1 text-[11px] text-fg-subtle">An override needs a status and a note.</span>}
      </div>
      {error && <ErrorState compact title="Could not record the decision" code={error.code} message={error.message} status={error.status} />}
      {decisions.length > 0 && (
        <ol className="flex flex-col gap-1 text-xs" aria-label="Decision history">
          {[...decisions]
            .sort((a, b) => a.created_at.localeCompare(b.created_at))
            .map((d) => (
              <li key={d.decision_id} className="rounded border border-line px-2 py-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge>{DECISION_LABELS[d.decision] ?? d.decision}</Badge>
                  <span className="text-fg-subtle">{formatDateTime(d.created_at)}</span>
                  {Object.keys(d.payload).length > 0 && <span className="font-mono text-[11px] text-fg-muted">{prettyJson(d.payload).replace(/\s+/g, ' ')}</span>}
                </div>
                {d.note && <p className="mt-0.5 whitespace-pre-wrap text-fg">{d.note}</p>}
              </li>
            ))}
        </ol>
      )}
    </div>
  );
}
