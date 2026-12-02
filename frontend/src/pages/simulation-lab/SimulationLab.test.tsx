import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { AnalysisResultWithPayload } from '@/api/resultsTypes';
import type { ParametricModel, ParametricResult, QueueResult, SimulationPayload, SimulationRunRequest, StaffingResult } from '@/api/simulationTypes';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ResultView } from './ResultView';
import { SimulationLabPage } from './SimulationLabPage';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const RES_ID = 'RES-20261201-0123456789ab';

const stats = (p50: number) => ({ n: 1000, undefined: 0, mean: p50, sd: 1, p5: p50 - 2, p50, p95: p50 + 2, minimum: p50 - 4, maximum: p50 + 4, threshold_share: 0.25 });

function parametricPayload(): ParametricResult {
  const out = (p50: number, det: number) => ({ output: 'utilisation', deterministic: det, stats: stats(p50), histogram: { edges: [0, 1, 2, 3], counts: [100, 600, 300] } });
  return {
    kind: 'parametric', mode: 'monte_carlo', runs: 1000, seed: 42, primary_output: 'utilisation',
    variables: [{ name: 'demand', label: 'Cases', unit: null, distribution: 'triangular (min 80, most likely 100, max 140)', base: 100, low: 88, high: 125, source_rows: null }],
    formulas: { utilisation: 'demand / 100' },
    scenarios: [
      { scenario_id: 'base', name: 'Baseline', kind: 'base', overrides: [], outputs: [out(1, 1)] },
      { scenario_id: 'demand_up', name: 'Demand +20 %', kind: 'stress', overrides: [{ variable: 'demand', mode: 'scale', value: 1.2 }], outputs: [out(1.2, 1.2)] },
    ],
    tornado: [{ variable: 'demand', low_input: 88, high_input: 125, output_at_low: 0.88, output_at_high: 1.25, swing: 0.37 }],
    sweep: { variable: 'demand', output: 'utilisation', points: [80, 100, 120].map((v) => ({ value: v, deterministic: v / 100, p5: v / 100 - 0.1, p50: v / 100, p95: v / 100 + 0.1, mean: v / 100 })) },
  };
}

function envelope(payload: SimulationPayload, kind: string): AnalysisResultWithPayload<SimulationPayload> {
  return {
    result: {
      id: RES_ID, project_id: PROJECT.id, created_at: '2026-12-01T10:00:00Z', module: 'simulation', kind, title: 'Workload example', status: 'completed',
      summary: 'Parametric simulation (monte carlo), 2 scenario(s)', quality: 'simulated',
      provenance: { inputs: [], parameters: {}, seed: 42, engine: 'simulation', engine_version: '1.0', deterministic: true, input_fingerprint: 'a'.repeat(64) },
      metrics: [],
      findings: [
        { id: 'A-IN-1', finding_class: 'assumption', severity: 'info', statement: 'Input demand: triangular.', evidence: [] },
        { id: 'C-SIM-u', finding_class: 'calculation', severity: 'info', statement: 'Simulated (1000 runs, seed 42): utilisation has median 1.', evidence: [] },
        { id: 'L-NOT-FORECAST', finding_class: 'limitation', severity: 'info', statement: 'Simulated outcomes are not forecasts.', evidence: [] },
      ],
    },
    payload,
  };
}

