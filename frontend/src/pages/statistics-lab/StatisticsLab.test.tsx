import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { AnalysisResult, AnalysisResultSummary } from '@/api/resultsTypes';
import type { Chart, StatisticsReport, TableSchema } from '@/api/statisticsTypes';
import type { Job } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ResultView } from './ResultView';
import { BoxChart, HistogramChart, niceTicks, XYChart } from './StatCharts';
import { StatisticsLabPage } from './StatisticsLabPage';
import { DEFAULT_DRAFT, parseDraft } from './statsModel';

const FILE = projectFile({ id: 'pfl_0000000000000001', name: 'hours.csv' });
const BASE = `/api/v1/projects/${PROJECT.id}`;
const RID = 'RES-20261201-0123456789ab';

const SCHEMA: TableSchema = {
  file_id: FILE.id,
  table_id: 'data',
  row_count: 6,
  columns: [
    { name: 'Hours', inferred_type: 'integer', null_count: 1, numeric_count: 5, distinct_count: 5 },
    { name: 'Dept', inferred_type: 'string', null_count: 0, numeric_count: 0, distinct_count: 2 },
  ],
  diagnostics: [],
};

function report(over: Partial<StatisticsReport> = {}): StatisticsReport {
  const request = { ...parseOk(), variables: ['Hours'] };
  return {
    analysis: 'descriptive',
    title: 'Descriptive statistics: Hours',
    status: 'completed',
    status_explanation: null,
    summary: "Descriptive statistics of table 'data' in hours.csv (6 rows): 1 numeric variable(s) described.",
    file_id: FILE.id,
    file_name: 'hours.csv',
    table_id: 'data',
    sha256: 'a'.repeat(64),
    row_count: 6,
    variables: [{ name: 'Hours', role: 'variable', inferred_type: 'integer', total: 6, used: 5, missing: 1, non_numeric: 0, non_finite: 0 }],
    request,
    tables: [
      {
        id: 'descriptive',
        title: 'Descriptive statistics',
        columns: [
          { key: 'column', label: 'Column', kind: 'text' },
          { key: 'mean', label: 'Mean', kind: 'number' },
          { key: 'cv', label: 'CV', kind: 'number' },
        ],
        rows: [{ column: 'Hours', mean: 35.2, cv: null }],
        note: null,
      },
    ],
    charts: [{ id: 'hist-0', kind: 'histogram', title: 'Distribution of Hours', x_label: 'Hours', y_label: 'Count', bins: [{ lower: 30, upper: 35, count: 2 }, { lower: 35, upper: 40, count: 3 }], boxes: null, series: null, bars: null, x_is_time: false, note: null }],
    tests: [
      {
        id: 'welch_t',
        name: "Welch's t-test",
        method: 'scipy.stats.ttest_ind(equal_var=False)',
        null_hypothesis: 'Equal means',
        statistic_name: 't',
        statistic: -2,
        df: 8,
        df2: null,
        p_value: 0.0805,
        p_adjusted: null,
        adjustment: null,
        alpha: 0.05,
        significant: false,
        estimate_name: 'Mean difference',
        estimate: -2,
        ci_low: -4.3,
        ci_high: 0.3,
        effect_size_name: "Hedges' g",
        effect_size: -1.14,
        effect_size_magnitude: 'large',
        n: 10,
        recommended: true,
        assumptions: [{ assumption: 'Normality of y in group a', status: 'violated', method: 'scipy.stats.shapiro', statistic: 0.8, p_value: 0.01, detail: 'Shapiro-Wilk p = 0.01.' }],
        interpretation: 'Not statistically significant (p = 0.0805).',
      },
    ],
    metrics: [{ key: 'Hours.mean', label: 'Mean of Hours', value: 35.2, unit: null, basis: 'calculated', group: 'Hours', note: null }],
    findings: [
      { id: 'STAT-1', finding_class: 'calculation', severity: 'info', statement: "'Hours': mean 35.2 (n = 5).", columns: ['Hours'] },
      { id: 'STAT-2', finding_class: 'limitation', severity: 'info', statement: 'Correlation is not causation.', columns: [] },
    ],
    methodology: ['Standard deviation uses n - 1.'],
    quality_context: { available: false, quality_id: null, created_at: null, stale: null, row_count: null, relevant_findings: [], note: 'No Data Intelligence quality report exists for this table.' },
    diagnostics: [],
    engine_version: '1.0',
    ...over,
  };
}

