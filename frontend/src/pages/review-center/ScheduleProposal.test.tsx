import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Finding } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { blankProblem } from '../scheduling-lab/scheduleModel';
import { isScheduleProposal, ScheduleProposal } from './ScheduleProposal';

const URL = `/api/v1/projects/${PROJECT.id}/reviews/findings/fnd_1/schedule-scenario`;
const FINDING: Finding = {
  id: 'fnd_1', import_id: 'imp_1', finding_id: 'C002', origin: 'external', reviewer_provider: 'Claude', round: 2,
  category: 'scheduling_recommendation', severity: 'medium', finding_type: 'recommendation', confidence: 'medium',
  claim: 'Reduce e001 to 80 %', location: {}, evidence: [], suggested_method: 'schedule_scenario',
  suggested_parameters: { model_id: 'scm_1', changes: [{ kind: 'set_fte', employee_id: 'e001', fte: 0.8 }] },
  raw: {}, current_status: 'CONFIRMED',
};

function view(finding: Finding = FINDING) {
  return render(<BackendStatusProvider><NavigationProvider><ScheduleProposal projectId={PROJECT.id} finding={finding} /></NavigationProvider></BackendStatusProvider>);
}

async function clickAdd() {
  const button = screen.getByRole('button', { name: 'Add to model as scenario' }) as HTMLButtonElement;
  await waitFor(() => expect(button.disabled).toBe(false));
  fireEvent.click(button);
}

describe('ScheduleProposal', () => {
  it('adds the proposal to its model as a scenario on request', async () => {
    const posted: unknown[] = [];
    const model = { id: 'scm_1', project_id: PROJECT.id, name: 'Avdelning 7', version: 4, created_at: 'x', updated_at: 'x',
      problem: blankProblem('2027-01-04'), scenarios: [{ id: 'rev_C002', name: 'Review 2 Claude: C002', changes: [] }] };
    installMockBridge((method, path, body) => {
      if (method === 'POST' && path === URL) { posted.push(body); return ok(model); }
      return fail(404, 'not_found', path);
    });
    view();
    expect(screen.getByTestId('schedule-proposal').textContent).toContain('1 scenario change to model scm_1');
    expect(posted).toHaveLength(0);
    await clickAdd();
    expect((await screen.findByRole('status')).textContent).toContain('Added as scenario rev_C002 to Avdelning 7 (version 4).');
    expect(posted).toEqual([{}]);
  });

  it('explains a refusal in plain words', async () => {
    installMockBridge((method, path) => (method === 'POST' && path === URL ? fail(409, 'schedule_model_changed', 'changed') : fail(404, 'not_found', path)));
    view();
    await clickAdd();
    await waitFor(() => expect(screen.getByText(/model changed after the review package was exported/)).toBeTruthy());
  });

  it('applies only to schedule_scenario proposals', () => {
    expect(isScheduleProposal(FINDING)).toBe(true);
    expect(isScheduleProposal({ ...FINDING, suggested_method: 'rule_check' })).toBe(false);
  });
});
