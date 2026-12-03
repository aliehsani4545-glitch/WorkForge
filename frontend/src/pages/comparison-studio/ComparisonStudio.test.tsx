import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ComparisonReport } from '@/api/comparisonTypes';
import type { AnalysisResult, AnalysisResultSummary } from '@/api/resultsTypes';
import type { Job } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ComparisonResultView } from './ComparisonResultView';
import { ComparisonStudioPage } from './ComparisonStudioPage';
import { fmtRel, fmtValue } from './comparisonModel';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const R1 = 'RES-20261201-000000000001';
const R2 = 'RES-20261201-000000000002';
const CMP = 'RES-20261201-0000000000cc';

function summary(id: string, title: string, module = 'statistics', kind = 'descriptive'): AnalysisResultSummary {
  return { id, module, kind, title, status: 'completed', quality: 'deterministic', created_at: '2026-12-01T10:00:00Z', input_fingerprint: 'a'.repeat(64), metric_count: 2, finding_count: 0 };
}

function job(over: Partial<Job> = {}): Job {
  return { id: 'job_c', kind: 'comparison.run', project_id: PROJECT.id, status: 'queued', progress: null, message: null, created_at: '2026-12-01T10:00:00Z', started_at: null, finished_at: null, cancel_requested: false, result: null, error: null, ...over };
}

const SIDE = { module: 'statistics', kind: 'descriptive', status: 'completed', quality: 'deterministic', engine: 'statistics', engine_version: '1.0', seed: null, deterministic: true, data_fingerprints: ['a'.repeat(64)], inputs_without_fingerprint: 0 };

const REPORT: ComparisonReport = {
  kind: 'results',
  title: 'Result comparison: A vs 1 other(s)',
  summary: '2 results compared with the baseline: 2 metric(s), 0 better, 1 worse.',
  request: { kind: 'results', result_ids: [R1, R2] },
  metrics: {
    sides: [
      { ...SIDE, index: 0, ref: R1, label: 'A', input_fingerprint: 'b'.repeat(64) },
      { ...SIDE, index: 1, ref: R2, label: 'B', input_fingerprint: 'c'.repeat(64) },
    ],
    rows: [
      { key: 'h.mean', label: 'Mean of h', unit: null, basis: 'calculated', direction: 'lower_is_better', group: 'h', values: [40, 50], present: [true, true], units: [null, null], bases: ['calculated', 'calculated'], deltas: [{ side: 1, verdict: 'worse', abs_diff: 10, rel_diff: 0.25, reason: null }] },
      { key: 'h.sd', label: 'SD of h', unit: null, basis: 'calculated', direction: 'neutral', group: 'h', values: [null, 1], present: [true, true], units: [null, null], bases: ['calculated', 'calculated'], deltas: [{ side: 1, verdict: 'not_computable', abs_diff: null, rel_diff: null, reason: 'Not computable in the baseline.' }] },
      { key: 'h.min', label: 'Min of h', unit: 'min', basis: 'measured', direction: 'neutral', group: 'h', values: [60, 1], present: [true, true], units: ['min', 'h'], bases: ['measured', 'measured'], deltas: [{ side: 1, verdict: 'not_comparable', abs_diff: null, rel_diff: null, reason: 'Units differ: min in the baseline, h in B.' }] },
      { key: 'h.n', label: 'n', unit: null, basis: 'measured', direction: 'neutral', group: 'h', values: [8, 8], present: [true, true], units: [null, null], bases: ['measured', 'measured'], deltas: [{ side: 1, verdict: 'same', abs_diff: 0, rel_diff: 0, reason: null }] },
    ],
    rows_truncated: false,
    counts: { metrics: 4, better: 0, worse: 1, same: 1, changed: 0, not_comparable: 1, not_computable: 1 },
    provenance: { data_identical: true, runs_identical: false, modules_differ: false, kinds_differ: false, engines_differ: false, engine_versions_differ: false, parameter_differences: [{ path: 'conf', values: ['0.95', '0.99'] }], parameter_differences_truncated: false, seeds: [null, null], seeds_differ: false, simulated_metrics: false, non_deterministic_sides: [], statuses_differ: false, qualities_differ: false },
    tolerance: 'math.isclose(rel_tol=1e-12, abs_tol=1e-12)',
  },
  dataset: null,
  workbook: null,
  schedules: null,
  reviews: null,
  findings: [],
  notes: [],
};

