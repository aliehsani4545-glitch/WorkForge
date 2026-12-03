import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ExampleModel, OptimizationModel, OptimizationResultPayload, OptimizeRequest } from '@/api/optimizationTypes';
import type { AnalysisResult } from '@/api/resultsTypes';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { OptimizationLabPage } from './OptimizationLabPage';
import { expandedNames, fmtGap, parseBaseline, parseNumberList } from './optimizationModel';
import { ResultView } from './ResultView';

const BASE = `/api/v1/projects/${PROJECT.id}`;

function lpModel(): OptimizationModel {
  return {
    name: 'Production mix', description: '', sets: [], all_different: [], multi_objective: 'weighted_sum', lexicographic_tolerance: 0, penalty_priority: null,
    variables: [
      { name: 'doors', label: null, kind: 'continuous', lower: 0, upper: null, index_sets: [] },
      { name: 'windows', label: null, kind: 'continuous', lower: 0, upper: null, index_sets: [] },
    ],
    constraints: [
      { name: 'plant1', label: null, group: null, terms: [{ var: 'doors', coef: 1 }], sense: 'le', rhs: 4, kind: 'hard', weight: 1, penalty: 'per_unit' },
      { name: 'plant2', label: null, group: null, terms: [{ var: 'windows', coef: 2 }], sense: 'le', rhs: 12, kind: 'hard', weight: 1, penalty: 'per_unit' },
      { name: 'plant3', label: null, group: null, terms: [{ var: 'doors', coef: 3 }, { var: 'windows', coef: 2 }], sense: 'le', rhs: 18, kind: 'hard', weight: 1, penalty: 'per_unit' },
    ],
    objectives: [{ name: 'profit', label: null, sense: 'maximize', terms: [{ var: 'doors', coef: 3 }, { var: 'windows', coef: 5 }], constant: 0, weight: 1, priority: 0 }],
  };
}

const EXAMPLE: ExampleModel = { id: 'production_lp', title: 'Production mix (LP)', description: 'd', known_optimum: 36, model: lpModel() };

function payload(over: Partial<OptimizationResultPayload> = {}): OptimizationResultPayload {
  return {
    model_name: 'Production mix', model_fingerprint: 'f'.repeat(64), status: 'optimal', status_explanation: 'Proven optimal: the solver proved no better solution exists.',
    quality: { label: 'optimal', proven_optimal: true, optimality_proven: true, approximate: false, heuristic: false, time_limited: false, feasibility_verified: true },
    objective_sense: 'maximize', objective: 36, best_bound: 36, gap: 0, soft_penalty: 0,
    objectives: [{ name: 'profit', label: null, sense: 'maximize', weight: 1, priority: 0, value: 36 }],
    stages: [{ priority: 0, objectives: ['profit'], includes_penalty: false, status: 'optimal', objective: 36, best_bound: 36, gap: 0, seconds: 0.01, time_limited: false, backend: 'glop' }],
    backend: 'GLOP', backend_reason: 'continuous model', deterministic: true, solve_seconds: 0.01,
    summary: { variables: 2, continuous: 2, integer: 0, binary: 0, hard_constraints: 3, soft_constraints: 0, all_different: 0, objectives: 1, multi_objective: 'weighted_sum', problem_class: 'LP' },
    variables: [
      { name: 'doors', label: null, kind: 'continuous', value: 2, lower: 0, upper: null, reduced_cost: 0 },
      { name: 'windows', label: null, kind: 'continuous', value: 6, lower: 0, upper: null, reduced_cost: 0 },
    ],
    constraints: [
      { name: 'plant1', label: null, group: null, kind: 'hard', sense: 'le', rhs: 4, activity: 2, slack: 2, binding: false, violation: 0, penalty: 0, dual: 0 },
      { name: 'plant2', label: null, group: null, kind: 'hard', sense: 'le', rhs: 12, activity: 12, slack: 0, binding: true, violation: 0, penalty: 0, dual: 1.5 },
      { name: 'plant3', label: null, group: null, kind: 'hard', sense: 'le', rhs: 18, activity: 18, slack: 0, binding: true, violation: 0, penalty: 0, dual: 1 },
    ],
    verification: { feasible: true, tolerance: 1e-6, max_hard_violation: 0, bound_violations: [], integrality_violations: [], hard_violations: [], objective_recomputed: 36, notes: [] },
    conflict: null,
    sensitivity: { available: true, reason: 'LP duals from GLOP.', convention: 'Change in objective per unit increase of the limit.' },
    parametric: [], alternatives: [], alternatives_note: null, baseline: null,
    explanation: { optimized: 'maximize profit', constraints: '3 hard constraints', solver: 'GLOP', proof: 'proven', limitations: ['Linear model only.'] },
    notes: [], engine_version: '1.0.0',
    ...over,
  };
}