const job = (status: string, result: unknown = null) => ({
  id: 'job_1', kind: 'simulation.run', status, progress: status === 'succeeded' ? 1 : 0.3, message: status === 'succeeded' ? 'Done' : 'Run 300 of 1000',
  project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, result, error: null, cancel_requested: false,
});

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="simulation-lab">
        <SimulationLabPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('Simulation Lab page', () => {
  it('opens the example, runs a seeded Monte Carlo job and shows the stored result', async () => {
    const posted: { run?: SimulationRunRequest; model?: unknown } = {};
    let finished = false;
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/simulation/models`) return ok([]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?module=simulation`)) return ok(finished ? [{ id: RES_ID, module: 'simulation', kind: 'parametric', title: 'Workload example', status: 'completed', quality: 'simulated', created_at: '2026-12-01T10:00:00Z', input_fingerprint: 'a'.repeat(64), metric_count: 10, finding_count: 3 }] : []);
      if (method === 'POST' && path === `${BASE}/simulation/models`) {
        posted.model = body;
        return ok({ ...(body as object), id: 'sim_1', project_id: PROJECT.id, version: 1, created_at: 'x', updated_at: 'x' }, 201);
      }
      if (method === 'POST' && path === `${BASE}/simulation/runs`) {
        posted.run = body as SimulationRunRequest;
        return ok(job('queued'), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_1') {
        finished = true;
        return ok(job('succeeded', { result_id: RES_ID, kind: 'parametric' }));
      }
      if (method === 'GET' && path === `${BASE}/results/${RES_ID}`) return ok(envelope(parametricPayload(), 'parametric'));
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('No model open')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: /Parametric example/ }));
    expect(await screen.findByLabelText('Formula of utilisation')).toHaveProperty('value', 'workload / (staff * hours)');
    fireEvent.change(screen.getByLabelText('Seed'), { target: { value: '7' } });
    fireEvent.change(screen.getByLabelText('Scenario 1 name'), { target: { value: 'Busier days' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(posted.model).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Run simulation/ }));
    await waitFor(() => expect(posted.run).toBeTruthy());
    const def = posted.run!.definition as ParametricModel;
    expect(def.settings.seed).toBe(7);
    // renaming a scenario keeps its id, so metric keys stay comparable across results
    expect(def.scenarios[0]).toMatchObject({ id: 'demand_up', name: 'Busier days' });
    expect(def.outputs[1]!.expression).toEqual({ type: 'binary', op: '/', left: { type: 'var', name: 'workload' }, right: { type: 'binary', op: '*', left: { type: 'var', name: 'staff' }, right: { type: 'var', name: 'hours' } } });
    expect(posted.run!.model_id).toBe('sim_1');
    const view = await screen.findByTestId('sim-result-view', {}, { timeout: 8000 });
    expect(within(view).getByTestId('sim-disclaimer').textContent).toContain('not forecasts');
    const table = within(view).getByRole('table', { name: 'Scenario comparison' });
    expect(table.textContent).toContain('Demand +20 %');
    expect(table.textContent).toContain(`+${(0.2).toLocaleString()}`); // numbers follow the user's locale
    expect(table.textContent).toContain('25.0 %');
    expect(within(view).getByTestId('sim-histogram')).toBeTruthy();
    expect(within(view).getAllByTestId('tornado-bar')).toHaveLength(1);
    expect(within(view).getByTestId('sim-fan-chart')).toBeTruthy();
    expect(within(view).getByRole('region', { name: 'Limitations' }).textContent).toContain('not forecasts');
    await waitFor(() => expect(screen.getByRole('list', { name: 'Simulation results' }).textContent).toContain('Workload example'));
   }, 15_000); // job polling plus result fetch can exceed the 5 s default under a parallel full-suite run

  it('blocks a run while a formula is invalid', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/simulation/models`) return ok([]);
      if (method === 'GET' && path.startsWith(`${BASE}/results`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /New parametric model/ }));
    const formula = await screen.findByLabelText('Formula of y');
    fireEvent.change(formula, { target: { value: 'x * nope' } });
    expect((await screen.findAllByText(/Unknown name\(s\): nope/)).length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: /Run simulation/ })).toHaveProperty('disabled', true);
    fireEvent.change(formula, { target: { value: 'x * 3' } });
    await waitFor(() => expect(screen.getByRole('button', { name: /Run simulation/ })).toHaveProperty('disabled', false));
  });

  it('shows an error state when models cannot be loaded and an empty state without projects', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/simulation/models`) return fail(500, 'internal_error', 'Database locked');
      if (method === 'GET' && path.startsWith(`${BASE}/results`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    const { unmount } = renderPage();
    expect(await screen.findByText('Could not load simulation models')).toBeTruthy();
    expect(screen.getByText('Database locked')).toBeTruthy();
    expect(await screen.findByText('No simulation results yet')).toBeTruthy();
    unmount();
    installMockBridge((method, path) => (method === 'GET' && path === '/api/v1/projects?include_archived=false' ? ok([]) : fail(404, 'not_found', path)));
    renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
  });
});

