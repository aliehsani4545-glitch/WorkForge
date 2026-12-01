import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ScheduleRun, SchedulingProblem } from '@/api/schedulingTypes';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { blankProblem, dayLabel, formatRanges, parseList, parseRanges } from './scheduleModel';
import { ScheduleRunView } from './ScheduleRunView';
import { SchedulingLabPage } from './SchedulingLabPage';

const BASE = `/api/v1/projects/${PROJECT.id}`;

function problem(): SchedulingProblem {
  const p = blankProblem('2027-01-04');
  return {
    ...p,
    name: 'Tiny',
    days: 2,
    employees: [
      { id: 'E1', name: 'Ann', team: 'A', fte: 1, qualifications: [], absences: [], avoid_shift_ids: [], historical_load: 0 },
      { id: 'E2', name: 'Bo', team: 'A', fte: 0.5, qualifications: [], absences: [{ from_day: 1, to_day: 1 }], avoid_shift_ids: [], historical_load: 0 },
    ],
  };
}

function run(status: 'feasible' | 'infeasible'): ScheduleRun {
  const p = problem();
  const feasible = status === 'feasible';
  return {
    id: 'srn_1', project_id: PROJECT.id, created_at: '2026-11-29T10:00:00Z', problem_name: 'Tiny', problem_fingerprint: 'a'.repeat(64),
    request: { problem: p, scenarios: [], solver: { time_limit_seconds: 10, random_seed: 0, workers: 1 }, analyze_resilience: false },
    baseline: {
      status, status_explanation: feasible ? 'Feasible: optimality was not proven.' : 'Infeasible: proven.',
      objective: null, best_bound: null, wall_time_seconds: 0.2,
      assignments: feasible ? [{ employee_id: 'E1', day: 0, shift_id: 'D' }, { employee_id: 'E1', day: 1, shift_id: 'D' }] : [],
      employees: [], fairness: feasible ? { total_weighted_load: 16, mean_abs_deviation: 1, max_abs_deviation: 2, load_per_fte_gap: 1, gini: 0.1, weekend_gap: 0, tag_gaps: {}, preference_violations: 0, changes_from_baseline: null } : null,
      coverage_shortfalls: [], tight_cells: 1,
      conflicts: feasible ? [] : [{ code: 'coverage_impossible', message: 'Day 1 Day needs 3 but only 2 are available', source: 'precheck' }],
      hard_violations: [],
      risks: [{ id: 'RSK-CAP-001', category: 'resilience', severity: 'medium', kind: 'potential_risk', title: 'Cells without slack', description: 'd', evidence: [], mitigation: 'm', affected: [] }],
      notes: [],
    },
    scenarios: [], resilience: null,
  };
}

describe('scheduleModel helpers', () => {
  it('parses 1-based day ranges to 0-based and back', () => {
    expect(parseRanges('8-14, 21')).toEqual({ ranges: [{ from_day: 7, to_day: 13 }, { from_day: 20, to_day: 20 }], error: null });
    expect(parseRanges('x').error).toContain('not a day');
    expect(parseRanges('0').error).toBe('Days start at 1');
    expect(formatRanges([{ from_day: 7, to_day: 13 }, { from_day: 20, to_day: 20 }])).toBe('8-14, 21');
  });
  it('normalises tag lists', () => {
    expect(parseList('Night, night ,Lead Nurse', true)).toEqual(['night', 'lead_nurse']);
  });
  it('labels days without time-zone drift', () => {
    expect(dayLabel('2027-01-04', 0)).toBe('Mon 04/01');
    expect(dayLabel('2027-01-04', 6)).toBe('Sun 10/01');
  });
});

