/** A reviewer's optimization_scenario proposal: save it as a NEW optimization model (explicit action). */
import { FilePlus2 } from 'lucide-react';
import { useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { SavedOptimizationModel } from '@/api/optimizationTypes';
import type { Finding } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { Button, ErrorState } from '@/components/ui';

import { SectionHeading, type ApiError } from './shared';

const REASONS: Record<string, string> = {
  scenario_exists: 'This proposal was already saved as a model.',
  optimization_model_changed: 'The model changed after the review package was exported, so the proposal no longer refers to it.',
  invalid_proposal: 'The proposed changes do not fit the model (unknown constraint, variable or objective names, or invalid values).',
  not_found: 'The model named in the proposal does not exist in this project.',
};

export function isOptimizationProposal(finding: Finding): boolean {
  return finding.suggested_method === 'optimization_scenario';
}

export function OptimizationProposal({ projectId, finding }: { projectId: string; finding: Finding }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState<SavedOptimizationModel | null>(null);
  const changes = Array.isArray(finding.suggested_parameters.changes) ? finding.suggested_parameters.changes.length : 0;

  const save = async () => {
    setBusy(true);
    setError(null);
    const r = await endpoints.addOptimizationScenarioFromFinding(projectId, finding.id);
    setBusy(false);
    if (r.ok) setSaved(r.data);
    else setError({ ...r.error, status: r.status });
  };

  return (
    <div className="flex flex-col gap-2" data-testid="optimization-proposal">
      <SectionHeading>Optimization proposal</SectionHeading>
      <p className="text-xs text-fg">
        The reviewer proposes {changes} change{changes === 1 ? '' : 's'} to model{' '}
        <span className="font-mono">{String(finding.suggested_parameters.model_id ?? '—')}</span>. Verification solves it without
        changing the model. Saving it creates a new model with the changes applied; the original stays as it is, and Comparison
        Studio can show the difference.
      </p>
      {saved ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-success" role="status">
          <span>Saved as {saved.name}.</span>
          <Button size="sm" variant="ghost" onClick={() => navigate('optimization-lab')}>Open Optimization Lab</Button>
        </div>
      ) : (
        <div>
          <Button size="sm" icon={<FilePlus2 size={12} aria-hidden="true" />} disabled={!ready || busy} onClick={() => void save()}>
            Save as new model
          </Button>
        </div>
      )}
      {error && (
        <ErrorState compact title="Not saved" code={error.code} message={REASONS[error.code] ?? error.message} status={error.status} />
      )}
    </div>
  );
}