describe('ResultView', () => {
  it('renders staffing results with per-day fan chart, comparison and worst cells', () => {
    const s = { mean: 3, sd: 1, p5: 1, p50: 3, p95: 6, maximum: 9 };
    const payload: StaffingResult = {
      kind: 'staffing', run_id: 'srn_0123456789abcdef', problem_name: 'Ward', problem_fingerprint: 'f'.repeat(64), schedule_scenario_id: null, days: 3,
      start_date: '2027-01-04', shifts: ['D'], employees: 4, scheduled_assignments: 9, required_slots: 6, baseline_shortfall_slots: 0, runs: 100, seed: 1, replacement: 'reassign_idle',
      outcomes: [{
        scenario_id: 'base', name: 'Usual absence', parameters: { id: 'base', name: 'Usual absence', absence_rate: 0.05, mean_absence_days: 1, demand_change_percent: 0, demand_change_staff: 0, demand_shift_ids: [], unavailable: [] },
        deterministic_uncovered: 0, uncovered_slots: s, short_cells: s, absences: s, replacements: s, share_runs_with_shortfall: 0.42,
        histogram: { edges: [-0.5, 0.5, 1.5], counts: [58, 42] },
        by_day: [0, 1, 2].map((d) => ({ day: d, required: 2, mean_uncovered: 0.2, p5: 0, p50: 0, p95: 1 })),
        worst_cells: [{ day: 1, shift_id: 'D', required: 2, scheduled: 2, mean_shortfall: 0.3, share_runs_short: 0.3 }],
        validated_samples: 20, validator_rule_violations: 0,
      }],
    };
    render(<ResultView data={envelope(payload, 'staffing')} />);
    expect(screen.getByRole('table', { name: 'Staffing scenario comparison' }).textContent).toContain('42.0 %');
    expect(screen.getByRole('table', { name: 'Most affected shifts' }).textContent).toContain('30.0 %');
    expect(screen.getByTestId('sim-fan-chart')).toBeTruthy();
    expect(screen.getByText(/0 new violation\(s\) in 20 checked/)).toBeTruthy();
  });

  it('renders queue results with backlog over time and n/a for unknown values', () => {
    const s = { mean: 2, sd: 0.5, p5: 1, p50: 2, p95: 3, maximum: 4 };
    const unknown = { mean: null, sd: null, p5: null, p50: null, p95: null, maximum: null };
    const payload: QueueResult = {
      kind: 'queue', time_unit: 'minutes', horizon: 100, replications: 10, seed: 1,
      outcomes: [{
        scenario_id: 'base', name: 'Baseline', parameters: null,
        kpis: [
          { key: 'mean_wait', label: 'Mean wait (started jobs)', unit: 'minutes', stats: s, undefined: 0 },
          { key: 'utilisation', label: 'Server utilisation', unit: 'share', stats: unknown, undefined: 10 },
        ],
        over_time: [25, 50, 75, 100].map((t) => ({ time: t, backlog_p5: 0, backlog_p50: 1, backlog_p95: 3, backlog_mean: 1.2, servers: 2, utilisation_mean: t === 50 ? null : 0.6 })),
        wait_histogram: { edges: [0, 1, 2], counts: [5, 5] },
        class_waits: { job: s },
      }],
    };
    render(<ResultView data={envelope(payload, 'queue')} />);
    const table = screen.getByRole('table', { name: 'Queue scenario comparison' });
    expect(table.textContent).toContain('2 [1 – 3]');
    expect(table.textContent).toContain('n/a [n/a – n/a]');
    expect(screen.getAllByTestId('sim-fan-chart')).toHaveLength(2);
  });
});