function result(p: OptimizationResultPayload): AnalysisResult {
  return {
    id: 'res_1', project_id: PROJECT.id, created_at: '2026-12-01T10:00:00Z', module: 'optimization', kind: 'solve', title: `${p.model_name}: ${p.quality.label}`,
    status: 'completed', quality: p.quality.label, summary: null,
    provenance: { inputs: [], parameters: {}, seed: 0, engine: 'optimization', engine_version: '1.0.0', deterministic: true, input_fingerprint: 'a'.repeat(64) },
    metrics: [], findings: [],
  };
}

describe('optimizationModel helpers', () => {
  it('parses baselines and number lists, rejecting junk', () => {
    expect(parseBaseline('x[a,b] = 1\n y = 2.5 ')).toEqual({ values: { 'x[a,b]': 1, y: 2.5 }, error: null });
    expect(parseBaseline('')).toEqual({ values: null, error: null });
    expect(parseBaseline('x 1').error).toContain('name = value');
    expect(parseNumberList('1, 2;3').values).toEqual([1, 2, 3]);
    expect(parseNumberList('1, a').error).toBeTruthy();
  });
  it('formats an unknown gap as unknown, never 0', () => {
    expect(fmtGap(null)).toBe('unknown');
    expect(fmtGap(0)).toBe('0 %');
  });
  it('expands indexed families like the backend', () => {
    const m = lpModel();
    m.sets = [{ name: 'A', members: [{ id: 'a' }, { id: 'b' }] }, { name: 'T', members: [{ id: 't1' }] }];
    m.variables = [{ name: 'x', kind: 'binary', lower: 0, upper: 1, index_sets: ['A', 'T'] }];
    expect(expandedNames(m)).toEqual(['x[a,t1]', 'x[b,t1]']);
  });
});

