import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Case, CaseDetail } from '@/api/caseTypes';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { CasesPanel } from './CasesPanel';

const PID = 'prj_0123456789abcdef';
const CASE: Case = {
  id: 'cas_0000000000000001', name: 'Spring review', description: '', created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z', latest_version: 1, archived: false,
};
const DETAIL: CaseDetail = {
  case: CASE,
  version: {
    id: 'csv_1', case_id: CASE.id, version: 1, parent_id: null, created_at: '2026-12-01T10:00:00Z', note: 'Created',
    content_hash: 'h', refs: [{ kind: 'file', ref: 'pf_1', label: 'Plan.xlsx', fingerprint: 'a'.repeat(64) }],
  },
  resolved: [{
    ref: { kind: 'file', ref: 'pf_1', label: 'Plan.xlsx', fingerprint: 'a'.repeat(64) }, status: 'changed',
    current_label: 'Plan.xlsx', current_fingerprint: 'b'.repeat(64), explanation: 'The fingerprint differs.',
  }],
  counts: { present: 0, changed: 1, missing: 0 },
  versions: [{ id: 'csv_1', version: 1, parent_id: null, created_at: '2026-12-01T10:00:00Z', note: 'Created', content_hash: 'h', ref_count: 1 }],
};

describe('CasesPanel', () => {
  it('shows changed references and pins the current state as a new version', async () => {
    const mock = installMockBridge((method, path) => {
      const p = String(path);
      if (method === 'GET' && p.startsWith(`/api/v1/projects/${PID}/cases?`)) return ok([CASE]);
      if (method === 'GET' && p.startsWith(`/api/v1/projects/${PID}/cases/${CASE.id}`)) return ok(DETAIL);
      if (method === 'POST' && p.endsWith('/versions')) return ok({ ...DETAIL, case: { ...CASE, latest_version: 2 } }, 201);
      return fail(404, 'not_found', p);
    });
    render(<BackendStatusProvider><CasesPanel projectId={PID} /></BackendStatusProvider>);
    fireEvent.click(await screen.findByRole('button', { name: /Spring review/ }));
    expect(await screen.findByText('The fingerprint differs.')).toBeTruthy();
    expect(screen.getByText(/1 changed/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Note for the new version'), { target: { value: 'Accept new plan' } });
    const pin = screen.getByRole('button', { name: /Pin current state as v2/ }) as HTMLButtonElement;
    await waitFor(() => expect(pin.disabled).toBe(false));
    fireEvent.click(pin);
    await waitFor(() => expect(mock.request.mock.calls.some(([m, p]) => m === 'POST' && String(p).endsWith('/versions'))).toBe(true));
    const call = mock.request.mock.calls.find(([m, p]) => m === 'POST' && String(p).endsWith('/versions'));
    expect(call?.[2]).toMatchObject({ note: 'Accept new plan', expected_version: 1, refs: [{ kind: 'file', ref: 'pf_1' }] });
  });
});
