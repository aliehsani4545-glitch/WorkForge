/** A reviewer's schedule_scenario proposal: add it to its scheduling model as a saved scenario (explicit action). */
import { CalendarPlus } from 'lucide-react';
import { useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ScheduleModel } from '@/api/schedulingTypes';
import type { Finding } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { Button, ErrorState } from '@/components/ui';

import { SectionHeading, type ApiError } from './shared';

const REASONS: Record<string, string> = {
  scenario_exists: 'This proposal is already a scenario of the model.',
  schedule_model_changed: 'The model changed after the review package was exported, so the proposal no longer refers to it.',
  invalid_proposal: 'The proposed changes do not fit the model (unknown employee or shift ids, or invalid change kinds).',
  schedule_model_not_found: 'The model named in the proposal does not exist in this project.',
  too_many_scenarios: 'The model already has 20 scenarios. Remove one in the Scheduling Lab first.',
};

export function isScheduleProposal(finding: Finding): boolean {
  return finding.suggested_method === 'schedule_scenario';
}

export function ScheduleProposal({ projectId, finding }: { projectId: string; finding: Finding }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [added, setAdded] = useState<ScheduleModel | null>(null);
  const changes = Array.isArray(finding.suggested_parameters.changes) ? finding.suggested_parameters.changes.length : 0;

  const add = async () => {
    setBusy(true);
    setError(null);
    const r = await endpoints.addScheduleScenarioFromFinding(projectId, finding.id);
    setBusy(false);
    if (r.ok) setAdded(r.data);
    else setError({ ...r.error, status: r.status });
  };

  return (
    <div className="flex flex-col gap-2" data-testid="schedule-proposal">
      <SectionHeading>Scheduling proposal</SectionHeading>
      <p className="text-xs text-fg">
        The reviewer proposes {changes} scenario change{changes === 1 ? '' : 's'} to model{' '}
        <span className="font-mono">{String(finding.suggested_parameters.model_id ?? '—')}</span>. Verification solves it without
        changing the model. Adding it saves the proposal as a scenario of the model (the baseline is unchanged), so you can solve
        and compare it in the Scheduling Lab.
      </p>
      {added ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-success" role="status">
          <span>
            Added as scenario <span className="font-mono">{added.scenarios.at(-1)?.id}</span> to {added.name} (version {added.version}).
          </span>
          <Button size="sm" variant="ghost" onClick={() => navigate('scheduling-lab')}>Open Scheduling Lab</Button>
        </div>
      ) : (
        <div>
          <Button size="sm" icon={<CalendarPlus size={12} aria-hidden="true" />} disabled={!ready || busy} onClick={() => void add()}>
            Add to model as scenario
          </Button>
        </div>
      )}
      {error && (
        <ErrorState compact title="Not added" code={error.code} message={REASONS[error.code] ?? error.message} status={error.status} />
      )}
    </div>
  );
}