function parseOk() {
  const p = parseDraft({ ...DEFAULT_DRAFT, variables: ['Hours'] }, FILE.id, 'data');
  if (!p.ok) throw new Error('fixture');
  return p.request;
}

function envelope(): AnalysisResult {
  return {
    id: RID,
    project_id: PROJECT.id,
    created_at: '2026-12-01T10:00:00Z',
    module: 'statistics',
    kind: 'descriptive',
    title: 'Descriptive statistics: Hours',
    status: 'completed',
    status_explanation: null,
    quality: 'deterministic',
    summary: null,
    provenance: { inputs: [], parameters: {}, seed: null, engine: 'statistics', engine_version: '1.0', deterministic: true, input_fingerprint: 'b'.repeat(64) },
    metrics: [{ key: 'Hours.mean', label: 'Mean of Hours', value: 35.2, unit: null, basis: 'calculated', direction: 'neutral', group: 'Hours', note: null }],
    findings: [],
  };
}

const SUMMARY: AnalysisResultSummary = {
  id: RID,
  module: 'statistics',
  kind: 'descriptive',
  title: 'Descriptive statistics: Hours',
  status: 'completed',
  quality: 'deterministic',
  created_at: '2026-12-01T10:00:00Z',
  input_fingerprint: 'b'.repeat(64),
  metric_count: 1,
  finding_count: 2,
};

function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_s',
    kind: 'statistics.run',
    project_id: PROJECT.id,
    status: 'queued',
    progress: null,
    message: null,
    created_at: '2026-12-01T10:00:00Z',
    started_at: null,
    finished_at: null,
    cancel_requested: false,
    result: null,
    error: null,
    ...over,
  };
}

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="statistics-lab">
        <StatisticsLabPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('statsModel', () => {
  it('builds the exact request and enforces roles', () => {
    expect(parseOk()).toEqual({
      file_id: FILE.id,
      table_id: 'data',
      analysis: 'descriptive',
      variables: ['Hours'],
      group_by: [],
      x_column: null,
      predictors: [],
      options: expect.objectContaining({ alpha: 0.05, confidence: 0.95, outlier_threshold: null, bins: null, test: 'one_sample' }),
    });
    const bad = parseDraft({ ...DEFAULT_DRAFT, analysis: 'correlation', variables: ['a'], alpha: '0.7' }, FILE.id, 'data');
    expect(bad.ok).toBe(false);
    if (!bad.ok) {
      expect(bad.errors.variables).toBeTruthy();
      expect(bad.errors.alpha).toBeTruthy();
    }
    const ts = parseDraft({ ...DEFAULT_DRAFT, analysis: 'timeseries' }, FILE.id, 'data');
    expect(!ts.ok && ts.errors.xColumn).toBeTruthy();
    const paired = parseDraft({ ...DEFAULT_DRAFT, analysis: 'hypothesis_test', test: 'paired', variables: ['a'] }, FILE.id, 'data');
    expect(paired.ok).toBe(false);
    const clash = parseDraft({ ...DEFAULT_DRAFT, analysis: 'group_comparison', variables: ['a'], groupBy: ['a'] }, FILE.id, 'data');
    expect(!clash.ok && clash.errors.roles).toBeTruthy();
  });

  it('nice ticks cover the range', () => {
    expect(niceTicks(0, 10)).toEqual([0, 2, 4, 6, 8, 10]);
    expect(niceTicks(3, 3)).toEqual([3]);
  });
});

describe('charts', () => {
  const base: Chart = { id: 'c', kind: 'histogram', title: 'T', x_label: null, y_label: null, bins: null, boxes: null, series: null, bars: null, x_is_time: false, note: null };

  it('histogram draws one bar per bin from the data', () => {
    render(<HistogramChart chart={{ ...base, bins: [{ lower: 0, upper: 1, count: 2 }, { lower: 1, upper: 2, count: 0 }, { lower: 2, upper: 3, count: 5 }] }} />);
    expect(screen.getAllByTestId('stat-histogram-bar')).toHaveLength(3);
    expect(screen.getByRole('img', { name: /T: 3 bins/ })).toBeTruthy();
  });

  it('box plot draws boxes and outliers', () => {
    render(<BoxChart chart={{ ...base, kind: 'box', boxes: [{ label: 'x', n: 6, q1: 2, median: 3, q3: 4, whisker_low: 1, whisker_high: 5, mean: 19, outliers: [100] }] }} />);
    expect(screen.getAllByTestId('stat-box')).toHaveLength(1);
    expect(screen.getByTestId('stat-box').querySelector('title')!.textContent).toContain('1 outlier(s)');
  });

  it('scatter draws points and a fit line with a legend', () => {
    render(
      <XYChart
        chart={{
          ...base,
          kind: 'scatter',
          series: [
            { name: 'Observations', style: 'points', points: [{ x: 1, y: 2 }, { x: 2, y: 4 }, { x: 3, y: 5 }] },
            { name: 'Least-squares line', style: 'line', points: [{ x: 1, y: 2.2 }, { x: 3, y: 5.2 }] },
          ],
        }}
      />,
    );
    expect(screen.getByTestId('stat-points').querySelectorAll('circle')).toHaveLength(3);
    expect(screen.getByTestId('stat-polyline')).toBeTruthy();
    expect(within(screen.getByLabelText('Legend')).getByText('Least-squares line')).toBeTruthy();
  });
});