const ENVELOPE: AnalysisResult = {
  id: CMP,
  project_id: PROJECT.id,
  created_at: '2026-12-01T11:00:00Z',
  module: 'comparison',
  kind: 'result_comparison',
  title: REPORT.title,
  status: 'completed',
  status_explanation: null,
  quality: 'deterministic',
  summary: REPORT.summary,
  provenance: { inputs: [{ kind: 'result', ref: R1, fingerprint: 'b'.repeat(64), label: 'A' }, { kind: 'result', ref: R2, fingerprint: 'c'.repeat(64), label: 'B' }], parameters: {}, seed: null, engine: 'comparison', engine_version: '1.0', deterministic: true, input_fingerprint: 'd'.repeat(64) },
  metrics: [],
  findings: [
    { id: 'CMP-parameters-differ', finding_class: 'fact', severity: 'low', statement: '1 parameter(s) differ: conf.', evidence: [] },
    { id: 'CMP-counts', finding_class: 'calculation', severity: 'info', statement: '4 metric(s) across 2 sides.', evidence: [] },
    { id: 'CMP-not-comparable', finding_class: 'limitation', severity: 'low', statement: '<b>Units</b> differ for h.min', evidence: [] },
  ],
};

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="comparison-studio">
        <ComparisonStudioPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

afterEach(() => {
  try {
    localStorage.clear();
  } catch {
    /* ignore */
  }
});

describe('comparisonModel', () => {
  it('never shows unknown values as 0', () => {
    expect(fmtValue(null)).toBe('not computable');
    expect(fmtValue(5, false)).toBe('missing');
    expect(fmtRel(null)).toBe('–');
    expect(fmtRel(0.25)).toBe('+25%');
  });
});

describe('ComparisonStudioPage', () => {
  it('compares two stored results and renders differences, reasons, findings and history', async () => {
    let posted: unknown = null;
    let ran = false;
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/results?limit=300`) return ok([summary(R1, 'A'), summary(R2, 'B')]);
      if (method === 'GET' && path === `${BASE}/comparisons?limit=100`) return ok(ran ? [summary(CMP, REPORT.title, 'comparison', 'result_comparison')] : []);
      if (method === 'POST' && path === `${BASE}/comparisons`) {
        posted = body;
        return ok(job(), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_c') {
        ran = true;
        return ok(job({ status: 'succeeded', progress: 1, result: { result_id: CMP, kind: 'result', status: 'completed' } }));
      }
      if (method === 'GET' && path === `${BASE}/comparisons/${CMP}`) return ok({ result: ENVELOPE, payload: REPORT });
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('No comparisons in this project yet.')).toBeTruthy();
    const run = screen.getByRole('button', { name: 'Run comparison' }) as HTMLButtonElement;
    expect(run.disabled).toBe(true);
    const list = await screen.findByRole('list', { name: 'Stored results' });
    fireEvent.click(within(list).getByLabelText(/^A ·/));
    expect(run.disabled).toBe(true);
    fireEvent.click(within(list).getByLabelText(/^B ·/));
    expect(within(list).getByText('baseline')).toBeTruthy();
    await waitFor(() => expect(run.disabled).toBe(false));
    fireEvent.click(run);

    const result = await screen.findByTestId('comparison-result');
    expect(posted).toEqual({ kind: 'results', result_ids: [R1, R2] });
    const table = within(result).getByRole('table', { name: 'Metric comparison' });
    const mean = within(table).getByTestId('metric-row-h.mean');
    expect(mean.textContent).toContain('+10');
    expect(mean.textContent).toContain('+25%');
    expect(mean.textContent).toContain('worse');
    const sd = within(table).getByTestId('metric-row-h.sd');
    expect(sd.textContent).toContain('not computable');
    expect(within(table).getByTestId('metric-row-h.min').textContent).toContain('Units differ: min in the baseline, h in B.');
    expect(within(result).getByTestId('provenance-flags').textContent).toContain('Same input data');
    expect(within(result).getByRole('table', { name: 'Parameter differences' }).textContent).toContain('0.99');
    // Findings grouped by class; text is plain, never HTML.
    expect(within(result).getByRole('region', { name: 'Facts' }).textContent).toContain('conf');
    expect(within(result).getByRole('region', { name: 'Limitations' }).textContent).toContain('<b>Units</b>');
    // Only differences hides the equal row.
    fireEvent.click(within(result).getByLabelText('Only differences'));
    expect(within(table).queryByTestId('metric-row-h.n')).toBeNull();
    await waitFor(() => expect(within(screen.getByRole('list', { name: 'Comparison history' })).getAllByRole('listitem')).toHaveLength(1));
  });

  it('shows an empty state for schedules without runs and an error from the history', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/results?limit=300`) return ok([]);
      if (method === 'GET' && path === `${BASE}/scheduling/runs`) return ok([]);
      if (method === 'GET' && path === `${BASE}/comparisons?limit=100`) return fail(500, 'internal_error', 'boom');
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText(/No stored analysis results/)).toBeTruthy();
    expect(await screen.findByText(/Could not load comparison history/)).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Schedules' }));
    expect(await screen.findByText(/No scheduling runs in this project yet/)).toBeTruthy();
  });

  it('shows the no-projects state', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
  });
});

