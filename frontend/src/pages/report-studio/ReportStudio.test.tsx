import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { ReportDefinition, ReportDefinitionUpdate, ResolvedReport } from '@/api/reportsTypes';
import type { AnalysisResultSummary } from '@/api/resultsTypes';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { draftProblems, moveSection, newSection } from './reportModel';
import { ReportPreview } from './ReportPreview';
import { ReportStudioPage } from './ReportStudioPage';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const RPT = 'rpt_0123456789abcdef';
const RES = 'RES-20261201-0123456789ab';
const GONE = 'RES-20261201-0000000000ff';
const T = '2026-12-01T10:00:00Z';

const RESULT: AnalysisResultSummary = {
  id: RES, module: 'statistics', kind: 'descriptive', title: 'Descriptive statistics of Hours', status: 'completed', quality: null,
  created_at: T, input_fingerprint: 'a'.repeat(64), metric_count: 2, finding_count: 2,
};
const RENDERED: AnalysisResultSummary = { ...RESULT, id: 'RES-20261201-00000000000b', module: 'report', title: 'Report: old' };

function definition(over: Partial<ReportDefinition> = {}): ReportDefinition {
  return { id: RPT, project_id: PROJECT.id, version: 1, created_at: T, updated_at: T, title: 'Untitled report', description: '', audience: '', sections: [], ...over };
}

const PROV = { engine: 'statistics', engine_version: '1.0', deterministic: true, seed: 7, input_fingerprint: 'f'.repeat(64), parameters: {}, parameters_text: '{}', inputs: [] };

function preview(): ResolvedReport {
  return {
    schema_version: 'workforge.report/1', engine_version: '1.0.0', generated_at: T, project_id: PROJECT.id, project_name: PROJECT.name,
    report: { id: RPT, title: 'Workload Q4', description: '<b>not html</b>', audience: 'Board', version: 2, created_at: T, updated_at: T },
    included_result_ids: [RES, GONE], missing_result_ids: [GONE], metric_table: [], metric_table_omitted: 0, notes: [],
    sections: [
      {
        type: 'result', id: 's1', heading: 'Hours', result_id: RES, missing: false, missing_reason: null, include_metrics: true, include_findings: true, include_provenance: true,
        result: { id: RES, module: 'statistics', kind: 'descriptive', title: 'Descriptive statistics of Hours', status: 'completed', status_explanation: null, quality: null, summary: null, created_at: T },
        metrics: [
          { key: 'Hours.mean', label: 'Mean of Hours', value: 30, display: '30', computable: true, not_computable_reason: null, unit: 'h', basis: 'calculated', direction: 'neutral', group: null, note: null },
          { key: 'Hours.skew', label: 'Skewness', value: null, display: 'not computable', computable: false, not_computable_reason: 'Fewer than 3 values', unit: null, basis: 'calculated', direction: 'neutral', group: null, note: null },
        ],
        metrics_omitted: 0,
        finding_groups: [
          { finding_class: 'fact', label: 'Facts', description: 'Directly observed.', omitted: 0, findings: [{ id: 'F1', finding_class: 'fact', severity: 'info', statement: 'Hours has 8 values', evidence: [] }] },
          { finding_class: 'unverified', label: 'Unverified statements', description: 'Not verified.', omitted: 0, findings: [{ id: 'F2', finding_class: 'unverified', severity: 'info', statement: '<script>alert(1)</script>', evidence: [] }] },
        ],
        provenance: PROV,
      },
      { type: 'result', id: 's2', heading: `Missing result ${GONE}`, result_id: GONE, missing: true, missing_reason: 'Not in the results index.', result: null, include_metrics: true, include_findings: true, include_provenance: true, metrics: [], metrics_omitted: 0, finding_groups: [], provenance: null },
      { type: 'methodology', id: 's3', heading: 'Methodology', entries: [{ result_id: RES, title: 'Descriptive statistics of Hours', module: 'statistics', kind: 'descriptive', created_at: T, status: 'completed', quality: null, provenance: PROV }], missing_result_ids: [GONE], notes: [] },
    ],
  };
}

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="report-studio">
        <ReportStudioPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('report model', () => {
  it('moves sections and reports problems before saving', () => {
    const a = newSection('text');
    const b = newSection('methodology');
    expect(moveSection([a, b], 0, 1)).toEqual([b, a]);
    expect(moveSection([a, b], 0, -1)).toEqual([a, b]);
    expect(draftProblems({ title: ' ', description: '', audience: '', sections: [newSection('result'), newSection('results_table')] })).toEqual([
      'The report needs a title.',
      'Section 1: choose a result.',
      'Section 2: choose at least one result.',
    ]);
  });
});

