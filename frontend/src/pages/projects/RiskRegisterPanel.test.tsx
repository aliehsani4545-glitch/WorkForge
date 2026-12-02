import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { RiskRegister } from '@/api/riskRegisterTypes';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { RiskRegisterPanel } from './RiskRegisterPanel';

const PID = 'prj_0123456789abcdef';
const REG: RiskRegister = {
  project_id: PID,
  generated_at: '2026-12-02T10:00:00Z',
  entries: [{
    key: 'RSK-0000000000000001', source: 'scheduling', source_ref: 'srn_1', item_ref: 'RK-1', file_id: null,
    title: 'Spring · Baseline: Monday uncovered', severity: 'critical', basis: 'confirmed',
    evidence: ['demand 2, eligible 0'], affected: ['Mon'], consequence: 'No one can work Monday night',
    next_step: 'Add an eligible employee', recorded_at: '2026-12-01T00:00:00Z',
  }],
  counts_by_severity: { critical: 1 }, counts_by_basis: { confirmed: 1 }, counts_by_source: { scheduling: 1 },
  coverage: [
    { source: 'workbook_structure', analysed: 0, not_analysed: ['Plan.xlsx'], note: null },
    { source: 'review', analysed: 0, not_analysed: [], note: 'No review has been imported.' },
  ],
  method: 'Aggregated',
};

describe('RiskRegisterPanel', () => {
  it('shows entries with evidence, coverage gaps, and passes filters to the API', async () => {
    const mock = installMockBridge((method, path) => {
      if (method === 'GET' && String(path).startsWith(`/api/v1/projects/${PID}/risk-register`)) return ok(REG);
      return fail(404, 'not_found', String(path));
    });
    render(<BackendStatusProvider><RiskRegisterPanel projectId={PID} /></BackendStatusProvider>);
    expect(await screen.findByText('Spring · Baseline: Monday uncovered')).toBeTruthy();
    expect(screen.getByText(/Suggested check: Add an eligible employee/)).toBeTruthy();
    expect(screen.getByText(/not analysed: Plan\.xlsx/)).toBeTruthy();
    expect(screen.getByText(/No review has been imported/)).toBeTruthy();
    expect(document.body.textContent?.toLowerCase()).not.toContain('probability');
    fireEvent.change(screen.getByLabelText('Minimum severity'), { target: { value: 'high' } });
    await waitFor(() => expect(mock.request.mock.calls.some(([, p]) => String(p).includes('min_severity=high'))).toBe(true));
  });

  it('says an empty register is not proof of no risk', async () => {
    installMockBridge(() => ok({ ...REG, entries: [], counts_by_severity: {}, counts_by_basis: {}, counts_by_source: {} }));
    render(<BackendStatusProvider><RiskRegisterPanel projectId={PID} /></BackendStatusProvider>);
    expect(await screen.findByText('No risks recorded')).toBeTruthy();
    expect(screen.getByText(/never analysed are not covered/)).toBeTruthy();
  });
});
