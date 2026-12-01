import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ScheduleFileLink, ScheduleImpactRecord, ScheduleImpactRequest } from '@/api/scheduleImpactTypes';
import type { SchedScenario } from '@/api/schedulingTypes';
import { NavigationProvider } from '@/app/navigation';
import { SchedulingLinks } from '@/pages/file-explorer/SchedulingLinks';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ImpactPanel } from './ImpactPanel';
import { blankProblem } from './scheduleModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const PROBLEM = { ...blankProblem('2027-01-04'), employees: [{ id: 'e001', name: 'Alva', team: 'A', fte: 1, qualifications: [], absences: [], avoid_shift_ids: [], historical_load: 0 }] };
const ADD = { kind: 'add_employee' as const, employee: { id: 'new1', name: 'Nyanställd', team: 'A', fte: 1, qualifications: [], absences: [], avoid_shift_ids: [], historical_load: 0 } };
const SCENARIOS: SchedScenario[] = [{ id: 'SC1', name: 'One more', changes: [ADD] }];

const RECORD: ScheduleImpactRecord = {
  impact_id: 'SCI-20261130-aaaaaaaa', project_id: PROJECT.id, model_id: 'scm_1', created_at: '2026-11-30T10:00:00Z', problem_fingerprint: 'f'.repeat(64),
  request: { changes: [ADD] },
  report: {
    model_name: 'Ward', changes: [ADD], applied_warnings: [],
    composition: { employees_before: 20, employees_after: 21, teams: [{ team: 'A', before: 20, after: 21 }], qualifications: [], changed_qualifications: [] },
    capacity: { basis: 'model', required_shifts_before: 1200, required_shifts_after: 1200, capacity_before: 4268, capacity_after: 4518, available_person_days_before: 6000,
      available_person_days_after: 6350, utilisation_before: 0.28, utilisation_after: 0.27, tight_cells_before: 0, tight_cells_after: 0, impossible_cells_before: 0,
      impossible_cells_after: 0, daily_capacity_conflicts_before: 0, daily_capacity_conflicts_after: 0, shifts: [] },
    rotation: { basis: 'derived_from_demand', explanation: 'Derived from minimum demand.', items: [{ key: 'weekend', label: 'Weekend shifts', slots_before: 300, slots_after: 300,
      eligible_people_before: 20, eligible_people_after: 21, eligible_fte_before: 20, eligible_fte_after: 21, per_fte_per_4_weeks_before: 2.82, per_fte_per_4_weeks_after: 2.68,
      interval_weeks_before: 1.42, interval_weeks_after: 1.49 }] },
    fairness: { basis: ['model', 'derived_from_demand'], demand_workload_before: 10000, demand_workload_after: 10000, target_per_fte_before: 569.94, target_per_fte_after: 539.78,
      run_id: null, run_note: null, largest_shift_in_target: 27.2, persons: [] },
    workbook: { basis: 'workbook', status: 'analysed', file_name: 'Schema.xlsm', sheet: 'Slutschema', person_block: 'G7:Z257', person_lines: 20, last_person_line: 26,
      formulas_scanned: 136957, seconds: 22, removed_lines: {}, reads_of_removed_lines: 0, notes: ['The workbook contains a macro project.'],
      dependents: [
        { kind: 'per_person_family', sheet: 'Dagschema', formula_cells: 5000, families: 1, person_lines_read: 20, example_cell: 'Dagschema!G7', example_formula: '=Slutschema!G7', counts_people: false, level: 1, affects: ['add_employee', 'remove_employee'], explanation: 'One formula form repeated' },
        { kind: 'indirect', sheet: 'Motor', formula_cells: 27250, families: 173, person_lines_read: 0, example_cell: 'Motor!B2', example_formula: '=Dagschema!G7', counts_people: false, level: 2, affects: ['add_employee', 'remove_employee'], explanation: 'Indirect' },
      ] },
    risks: [{ id: 'RSK-IMP-WB-FAMILY', category: 'dependency', severity: 'high', kind: 'potential_risk', title: 'Per-person formulas must be extended for a new person',
      description: '1 sheet(s) hold one formula line per person.', evidence: ['Dagschema: 5000 cell(s)'], mitigation: 'Copy the per-person formula lines.', affected: [] }],
    summary: ['Employees 20 -> 21.'],
  },
};

