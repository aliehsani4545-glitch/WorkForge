import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { GridCandidate, ScheduleImportRecord, ScheduleImportRequest } from '@/api/scheduleImportTypes';
import type { ProjectFile } from '@/api/types';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ImportPanel } from './ImportPanel';
import { initialDraft, toRequest, unresolved } from './scheduleImportModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;

function candidate(over: Partial<GridCandidate> = {}): GridCandidate {
  return {
    candidate_id: 'c1', sheet: 'Schema', sheet_state: 'visible', layout: 'days_rows',
    axis: { kind: 'dates', index: 2, first: 5, last: 44, start_date: '2026-01-05', end_date: '2026-02-27', source_days: 40, span_days: 54, weekdays_present: [0, 1, 2, 3, 4], gaps: 14, duplicate_days: 0, suggested_start: null },
    label_index: 4, value_column: null, range: 'B4:G44',
    people: [
      { index: 4, label: 'Alva', filled_cells: 40, unknown_cells: 0, empty_cells: 3, suggested_include: true, note: null },
      { index: 5, label: 'Bror', filled_cells: 0, unknown_cells: 0, empty_cells: 40, suggested_include: false, note: 'No values in the schedule' },
    ],
    values: [
      { value: '07-15:30', count: 20, kind: 'shift', confidence: 0.9, needs_confirmation: false, reason: 'Time range 07:00-15:30', shift_name: '07:00-15:30', start: '07:00', end: '15:30' },
      { value: 'Semester', count: 10, kind: 'absence', confidence: 0.85, needs_confirmation: true, reason: 'Recognised absence word', shift_name: null, start: null, end: null },
      { value: 'XQ', count: 10, kind: 'unknown', confidence: 0, needs_confirmation: true, reason: 'Not recognised', shift_name: null, start: null, end: null },
    ],
    values_truncated: false, empty_cells: 3, unknown_cells: 2, formula_cells: 0, confidence: 0.8,
    evidence: ['Column B holds 40 days (rows 5-44)'], uncertainties: ['2 formula cells have no cached value: they stay unknown (never \'off\')'],
    ...over,
  };
}

const RECORD: ScheduleImportRecord = {
  import_id: 'sim_1', project_id: PROJECT.id, file_id: 'pf_1', created_at: '2026-11-30T10:00:00Z',
  proposal: { file_id: 'pf_1', file_name: 'Schema.xlsm', sha256: 'a'.repeat(64), candidates: [candidate()], warnings: [], seconds: 1.2 },
  applied: [],
};

const FILE: ProjectFile = {
  id: 'pf_1', project_id: PROJECT.id, grant_id: 'g1', name: 'Schema.xlsm', extension: '.xlsm', size_bytes: 1000,
  sha256: null, status: 'attached', attached_at: '2026-11-30T09:00:00Z', last_inspected_at: null, latest_inspection_id: null,
};

