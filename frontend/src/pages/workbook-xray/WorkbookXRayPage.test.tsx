import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { Job, ProjectFile } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { BackendStatusProvider } from '@/api/backendStatus';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok, type RouteHandler } from '@/test/mockBridge';
import { formulaDiff, xrayRecord } from '@/test/xrayFixtures';

import { WorkbookXRayPage } from './WorkbookXRayPage';
import { XRAY_HONESTY_TEXT } from './xrayModel';

const FILES = `/api/v1/projects/${PROJECT.id}/files`;
const BOOK = projectFile({ id: 'pfl_0000000000000001', name: 'book.xlsx', extension: '.xlsx', status: 'inspected' });
const BOOK2 = projectFile({ id: 'pfl_0000000000000002', name: 'book_v2.xlsm', extension: '.xlsm', status: 'inspected' });
const CSV = projectFile({ id: 'pfl_0000000000000003', name: 'data.csv', extension: '.csv' });

function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_1',
    kind: 'xray.analyze',
    project_id: PROJECT.id,
    status: 'queued',
    progress: null,
    message: null,
    created_at: '2026-11-10T10:00:00Z',
    started_at: null,
    finished_at: null,
    cancel_requested: false,
    result: null,
    error: null,
    ...over,
  };
}

function routes(extra: RouteHandler, files: ProjectFile[] = [BOOK, BOOK2, CSV]): RouteHandler {
  return (method, path, body) => {
    if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
    if (method === 'GET' && path === FILES) return ok(files);
    return extra(method, path, body);
  };
}

async function fileRow(name: string) {
  const table = await screen.findByRole('table', { name: 'Project files for X-Ray' });
  return within(table).getByText(name);
}

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="workbook-xray">
        <WorkbookXRayPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

