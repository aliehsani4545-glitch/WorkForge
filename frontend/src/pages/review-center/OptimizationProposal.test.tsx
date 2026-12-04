import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Finding } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { isOptimizationProposal, OptimizationProposal } from './OptimizationProposal';

const URL = `/api/v1/projects/${PROJECT.id}/reviews/findings/fnd_1/optimization-scenario`;
const FINDING: Finding = {
  id: 'fnd_1', import_id: 'imp_1', finding_id: 'R003', origin: 'external', reviewer_provider: 'Claude', round: 2,
  category: 'optimization_recommendation', severity: 'medium', finding_type: 'recommendation', confidence: 'medium',
  claim: 'Raise capacity to 6', location: {}, evidence: [], suggested_method: 'optimization_scenario',
  suggested_parameters: { model_id: 'opm_0123456789abcdef', changes: [{ kind: 'set_rhs', constraint: 'cap', value: 6 }] },
  raw: {}, current_status: 'CONFIRMED',
};

function view() {
  return render(<BackendStatusProvider><NavigationProvider><OptimizationProposal projectId={PROJECT.id} finding={FINDING} /></NavigationProvider></BackendStatusProvider>);
}

async function clickSave() {
  const button = screen.getByRole('button', { name: 'Save as new model' }) as HTMLButtonElement;
  await waitFor(() => expect(button.disabled).toBe(false));
  fireEvent.click(button);
}

describe('OptimizationProposal', () => {
  it('saves the proposal as a new model only on request', async () => {
    let posts = 0;
    installMockBridge((method, path) => {
      if (method === 'POST' && path === URL) { posts += 1; return ok({ id: 'opm_ffffffffffffffff', name: 'Mix · review 2 R003', version: 1 }); }
      return fail(404, 'not_found', path);
    });
    view();
    expect(screen.getByTestId('optimization-proposal').textContent).toContain('1 change to model opm_0123456789abcdef');
    expect(posts).toBe(0);
    await clickSave();
    expect((await screen.findByRole('status')).textContent).toContain('Saved as Mix · review 2 R003.');
    expect(posts).toBe(1);
  });

  it('explains a refusal in plain words', async () => {
    installMockBridge((method, path) => (method === 'POST' && path === URL ? fail(409, 'scenario_exists', 'exists') : fail(404, 'not_found', path)));
    view();
    await clickSave();
    await waitFor(() => expect(screen.getByText(/already saved as a model/)).toBeTruthy());
  });

  it('applies only to optimization_scenario proposals', () => {
    expect(isOptimizationProposal(FINDING)).toBe(true);
    expect(isOptimizationProposal({ ...FINDING, suggested_method: 'schedule_scenario' })).toBe(false);
  });
});