describe('ScheduleRunView', () => {
  it('shows feasible status honestly, metrics, risks and the schedule grid', () => {
    render(<ScheduleRunView run={run('feasible')} />);
    expect(screen.getByText('feasible')).toBeTruthy();
    expect(screen.getByText(/optimality was not proven/)).toBeTruthy();
    expect(screen.getByText('Cells without slack')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Schedule' }));
    const grid = screen.getByTestId('schedule-grid');
    expect(grid.textContent).toContain('Ann');
    expect(grid.textContent).toContain('×'); // Bo absent on day 2
  });
  it('shows the optimisation report without claiming optimality, including a missing bound', () => {
    const r = run('feasible');
    r.baseline.optimisation = {
      quality: 'optimised', objective: 14738, lower_bound: null, gap_percent: null, construction_objective: 210476,
      phases: [
        { name: 'construction', seconds: 0.2, objective: 210476, outcome: 'Valid schedule built.' },
        { name: 'local_search', seconds: 4.5, objective: 14738, outcome: '150000 of 150000 iterations.' },
        { name: 'cp_sat_polish', seconds: 0, objective: 14738, outcome: 'Skipped: no time left within the limit.' },
      ],
      deterministic: true, explanation: 'Optimised but not proven optimal.',
    };
    render(<ScheduleRunView run={r} />);
    const panel = screen.getByLabelText('Optimisation report');
    expect(panel.textContent).toContain('optimised (not proven optimal)');
    expect(panel.textContent).toContain('none');
    expect(panel.textContent).toContain('unknown');
    expect(panel.textContent).not.toContain('proven optimal ');
    expect(screen.getByLabelText('Optimisation phases').textContent).toContain('Skipped: no time left');
  });
  it('lists the conflicts of an infeasible run', () => {
    render(<ScheduleRunView run={run('infeasible')} />);
    expect(screen.getByLabelText('Conflicts').textContent).toContain('only 2 are available');
  });
});

describe('Scheduling Lab page', () => {
  it('loads the example, saves it and starts a solve with the model', async () => {
    const posted: Record<string, unknown> = {};
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/scheduling/models`) return ok([]);
      if (method === 'GET' && path === `${BASE}/scheduling/runs`) return ok([]);
      if (method === 'GET' && path === '/api/v1/scheduling/example') return ok(problem());
      if (method === 'POST' && path === `${BASE}/scheduling/models`) {
        posted.model = body;
        return ok({ ...(body as object), id: 'scm_1', project_id: PROJECT.id, version: 1, created_at: 'x', updated_at: 'x' }, 201);
      }
      if (method === 'POST' && path === `${BASE}/scheduling/runs`) {
        posted.run = body;
        return ok({ id: 'job_1', kind: 'scheduling.solve', status: 'queued', progress: 0, message: null, project_id: PROJECT.id, created_at: 'x', started_at: null, finished_at: null, result: null, error: null, cancel_requested: false }, 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_1') return ok({ id: 'job_1', kind: 'scheduling.solve', status: 'running', progress: 0.1, message: 'Solving', project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result: null, error: null, cancel_requested: false });
      return fail(404, 'not_found', path);
    });
    render(
      <BackendStatusProvider>
        <NavigationProvider initial="scheduling-lab">
          <SchedulingLabPage />
        </NavigationProvider>
      </BackendStatusProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: /Load example/ }));
    expect(await screen.findByDisplayValue('Ann')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(posted.model).toBeTruthy());
    expect((posted.model as { name: string }).name).toBe('Tiny');
    fireEvent.change(screen.getByLabelText('Time limit'), { target: { value: '30' } });
    fireEvent.click(screen.getByLabelText(/Resilience/));
    fireEvent.click(screen.getByRole('button', { name: /^Solve/ }));
    await waitFor(() => expect(posted.run).toBeTruthy());
    const req = posted.run as { problem: SchedulingProblem; analyze_resilience: boolean; solver: { workers: number; random_seed: number; time_limit_seconds: number } };
    expect(req.problem.employees.map((e) => e.id)).toEqual(['E1', 'E2']);
    expect(req.solver).toEqual({ workers: 1, random_seed: 0, time_limit_seconds: 30 });
    expect(req.analyze_resilience).toBe(true);
    expect(await screen.findByTestId('solve-progress')).toBeTruthy();
  });
});
