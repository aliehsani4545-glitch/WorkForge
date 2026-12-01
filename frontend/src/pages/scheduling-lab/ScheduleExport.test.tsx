import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ScheduleExportRecord, ScheduleExportRequest } from '@/api/scheduleExportTypes';
import type { ImportProvenance } from '@/api/scheduleImportTypes';
import type { ScheduleRun } from '@/api/schedulingTypes';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ExportPanel } from './ExportPanel';
import { blankProblem } from './scheduleModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;

const RUN = {
  id: 'srn_1', project_id: PROJECT.id, created_at: '2026-11-30T10:00:00Z', problem_name: 'Tiny', problem_fingerprint: 'a'.repeat(64),
  request: { problem: blankProblem('2027-01-04'), scenarios: [], solver: { time_limit_seconds: 10, random_seed: 0, workers: 1 }, analyze_resilience: false },
  baseline: { status: 'feasible', assignments: [] }, scenarios: [], resilience: null,
} as unknown as ScheduleRun;

const SOURCE: ImportProvenance = {
  file_id: 'pf_1', file_name: 'Schema.xlsm', sha256: 'b'.repeat(64), sheet: 'Slutschema', range: 'B7:Y257', layout: 'days_rows',
  geometry: { axis_kind: 'dates', axis_index: 2, axis_first: 8, axis_last: 257, label_index: 7, value_column: null, person_indexes: [6], employee_index: { e001: 6 } },
  empty_means: 'off', demand_derived: false, decisions: [],
};

const BLOCKED: ScheduleExportRecord = {
  export_id: 'SCX-20261130-aaaaaaaa', project_id: PROJECT.id, run_id: 'srn_1', result: 'baseline', mode: 'write_back',
  created_at: '2026-11-30T10:00:00Z', status: 'blocked', file_name: null, sha256: null, size_bytes: null, model_id: 'scm_7',
  plan: { sheet: 'Slutschema', sheet_state: 'hidden', range: 'B7:Y257', target_cells: 5000, cells_to_change: 120, cells_unchanged: 4880,
    formula_cells_skipped: 0, absence_cells_kept: 700, ignored_cells_kept: 0, unwritable_cells: 0, unwritable_reasons: [],
    employees_not_in_workbook: [], employees_without_result: [], shift_codes: { early: 'D1' }, off_code: 'L', notes: ['The grid is on a hidden sheet'] },
  preservation: { library: 'openpyxl 3.1', keep_vba: true, checks: [{ feature: 'Shapes, text boxes and buttons', before: '2', after: '0', status: 'lost' }],
    dropped_parts: [], dropped_part_count: 0, formulas_compared: 10, formulas_changed: 0, values_compared: 10, values_changed: 0,
    empty_text_cells_dropped: 8, safe_to_save_with_library: false, summary: 'would NOT preserve', seconds: 1 },
  warnings: [], summary: 'Not written: a save would lose or change features of this workbook (listed below).',
};

describe('ExportPanel', () => {
  it('shows measured losses of a blocked write-back and only writes after explicit acceptance', async () => {
    const posted: ScheduleExportRequest[] = [];
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === `${BASE}/scheduling/exports?run_id=srn_1`) return ok([BLOCKED]);
      if (method === 'POST' && path === `${BASE}/scheduling/exports`) {
        posted.push(body as ScheduleExportRequest);
        return ok({ id: 'job_9', kind: 'scheduling.export', status: 'running', progress: 0.1, message: 'Writing', project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result: null, error: null, cancel_requested: false }, 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_9') return ok({ id: 'job_9', kind: 'scheduling.export', status: 'running', progress: 0.5, message: 'Writing', project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result: null, error: null, cancel_requested: false });
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><ExportPanel projectId={PROJECT.id} run={RUN} model={{ id: 'scm_1', source: SOURCE }} /></BackendStatusProvider>);
    const rec = await screen.findByTestId('export-record');
    expect(rec.textContent).toContain('blocked: not written');
    expect(screen.getByLabelText('Measured losses').textContent).toContain('Shapes, text boxes and buttons: 2 → 0');
    expect(rec.textContent).toContain('8 empty-text cell(s) are dropped');
    expect(screen.queryByRole('button', { name: /Save as/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Copy of Schema.xlsm' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /accept the losses above/ }));
    await waitFor(() => expect(posted).toHaveLength(1));
    // accepted against the blocked record's own model, not whichever model happens to be open
    expect(posted[0]).toEqual({ run_id: 'srn_1', result: 'baseline', mode: 'write_back', model_id: 'scm_7', accept_losses: true, blocked_export_id: 'SCX-20261130-aaaaaaaa' });
  });

  it('saves a written export through the desktop bridge and hides write-back without an import', async () => {
    const written: ScheduleExportRecord = { ...BLOCKED, export_id: 'SCX-20261130-bbbbbbbb', mode: 'new_workbook', status: 'written', file_name: 'SCX-20261130-bbbbbbbb.xlsx', sha256: 'c'.repeat(64), size_bytes: 1000, plan: null, preservation: null,
      validation: { reopened: true, sheets: ['Schedule'], cells_checked: 40, mismatches: 0, mismatch_examples: [], independent_cells_checked: 40, independent_mismatches: 0, independent_examples: [], ok: true }, summary: 'Standalone workbook' };
    const bridge = installMockBridge((method, path) => {
      if (method === 'GET' && path === `${BASE}/scheduling/exports?run_id=srn_1`) return ok([written]);
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><ExportPanel projectId={PROJECT.id} run={RUN} model={null} /></BackendStatusProvider>);
    fireEvent.click(await screen.findByRole('button', { name: /Save as/ }));
    await waitFor(() => expect(bridge.bridge.files.saveScheduleExport).toHaveBeenCalledWith(PROJECT.id, 'SCX-20261130-bbbbbbbb'));
    expect(await screen.findByText('Saved as x.xlsx')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Copy of/ })).toBeNull();
    expect(screen.getByText(/Reopened and checked 40 cell/)).toBeTruthy();
  });
});