function job(id: string) {
  return { id, kind: 'scheduling.impact', status: 'running', progress: 0.2, message: 'Reading', project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result: null, error: null, cancel_requested: false };
}

describe('ImpactPanel', () => {
  it('analyses a saved scenario and shows composition, rotation, fairness and workbook dependents', async () => {
    const posted: ScheduleImpactRequest[] = [];
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === `${BASE}/scheduling/impacts?model_id=scm_1`) return ok([RECORD]);
      if (method === 'POST' && path === `${BASE}/scheduling/models/scm_1/impact`) { posted.push(body as ScheduleImpactRequest); return ok(job('job_i'), 202); }
      if (method === 'GET' && path === '/api/v1/jobs/job_i') return ok(job('job_i'));
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><NavigationProvider><ImpactPanel projectId={PROJECT.id} modelId="scm_1" problem={PROBLEM} scenarios={SCENARIOS} runId="srn_1" dirty={false} /></NavigationProvider></BackendStatusProvider>);
    const rec = await screen.findByTestId('impact-record');
    expect(rec.textContent).toContain('Add Nyanställd');
    expect(screen.getByLabelText('Rotation frequency').textContent).toContain('2.82 → 2.68');
    expect(screen.getByLabelText('Fairness impact').textContent).toContain('569.9 → 539.8');
    const wb = screen.getByLabelText('Workbook formulas').textContent!;
    expect(wb).toContain('Per-person formulas');
    expect(wb).toContain('Indirect (level 2)');
    expect(wb).toContain('27250');
    expect(screen.getByLabelText('Risk register').textContent).toContain('Per-person formulas must be extended');
    fireEvent.click(screen.getByRole('button', { name: 'Analyse impact' }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toEqual({ changes: [ADD], run_id: 'srn_1', include_workbook: true });
  });

  it('asks to save first and explains how to add a scenario', async () => {
    installMockBridge((method, path) => (method === 'GET' && path.startsWith(`${BASE}/scheduling/impacts`) ? ok([]) : fail(404, 'not_found', path)));
    const { rerender } = render(<BackendStatusProvider><NavigationProvider><ImpactPanel projectId={PROJECT.id} modelId="scm_1" problem={PROBLEM} scenarios={SCENARIOS} runId={null} dirty /></NavigationProvider></BackendStatusProvider>);
    expect(await screen.findByText(/Save the model first/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Analyse impact' })).toBeNull();
    rerender(<BackendStatusProvider><NavigationProvider><ImpactPanel projectId={PROJECT.id} modelId="scm_1" problem={PROBLEM} scenarios={[]} runId={null} dirty={false} /></NavigationProvider></BackendStatusProvider>);
    expect(await screen.findByText(/Add a scenario in the Scenarios tab/)).toBeTruthy();
  });
});

describe('SchedulingLinks', () => {
  it('shows models imported from the file and flags a changed file', async () => {
    const link: ScheduleFileLink = { model_id: 'scm_1', model_name: 'Ward', model_version: 3, sheet: 'Slutschema', range: 'G7:Z257', layout: 'days_rows',
      imported_sha256: 'a'.repeat(64), latest_inspection_sha256: 'b'.repeat(64), latest_inspection_at: '2026-11-30T10:00:00Z', status: 'changed' };
    installMockBridge((_m, path) => (path === `${BASE}/files/pf_1/scheduling-links` ? ok([link]) : fail(404, 'not_found', path)));
    render(<BackendStatusProvider><NavigationProvider><SchedulingLinks projectId={PROJECT.id} fileId="pf_1" inspectionId="ins_1" /></NavigationProvider></BackendStatusProvider>);
    expect(await screen.findByText('file changed since import')).toBeTruthy();
    expect(screen.getByLabelText('Scheduling models from this file').textContent).toContain('Ward');
    expect(screen.getByText(/imported again/)).toBeTruthy();
  });

  it('renders nothing for a file no model uses', async () => {
    installMockBridge((_m, path) => (path === `${BASE}/files/pf_2/scheduling-links` ? ok([]) : fail(404, 'not_found', path)));
    const { container } = render(<BackendStatusProvider><NavigationProvider><SchedulingLinks projectId={PROJECT.id} fileId="pf_2" inspectionId="ins_1" /></NavigationProvider></BackendStatusProvider>);
    await waitFor(() => expect(container.textContent).toBe(''));
  });
});
