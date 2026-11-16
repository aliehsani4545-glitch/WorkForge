import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Job } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import { CORR, comparison, qualityRecord, qualityReport } from '@/test/qualityFixtures';

import { ComparisonView } from './CompareDatasets';
import { DataStudioPage } from './DataStudioPage';
import { FindingsTable } from './FindingsTable';
import { CorrelationHeatmap, Histogram } from './QualityCharts';
import { CorrelationsTab } from './QualityTabs';
import { DEFAULT_QUALITY_DRAFT, parseQualityOptions } from './qualityModel';

describe('FindingsTable', () => {
  it('renders the method text for every finding and class badges', () => {
    const findings = qualityReport().findings;
    render(<FindingsTable findings={findings} />);
    const methods = screen.getAllByTestId('finding-method').map((e) => e.textContent);
    expect(methods).toHaveLength(3);
    for (const f of findings) expect(methods).toContain(f.method);
    const classes = screen.getAllByTestId('finding-class').map((e) => e.textContent);
    expect(classes.sort()).toEqual(['confirmed', 'heuristic', 'potential problem']);
  });

  it('sorts by severity (high before medium before low)', () => {
    render(<FindingsTable findings={qualityReport().findings} />);
    const classes = screen.getAllByTestId('finding-class').map((e) => e.textContent);
    expect(classes).toEqual(['confirmed', 'potential problem', 'heuristic']);
  });
});

describe('charts', () => {
  it('histogram renders one bar per bin, including empty bins', () => {
    const bins = qualityReport().columns[0]!.histogram!;
    render(<Histogram column="Hours" bins={bins} />);
    expect(screen.getAllByTestId('histogram-bar')).toHaveLength(bins.length);
    expect(screen.getByRole('img', { name: /Histogram of Hours/ })).toBeTruthy();
  });

  it('correlation heatmap renders n x n cells with n/a for null and pair counts in titles', () => {
    render(<CorrelationHeatmap matrix={CORR} />);
    const cells = screen.getAllByTestId('corr-cell');
    expect(cells).toHaveLength(9);
    const nulls = cells.filter((c) => c.getAttribute('data-value') === 'null');
    expect(nulls).toHaveLength(5);
    for (const c of nulls) expect(c.textContent).toContain('n/a');
    expect(cells[1]!.textContent).toContain('0.42');
    expect(cells[1]!.querySelector('title')!.textContent).toContain('n = 28 pairs');
  });

  it('correlations tab toggles between Pearson and Spearman', () => {
    render(<CorrelationsTab matrices={qualityReport().correlations} />);
    const pearson = screen.getByRole('button', { name: 'Pearson' });
    const spearman = screen.getByRole('button', { name: 'Spearman' });
    expect(pearson.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(spearman);
    expect(spearman.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('img', { name: /Spearman/ })).toBeTruthy();
  });
});

describe('comparison', () => {
  it('shows the drift caveat, schema changes and the drift table', () => {
    render(<ComparisonView comparison={comparison()} />);
    expect(screen.getByTestId('drift-caveat').textContent).toContain('statistically significant difference, not proof of a data error');
    expect(screen.getByText('Bonus')).toBeTruthy();
    const table = screen.getByRole('table', { name: 'Column drift' });
    expect(within(table).getByText('ks_2samp')).toBeTruthy();
    expect(within(table).getByText('significant')).toBeTruthy();
  });
});

describe('options validation', () => {
  it('rejects non-positive thresholds and fractions outside 0..1', () => {
    expect(parseQualityOptions(DEFAULT_QUALITY_DRAFT).ok).toBe(true);
    const bad = parseQualityOptions({ ...DEFAULT_QUALITY_DRAFT, outlierThreshold: '0', missingWarn: '1.5' });
    expect(bad.ok).toBe(false);
    if (!bad.ok) {
      expect(bad.errors.outlierThreshold).toBeTruthy();
      expect(bad.errors.missingWarn).toBeTruthy();
    }
    const good = parseQualityOptions({ ...DEFAULT_QUALITY_DRAFT, outlierMethod: 'mad', outlierThreshold: '3', pearson: false });
    expect(good.ok && good.request).toEqual({
      duplicate_key_columns: [],
      outlier_method: 'mad',
      outlier_threshold: 3,
      correlation_methods: ['spearman'],
      missing_warn_fraction: 0.05,
      missing_high_fraction: 0.3,
    });
  });
});

const FILE = projectFile({ id: 'pfl_0000000000000001', name: 'staff.csv', status: 'inspected' });
const BASE = `/api/v1/projects/${PROJECT.id}`;

function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_q',
    kind: 'data.quality',
    project_id: PROJECT.id,
    status: 'queued',
    progress: null,
    message: null,
    created_at: '2026-11-15T10:00:00Z',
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
      <NavigationProvider initial="data-studio">
        <DataStudioPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('DataStudioPage', () => {
  it('shows Analyze for a not_analyzed table, runs the job, then shows the report', async () => {
    let analysed = false;
    let posted: unknown;
    const mock = installMockBridge((method, path, body) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/quality?table_id=data`)
        return analysed ? ok(qualityRecord()) : fail(404, 'not_analyzed', 'Not analysed');
      if (method === 'POST' && path === `${BASE}/files/${FILE.id}/quality`) {
        posted = body;
        return ok(job(), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_q') {
        analysed = true;
        return ok(job({ status: 'succeeded', progress: 1, result: { quality_id: 'dqr_1', file_id: FILE.id, table_id: 'data' } }));
      }
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('Not analyzed yet')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
    expect(await screen.findByTestId('quality-viewer')).toBeTruthy();
    expect(posted).toEqual({
      table_id: 'data',
      duplicate_key_columns: [],
      outlier_method: 'iqr',
      outlier_threshold: null,
      correlation_methods: ['pearson', 'spearman'],
      missing_warn_fraction: 0.05,
      missing_high_fraction: 0.3,
    });
    expect(screen.getByTestId('summary-rows').textContent).toContain('40');
    expect(screen.getByTestId('summary-duplicates').textContent).toContain('2');
    expect(screen.getAllByTestId('finding-method')).toHaveLength(3);
    await waitFor(() => expect(mock.request).toHaveBeenCalledWith('GET', '/api/v1/jobs/job_q', undefined));
    // Outliers tab carries the caveat.
    fireEvent.click(screen.getByRole('tab', { name: 'Outliers' }));
    expect(screen.getByTestId('outlier-caveat').textContent).toContain('statistical, not proof of error');
  });

  it('shows non-not_analyzed errors as errors, not as Analyze', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/files`) return ok([FILE]);
      if (method === 'GET' && path === `${BASE}/files/${FILE.id}/tables`) return ok(['data']);
      if (method === 'GET' && path.startsWith(`${BASE}/files/${FILE.id}/quality`)) return fail(404, 'table_not_found', 'gone');
      return fail(404, 'not_found', path);
    });
    renderPage();
    expect(await screen.findByText('Could not load the data quality analysis')).toBeTruthy();
    expect(screen.queryByText('Not analyzed yet')).toBeNull();
  });
});