describe('WorkbookXRayPage', () => {
  it('lists non-workbook files as disabled with a reason', async () => {
    installMockBridge(routes(() => fail(404, 'not_found', 'x')));
    renderPage();
    expect(await fileRow('data.csv')).toBeTruthy();
    expect(screen.getByText(/X-Ray analyses Excel workbooks \(\.xlsx, \.xlsm\) only/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Analyze data.csv' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Analyze book.xlsx' })).toBeTruthy();
  });

  it('shows "Not analyzed yet", runs an analysis job with options, then shows results with the honesty banner', async () => {
    let analysed = false;
    let postedBody: unknown;
    const mock = installMockBridge(
      routes((method, path, body) => {
        if (method === 'GET' && path === `${FILES}/${BOOK.id}/xray`) return analysed ? ok(xrayRecord()) : fail(404, 'not_analyzed', 'Not analysed yet');
        if (method === 'POST' && path === `${FILES}/${BOOK.id}/xray`) {
          postedBody = body;
          return ok(job(), 202);
        }
        if (method === 'GET' && path === '/api/v1/jobs/job_1') {
          analysed = true;
          return ok(job({ status: 'succeeded', progress: 1, result: { xray_id: 'xry_0000000000000001', file_id: BOOK.id } }));
        }
        return fail(404, 'not_found', path);
      }),
    );
    renderPage();
    fireEvent.click(await fileRow('book.xlsx'));
    expect(await screen.findByText('Not analyzed yet')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Analysis options' }));
    fireEvent.change(screen.getByLabelText('Minimum matching neighbours'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Analysis mode'), { target: { value: 'fast' } });
    fireEvent.change(screen.getByLabelText('Priority ranges (one per line)'), { target: { value: 'Data!A1:C9\n' } });
    const viewerAnalyze = screen.getAllByRole('button').find((b) => b.textContent === 'Analyze' && !b.getAttribute('aria-label'));
    fireEvent.click(viewerAnalyze!);

    expect(await screen.findByTestId('xray-viewer')).toBeTruthy();
    expect(postedBody).toEqual({ min_neighbors: 3, max_formulas: 100000, mode: 'fast', priority_ranges: ['Data!A1:C9'] });
    expect(mock.request.mock.calls.filter(([m, p]) => m === 'POST' && p === `${FILES}/${BOOK.id}/xray`)).toHaveLength(1);
    expect(screen.getByText(XRAY_HONESTY_TEXT)).toBeTruthy();
    expect(screen.getByTestId('count-formulas').textContent).toContain('7');
    expect(screen.getByTestId('sheet-graph')).toBeTruthy();
    expect(within(screen.getByTestId('inconsistencies-table')).getByText('Potential problem')).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Re-analyze book.xlsx' })).toBeTruthy();
  });

  it('blocks analysis while options are invalid', async () => {
    installMockBridge(routes((m, p) => (m === 'GET' && p === `${FILES}/${BOOK.id}/xray` ? fail(404, 'not_analyzed', 'x') : fail(404, 'not_found', p))));
    renderPage();
    await fileRow('book.xlsx');
    fireEvent.click(screen.getByRole('button', { name: 'Analysis options' }));
    fireEvent.change(screen.getByLabelText('Minimum matching neighbours'), { target: { value: '0' } });
    expect((screen.getByRole('button', { name: 'Analyze book.xlsx' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the failed job error and cancel works', async () => {
    const mock = installMockBridge(
      routes((method, path) => {
        if (method === 'GET' && path === `${FILES}/${BOOK.id}/xray`) return fail(404, 'not_analyzed', 'x');
        if (method === 'POST' && path === `${FILES}/${BOOK.id}/xray`) return ok(job({ status: 'running', progress: 0.3, message: 'Parsing formulas' }), 202);
        if (method === 'GET' && path === '/api/v1/jobs/job_1') return ok(job({ status: 'running', progress: 0.3, message: 'Parsing formulas' }));
        if (method === 'POST' && path === '/api/v1/jobs/job_1/cancel') return ok(job({ status: 'cancelled', cancel_requested: true }));
        return fail(404, 'not_found', path);
      }),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze book.xlsx' }));
    expect(await screen.findByTestId(`xray-progress-${BOOK.id}`)).toBeTruthy();
    expect((await screen.findAllByText(/Parsing formulas/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(mock.request.mock.calls.filter(([m, p]) => m === 'POST' && p === '/api/v1/jobs/job_1/cancel')).toHaveLength(1));
    expect(await screen.findByText('Analysis cancelled')).toBeTruthy();
  });

  it('treats a generic 404 as an error, not as "not analyzed"', async () => {
    installMockBridge(routes(() => fail(404, 'not_found', 'Route missing')));
    renderPage();
    fireEvent.click(await fileRow('book.xlsx'));
    expect(await screen.findByText('Could not load the X-Ray analysis')).toBeTruthy();
    expect(screen.queryByText('Not analyzed yet')).toBeNull();
  });

  it('compares two workbooks via a diff job and renders the changes', async () => {
    let posted: unknown;
    installMockBridge(
      routes((method, path, body) => {
        if (method === 'POST' && path === `/api/v1/projects/${PROJECT.id}/xray/diff`) {
          posted = body;
          return ok(job({ id: 'job_d', kind: 'xray.diff' }), 202);
        }
        if (method === 'GET' && path === '/api/v1/jobs/job_d') return ok(job({ id: 'job_d', status: 'succeeded', progress: 1, result: formulaDiff() }));
        return fail(404, 'not_found', path);
      }),
    );
    renderPage();
    const compare = await screen.findByRole('button', { name: 'Compare' });
    fireEvent.change(screen.getByLabelText('Left (older)'), { target: { value: BOOK.id } });
    fireEvent.change(screen.getByLabelText('Right (newer)'), { target: { value: BOOK2.id } });
    await waitFor(() => expect((compare as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(compare);
    const view = await screen.findByTestId('diff-view');
    expect(posted).toEqual({ left_file_id: BOOK.id, right_file_id: BOOK2.id });
    expect(within(view).getByText('book_v1.xlsx')).toBeTruthy();
    expect(within(screen.getByTestId('diff-changes')).getAllByRole('row')).toHaveLength(4);
  });

  it('explains that two workbooks are needed to compare', async () => {
    installMockBridge(routes(() => fail(404, 'not_found', 'x'), [BOOK, CSV]));
    renderPage();
    expect(await screen.findByText('Two workbooks needed')).toBeTruthy();
  });
});