describe('ComparisonResultView structural differences', () => {
  it('lists new and removed findings with how they were paired', () => {
    const report: ComparisonReport = { ...REPORT, findings_diff: [{ side_index: 1, counts: { new: 1, removed: 1, severity_changed: 1, persisting: 0, new_high: 1, removed_high: 0 },
      new: [{ change: 'new', basis: 'unmatched', current: { id: 'RSK-3', finding_class: 'fact', severity: 'critical', statement: 'new risk' } }],
      removed: [{ change: 'removed', basis: 'unmatched', baseline: { id: 'RSK-1', finding_class: 'fact', severity: 'high', statement: 'old risk' } }],
      severity_changed: [{ change: 'severity_raised', basis: 'same_class_and_evidence', baseline: { id: 'R-a', finding_class: 'fact', severity: 'low', statement: 's' }, current: { id: 'R-b', finding_class: 'fact', severity: 'high', statement: 's' } }],
      persisting: [] }] };
    render(<ComparisonResultView result={ENVELOPE} report={report} />);
    const view = screen.getByTestId('findings-diff');
    expect(view.textContent).toContain('1 new (1 high or critical)');
    expect(view.textContent).toContain('new · critical · RSK-3: new risk');
    expect(view.textContent).toContain('removed · high · RSK-1');
    expect(view.textContent).toContain('paired by same class and evidence');
  });

  it('shows relationship changes, and the reason when graphs are not comparable', () => {
    const graph = { comparable: true, reason: null, nodes_added: ['E'], nodes_removed: ['D'], complete: true,
      counts: { edges_added: 1, edges_removed: 1, edges_changed: 1, nodes_added: 1, nodes_removed: 1 },
      edges: [{ source: 'C', target: 'E', change: 'added' as const, kind_after: 'uses', weight_after: 2, count_after: 1 },
        { source: 'B', target: 'C', change: 'changed' as const, kind_before: 'uses', kind_after: 'uses', weight_before: 1, weight_after: 3, count_before: 1, count_after: 2 }] };
    const { unmount } = render(<ComparisonResultView result={ENVELOPE} report={{ ...REPORT, kind: 'graphs', metrics: null, graph }} />);
    const view = screen.getByTestId('graph-diff');
    expect(view.textContent).toContain('1 edge(s) added, 1 removed, 1 changed');
    expect(within(view).getByText('1 → 3')).toBeTruthy();
    unmount();
    render(<ComparisonResultView result={ENVELOPE} report={{ ...REPORT, kind: 'graphs', metrics: null, graph: { ...graph, comparable: false, reason: 'the edges mean different things', edges: [] } }} />);
    expect(screen.getByTestId('graph-diff').textContent).toBe('the edges mean different things');
  });

  it('shows model differences by path', () => {
    const model = { comparable: true, reason: null, change_count: 1, sections: { model: 1 },
      changes: [{ path: 'model.constraints[cap].rhs', change: 'changed' as const, before: '10', after: '12' }] };
    render(<ComparisonResultView result={ENVELOPE} report={{ ...REPORT, kind: 'models', metrics: null, model }} />);
    const view = screen.getByTestId('model-diff');
    expect(within(view).getByText('model.constraints[cap].rhs')).toBeTruthy();
    expect(view.textContent).toContain('1 difference(s): model 1');
  });
});