describe('ReportPreview', () => {
  it('groups findings by class, shows unit and basis, not computable reasons and missing results, as plain text', () => {
    const { container } = render(<ReportPreview report={preview()} />);
    expect((screen.getByRole('region', { name: 'Facts findings' })).textContent).toContain('Hours has 8 values');
    const unverified = screen.getByRole('region', { name: 'Unverified statements findings' });
    expect((unverified).textContent).toContain('<script>alert(1)</script>');
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getByText('<b>not html</b>')).toBeTruthy();
    const metrics = screen.getByRole('table', { name: `Metrics of ${RES}` });
    expect((within(metrics).getAllByRole('row')[1]).textContent).toContain('Mean of Hours30hcalculated');
    expect((within(metrics).getAllByRole('row')[2]).textContent).toContain('not computable: Fewer than 3 values');
    expect(within(metrics).queryByText('0')).toBeNull();
    expect(screen.getAllByTestId('missing-result')).toHaveLength(2);
  });
});

describe('ReportStudioPage', () => {
  it('shows the empty state when the project has no reports', async () => {
    installMockBridge((method, path) => {
      if (path.startsWith('/api/v1/projects?')) return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/reports`) return ok([]);
      return fail(404, 'not_found', 'nope');
    });
    renderPage();
    expect(await screen.findByText('No reports yet')).toBeTruthy();
  });

  it('shows an error state when reports cannot be loaded', async () => {
    installMockBridge((method, path) => {
      if (path.startsWith('/api/v1/projects?')) return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/reports`) return fail(500, 'internal_error', 'disk full');
      return fail(404, 'not_found', 'nope');
    });
    renderPage();
    expect(await screen.findByText('disk full')).toBeTruthy();
  });

  it('creates a report, adds a result section from the results index, saves, previews and saves as HTML', async () => {
    let current = definition();
    let saved: ReportDefinitionUpdate | null = null;
    const mock = installMockBridge((method, path, body) => {
      if (path.startsWith('/api/v1/projects?')) return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/reports`) return ok(saved ? [{ id: RPT, title: current.title, audience: '', section_count: current.sections.length, version: current.version, created_at: T, updated_at: T }] : []);
      if (method === 'POST' && path === `${BASE}/reports`) return ok(current, 201);
      if (method === 'GET' && path === `${BASE}/reports/${RPT}`) return ok(current);
      if (method === 'PUT' && path === `${BASE}/reports/${RPT}`) {
        saved = body as ReportDefinitionUpdate;
        current = definition({ ...saved, version: 2, sections: saved.sections.map((s, i) => ({ ...s, id: `sec_${i}` })) });
        return ok(current);
      }
      if (method === 'GET' && path === `${BASE}/reports/${RPT}/preview`) return ok(saved ? preview() : { ...preview(), sections: [], included_result_ids: [], missing_result_ids: [] });
      if (method === 'GET' && path.startsWith(`${BASE}/results`)) return ok([RENDERED, RESULT]);
      return fail(404, 'not_found', `unhandled ${method} ${path}`);
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'New report' }));
    const editor = await screen.findByTestId('report-editor');
    fireEvent.change(within(editor).getByLabelText('Title'), { target: { value: 'Workload Q4' } });
    fireEvent.click(within(screen.getByRole('group', { name: 'Add section' })).getByRole('button', { name: 'Result' }));
    const select = (await screen.findByLabelText('Section 1 result')) as HTMLSelectElement;
    const options = Array.from(select.options).map((o) => o.value);
    expect(options).toContain(RES);
    expect(options).not.toContain(RENDERED.id); // rendered reports are not offered as inputs
    // Save is blocked until the result is chosen; files are rendered from the saved report only.
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Save as HTML' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(select, { target: { value: RES } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved!.expected_version).toBe(1);
    expect(saved!.sections).toEqual([{ type: 'result', heading: null, result_id: RES, include_metrics: true, include_findings: true, include_provenance: true }]);
    expect(await screen.findByRole('region', { name: 'Facts findings' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Save as HTML' }));
    await waitFor(() => expect(mock.bridge.files.saveReport).toHaveBeenCalledWith(PROJECT.id, RPT, 'html'));
    expect((await screen.findByRole('status')).textContent).toContain('Saved r.pdf');
  });

  it('shows a conflict when the report was changed elsewhere', async () => {
    installMockBridge((method, path) => {
      if (path.startsWith('/api/v1/projects?')) return ok([PROJECT]);
      if (method === 'GET' && path === `${BASE}/reports`) return ok([{ id: RPT, title: 'Old', audience: '', section_count: 0, version: 1, created_at: T, updated_at: T }]);
      if (method === 'GET' && path === `${BASE}/reports/${RPT}`) return ok(definition({ title: 'Old' }));
      if (method === 'PUT') return fail(409, 'report_conflict', 'The report was changed elsewhere; reload it');
      if (path.endsWith('/preview')) return ok({ ...preview(), sections: [] });
      if (path.startsWith(`${BASE}/results`)) return ok([]);
      return fail(404, 'not_found', 'nope');
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Old/ }));
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'New' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('The report was changed elsewhere')).toBeTruthy();
  });
});