describe('ResultView', () => {
  it('shows a proven optimum with bound, gap, binding constraints and shadow prices', () => {
    const p = payload();
    render(<ResultView result={result(p)} payload={p} />);
    expect(screen.getByText('proven optimal')).toBeTruthy();
    expect(screen.getByTestId('objective-value').textContent).toBe('36');
    expect(screen.getByText('0 %')).toBeTruthy();
    expect(screen.getByLabelText('Solution values').textContent).toContain('windows');
    fireEvent.click(screen.getByRole('tab', { name: 'Constraints' }));
    expect(screen.getAllByText('binding')).toHaveLength(2);
    fireEvent.click(screen.getByRole('tab', { name: 'Sensitivity' }));
    expect(screen.getByLabelText('Shadow prices').textContent).toContain('1.5');
  });
  it('labels a time-limited solution as unproven and never as optimal', () => {
    const p = payload({
      status: 'feasible', status_explanation: 'Feasible: the time limit was reached before optimality was proven.', best_bound: 40, gap: 0.1,
      quality: { label: 'feasible', proven_optimal: false, optimality_proven: false, approximate: false, heuristic: false, time_limited: true, feasibility_verified: true },
    });
    render(<ResultView result={result(p)} payload={p} />);
    expect(screen.getByText('feasible, optimality not proven')).toBeTruthy();
    expect(screen.getByText('time-limited')).toBeTruthy();
    expect(screen.getByText('optimality unproven')).toBeTruthy();
    expect(screen.queryByText('proven optimal')).toBeNull();
    expect(screen.getByText('10.000 %')).toBeTruthy();
  });
  it('explains infeasibility with the conflicting constraints', () => {
    const p = payload({
      status: 'infeasible', status_explanation: 'Infeasible: proven.', objective: null, best_bound: null, gap: null, verification: null, variables: [], constraints: [],
      quality: { label: 'infeasible', proven_optimal: false, optimality_proven: false, approximate: false, heuristic: false, time_limited: false, feasibility_verified: false },
      conflict: { method: 'deletion filter', constraints: ['demand', 'cap_a', 'cap_b'], minimal: true, elastic: [{ name: 'demand', relaxation: 2 }], elastic_total: 2, elastic_status: 'optimal', notes: [] },
    });
    render(<ResultView result={result(p)} payload={p} />);
    const view = screen.getByTestId('conflict-view');
    expect(view.textContent).toContain('Irreducible conflict');
    expect(view.textContent).toContain('demand, cap_a, cap_b');
    expect(view.textContent).toContain('demand by 2');
    expect(screen.getByText('unknown', { selector: '[data-testid="objective-value"]' })).toBeTruthy();
  });

  it('shows a trade-off curve with unproven and dominated points marked', () => {
    const p = payload({
      tradeoff: { primary: 'profit', secondary: 'risk', primary_sense: 'maximize', secondary_sense: 'minimize', notes: ['Epsilon-constraint method.'],
        points: [
          { index: 1, secondary_limit: null, status: 'optimal', primary: 30, secondary: 9, proven_optimal: true, verified: true, dominated: false },
          { index: 2, secondary_limit: 6, status: 'feasible', primary: 21, secondary: 6, proven_optimal: false, verified: true, dominated: true },
        ] },
    });
    render(<ResultView result={result(p)} payload={p} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Trade-off (2)' }));
    const view = screen.getByTestId('tradeoff-view');
    expect(view.textContent).toContain('anchor');
    expect(view.textContent).toContain('feasible (unproven) · dominated');
    expect(view.textContent).toContain('Epsilon-constraint method.');
  });
});

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="optimization-lab">
        <OptimizationLabPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

const job = (status: string, result: unknown = null) => ({
  id: 'job_1', kind: 'optimization.solve', status, progress: status === 'succeeded' ? 1 : 0.2, message: null, project_id: PROJECT.id,
  created_at: 'x', started_at: 'x', finished_at: status === 'succeeded' ? 'x' : null, result, error: null, cancel_requested: false,
});

describe('Optimization Lab page', () => {
  it('opens an example, edits it, saves it, solves it and shows the stored result', async () => {
    const posted: Record<string, unknown> = {};
    let solved = false;
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === '/api/v1/optimization/examples') return ok([EXAMPLE]);
      if (method === 'GET' && path === `${BASE}/optimization/models`) return ok([]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok(solved ? [{ id: 'res_1', module: 'optimization', kind: 'solve', title: 'Production mix: optimal', status: 'completed', quality: 'optimal', created_at: '2026-12-01T10:00:00Z', input_fingerprint: 'a', metric_count: 1, finding_count: 1 }] : []);
      if (method === 'POST' && path === `${BASE}/optimization/models`) {
        posted.model = body;
        return ok({ ...(body as object), id: 'opm_0000000000000001', project_id: PROJECT.id, version: 1, created_at: 'x', updated_at: 'x' }, 201);
      }
      if (method === 'POST' && path === `${BASE}/optimization/solve`) {
        posted.solve = body;
        return ok(job('queued'), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_1') {
        solved = true;
        return ok(job('succeeded', { result_id: 'res_1', status: 'optimal', quality: 'optimal' }));
      }
      if (method === 'GET' && path === `${BASE}/results/res_1`) return ok({ result: result(payload()), payload: payload() });
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('No model open')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: /Production mix \(LP\)/ }));
    const editor = await screen.findByTestId('model-editor');
    expect(within(editor).getByDisplayValue('windows')).toBeTruthy();
    fireEvent.change(within(editor).getByLabelText('Model name'), { target: { value: 'Mix v2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(posted.model).toBeTruthy());
    expect((posted.model as { name: string }).name).toBe('Mix v2');
    fireEvent.change(screen.getByLabelText('Time limit'), { target: { value: '30' } });
    fireEvent.change(screen.getByLabelText(/Baseline to compare/), { target: { value: 'doors = 4\nwindows = 3' } });
    fireEvent.click(screen.getByRole('button', { name: 'Solve' }));
    await waitFor(() => expect(posted.solve).toBeTruthy());
    const req = posted.solve as OptimizeRequest;
    expect(req.model.name).toBe('Mix v2');
    expect(req.model_id).toBe('opm_0000000000000001');
    expect(req.solver).toMatchObject({ time_limit_seconds: 30, deterministic: true, workers: 1, random_seed: 0 });
    expect(req.analysis.baseline).toEqual({ doors: 4, windows: 3 });
    const view = await screen.findByTestId('optimization-result');
    expect(within(view).getByText('proven optimal')).toBeTruthy();
    expect(within(view).getByTestId('objective-value').textContent).toBe('36');
    expect(await screen.findByLabelText('Optimization results')).toBeTruthy();
  });

  it('rejects a malformed baseline before solving', async () => {
    const calls: string[] = [];
    installMockBridge((method, path) => {
      calls.push(`${method} ${path}`);
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === '/api/v1/optimization/examples') return ok([EXAMPLE]);
      if (method === 'GET' && path === `${BASE}/optimization/models`) return ok([]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'New' }));
    fireEvent.change(await screen.findByLabelText(/Baseline to compare/), { target: { value: 'nonsense' } });
    fireEvent.click(screen.getByRole('button', { name: 'Solve' }));
    expect(await screen.findByText('Baseline not understood')).toBeTruthy();
    expect(calls.some((c) => c.includes('/optimization/solve'))).toBe(false);
  });

  it('shows the empty state without projects and an error state when examples fail', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([]);
      return fail(404, 'not_found', path);
    });
    const first = renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
    first.unmount();

    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === '/api/v1/optimization/examples') return fail(500, 'internal_error', 'boom');
      if (method === 'GET' && path === `${BASE}/optimization/models`) return ok([]);
      if (method === 'GET' && path.startsWith(`${BASE}/results?`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('internal_error')).toBeTruthy();
  });
});