describe('schedule import model', () => {
  it('never pre-confirms uncertain values and lists every blocker', () => {
    const c = candidate();
    const d = initialDraft(c, 'Schema.xlsm');
    expect(d.values['07-15:30']).toEqual({ kind: 'shift', shiftId: '07_00-15_30', confirmed: true });
    expect(d.values.Semester).toEqual({ kind: 'absence', shiftId: null, confirmed: false });
    expect(d.values.XQ.kind).toBeNull();
    expect(d.include).toEqual({ 4: true, 5: false });
    expect(d.shifts).toHaveLength(1);
    const b = unresolved(c, d);
    expect(b).toContain('1 value(s) have no meaning yet');
    expect(b).toContain('1 uncertain value(s) are not confirmed');
    expect(b).toContain('Confirm the shift times');
    expect(b).toContain('Confirm what an empty cell means');
  });
  it('requires a confirmed start date for a day-number axis', () => {
    const c = candidate({ axis: { ...candidate().axis, kind: 'day_numbers', start_date: null, suggested_start: '2026-01-01' } });
    const d = initialDraft(c, 'x.xlsx');
    expect(d.startDate).toBe('2026-01-01');
    expect(unresolved(c, d)).toContain('Give and confirm the start date');
    expect(unresolved(c, { ...d, startDateConfirmed: true })).not.toContain('Give and confirm the start date');
  });
  it('builds a request with decisions only', () => {
    const c = candidate();
    const d = initialDraft(c, 'Schema.xlsm');
    d.values.XQ = { kind: 'ignore', shiftId: null, confirmed: true };
    d.values.Semester.confirmed = true;
    const r = toRequest(c, 'h', { ...d, shiftTimesConfirmed: true, emptyConfirmed: true });
    expect(r.values.map((v) => [v.value, v.kind, v.shift_id, v.confirmed])).toEqual([
      ['07-15:30', 'shift', '07_00-15_30', true], ['Semester', 'absence', null, true], ['XQ', 'ignore', null, true]]);
    expect(r.people).toEqual([{ index: 4, include: true, fte: 1, qualifications: [] }, { index: 5, include: false, fte: 1, qualifications: [] }]);
    expect(r.start_date).toBeNull();
    expect(unresolved(c, { ...d, shiftTimesConfirmed: true, emptyConfirmed: true })).toEqual([]);
    expect(r.absence_register).toBeNull();
  });
  it('adds an absence register only when it is complete and confirmed', () => {
    const c = candidate();
    const d = initialDraft(c, 'Schema.xlsm');
    d.values.XQ = { kind: 'ignore', shiftId: null, confirmed: true };
    d.values.Semester.confirmed = true;
    const ready = { ...d, shiftTimesConfirmed: true, emptyConfirmed: true };
    const reg = { ...ready.register, enabled: true, sheet: 'Frånvaro', headerRow: '2', person: 'Namn', from: 'Från', to: '', kind: 'Typ', kinds: 'Semester, Sjuk' };
    expect(unresolved(c, { ...ready, register: reg })).toEqual(['Confirm the absence register mapping']);
    expect(unresolved(c, { ...ready, register: { ...reg, person: '', confirmed: true } })).toContain('Give the absence register sheet, person column and from column');
    const r = toRequest(c, 'h', { ...ready, register: { ...reg, confirmed: true } });
    expect(r.absence_register).toEqual({ sheet: 'Frånvaro', header_row: 2, person_column: 'Namn', from_column: 'Från', to_column: null,
      kind_column: 'Typ', kinds: ['Semester', 'Sjuk'], confirmed: true });
  });
});

describe('ImportPanel', () => {
  it('keeps Create disabled until everything is resolved, then posts decisions', async () => {
    let posted: ScheduleImportRequest | null = null;
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === `${BASE}/files/pf_1/schedule-import`) return ok(RECORD);
      if (method === 'POST' && path === `${BASE}/schedule-imports/sim_1/apply`) {
        posted = body as ScheduleImportRequest;
        return ok({ import_id: 'sim_1', model_id: 'scm_9', provenance: {}, report: { employees: 1, days: 54, source_days: 40, days_not_in_source: 14, assignments: 20, absence_days: 10, off_cells: 3, ignored_cells: 10, unknown_cells: 2, demand_rows: 0, warnings: ['Rules and fairness weights are defaults; review them before solving'], original_unchanged: true } }, 201);
      }
      return fail(404, 'not_found', path);
    });
    let opened = '';
    render(<BackendStatusProvider><ImportPanel projectId={PROJECT.id} onClose={() => {}} onImported={(id) => { opened = id; }} /></BackendStatusProvider>);
    fireEvent.change(await screen.findByLabelText('Workbook'), { target: { value: 'pf_1' } });
    expect(await screen.findByText(/Column B holds 40 days/)).toBeTruthy();
    expect(screen.getByText(/stay unknown/)).toBeTruthy();
    const create = screen.getByRole('button', { name: 'Create model' }) as HTMLButtonElement;
    expect(create.disabled).toBe(true);
    expect(screen.getByLabelText('Still to resolve').textContent).toContain('have no meaning yet');

    fireEvent.change(screen.getByLabelText('Meaning of XQ'), { target: { value: 'ignore' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm 1 suggested meaning/ }));
    fireEvent.click(screen.getByLabelText('I have checked the shift start and end times'));
    fireEvent.click(screen.getByLabelText('Confirm'));
    await waitFor(() => expect(create.disabled).toBe(false));
    fireEvent.click(create);
    await waitFor(() => expect(posted).not.toBeNull());
    const req = posted as unknown as ScheduleImportRequest;
    expect(req.sha256).toBe('a'.repeat(64));
    expect(req.values.find((v) => v.value === 'XQ')).toEqual({ value: 'XQ', kind: 'ignore', shift_id: null, confirmed: true });
    expect(req.values.find((v) => v.value === 'Semester')?.confirmed).toBe(true);
    expect(req.empty_confirmed && req.shift_times_confirmed).toBe(true);
    const result = await screen.findByTestId('import-result');
    expect(result.textContent).toContain('unchanged (SHA-256 verified)');
    fireEvent.click(screen.getByRole('button', { name: 'Open the model' }));
    expect(opened).toBe('scm_9');
  });
});