describe('ResultView', () => {
  it('shows tests with assumptions, n/a for unknown values and classed findings', () => {
    render(<ResultView result={envelope()} report={report()} />);
    const card = screen.getByTestId('test-card');
    expect(within(card).getByText('recommended')).toBeTruthy();
    expect(within(card).getByTestId('test-p').textContent).toBe('0.0805');
    expect(within(card).getByTestId('assumption').textContent).toContain('violated');
    const table = screen.getByRole('table', { name: 'Descriptive statistics' });
    expect(within(table).getByText('n/a')).toBeTruthy(); // CV null is never shown as 0
    expect(screen.getByRole('region', { name: 'Limitations and warnings' }).textContent).toContain('not causation');
    expect(screen.getByTestId('result-quality-context').textContent).toContain('No Data Intelligence quality report');
  });
});

describe('StatisticsLabPage', () => {
  it('selects a variable, runs the job, shows the stored result and history', async () => {
    let ran = false;
    let posted: unknown;
    const mock = installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/statistics/columns?table_id=data`) return ok(SCHEMA);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/quality?table_id=data`) return fail(404, 'not_analyzed', 'Not analysed');
      if (method === 'GET' && path === `${BASE}/results?module=statistics&limit=100`) return ok(ran ? [SUMMARY] : []);
      if (method === 'POST' && path === `${BASE}/statistics/runs`) {
        posted = body;
        return ok(job(), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_s') {
        ran = true;
        return ok(job({ status: 'succeeded', progress: 1, result: { result_id: RID, status: 'completed' } }));
      }
      if (method === 'GET' && path === `${BASE}/results/${RID}`) return ok({ result: envelope(), payload: report() });
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByTestId('table-shape')).toBeTruthy();
    expect((await screen.findByTestId('quality-context')).textContent).toContain('No Data Intelligence quality report');
    expect(await screen.findByText('No statistics results in this project yet.')).toBeTruthy();
    const run = screen.getByRole('button', { name: 'Run analysis' });
    expect((run as HTMLButtonElement).disabled).toBe(true);
    // Only numeric columns are offered for descriptive statistics.
    const vars = screen.getByRole('group', { name: /Variables/ });
    expect(within(vars).queryByLabelText(/Dept/)).toBeNull();
    fireEvent.click(within(vars).getByLabelText(/Hours/));
    await waitFor(() => expect((screen.getByRole('button', { name: 'Run analysis' }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: 'Run analysis' }));
    expect(await screen.findByTestId('statistics-result')).toBeTruthy();
    expect(posted).toMatchObject({ file_id: FILE.id, table_id: 'data', analysis: 'descriptive', variables: ['Hours'] });
    expect(screen.getByTestId('result-summary').textContent).toContain('1 numeric variable(s) described');
    await waitFor(() => expect(within(screen.getByRole('list', { name: 'Statistics history' })).getByText('Descriptive statistics: Hours')).toBeTruthy());
    expect(mock.request).toHaveBeenCalledWith('GET', `${BASE}/results/${RID}`, undefined);
  });

  it('shows the empty state when no files are attached', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('No files attached')).toBeTruthy();
  });

  it('shows an error state when the columns cannot be loaded', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
      if (method === 'GET' && path.startsWith(`${BASE}/files/${FILE.id}/statistics/columns`)) return fail(422, 'unreadable_file', 'Cannot read');
      if (method === 'GET' && path.startsWith(`${BASE}/results`)) return ok([]);
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('Could not load table columns')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Run analysis' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
