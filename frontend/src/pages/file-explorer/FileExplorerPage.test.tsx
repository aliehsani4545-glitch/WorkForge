import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { FileGrant, HttpMethod } from '@shared/contracts/bridge';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { Job, ProjectFile } from '@/api/types';
import { NavigationProvider } from '@/app/navigation';
import { PROJECT, csvInspection, projectFile, record, xlsxInspection } from '@/test/fileFixtures';
import { fail, installMockBridge, ok, type RouteHandler } from '@/test/mockBridge';

import { FileExplorerPage } from './FileExplorerPage';
import { HONESTY_TEXT } from './inspectionModel';
import { LAST_PROJECT_KEY } from './ProjectPicker';

const FILES = `/api/v1/projects/${PROJECT.id}/files`;

function renderPage() {
  return render(
    <BackendStatusProvider>
      <NavigationProvider initial="file-explorer">
        <FileExplorerPage />
      </NavigationProvider>
    </BackendStatusProvider>,
  );
}

function routes(extra: RouteHandler, files: () => ProjectFile[] = () => [projectFile()]): RouteHandler {
  return (method, path, body) => {
    if (method === 'GET' && path === '/api/v1/projects?include_archived=false') return ok([PROJECT]);
    if (method === 'GET' && path === FILES) return ok(files());
    return extra(method, path, body);
  };
}

function job(over: Partial<Job> = {}): Job {
  return {
    id: 'job_1',
    kind: 'file.inspect',
    project_id: PROJECT.id,
    status: 'queued',
    progress: null,
    message: null,
    created_at: '2026-11-02T10:00:00Z',
    started_at: null,
    finished_at: null,
    cancel_requested: false,
    result: null,
    error: null,
    ...over,
  };
}

function calls(mock: ReturnType<typeof installMockBridge>, method: HttpMethod, path: string) {
  return mock.request.mock.calls.filter(([m, p]) => m === method && p === path);
}

describe('FileExplorerPage', () => {
  it('shows an empty state linking to Projects when there are no projects', async () => {
    installMockBridge((m, p) => (m === 'GET' && p === '/api/v1/projects?include_archived=false' ? ok([]) : fail(404, 'not_found', 'x')));
    renderPage();
    expect(await screen.findByText('No active projects')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Go to Projects' })).toBeTruthy();
  });

  it('shows "Not inspected yet" with an Inspect button and starts a job from it', async () => {
    let started = false;
    const mock = installMockBridge(
      routes((method, path) => {
        if (method === 'GET' && path === `${FILES}/pfl_0000000000000001/inspection`) return fail(404, 'not_inspected', 'No inspection yet');
        if (method === 'POST' && path === `${FILES}/pfl_0000000000000001/inspect`) {
          started = true;
          return ok(job({ status: 'running', progress: 0.5, message: 'Reading' }), 202);
        }
        if (method === 'GET' && path === '/api/v1/jobs/job_1') return ok(job({ status: 'running', progress: 0.5, message: 'Reading' }));
        return fail(404, 'not_found', 'x');
      }),
    );
    renderPage();
    fireEvent.click(await screen.findByText('data.csv'));
    expect(await screen.findByText('Not inspected yet')).toBeTruthy();
    const viewerInspect = screen.getAllByRole('button').find((b) => b.textContent === 'Inspect' && !b.getAttribute('aria-label'));
    expect(viewerInspect).toBeTruthy();
    fireEvent.click(viewerInspect!);
    await waitFor(() => expect(started).toBe(true));
    expect(calls(mock, 'POST', `${FILES}/pfl_0000000000000001/inspect`)).toHaveLength(1);
    expect(await screen.findByTestId('job-progress-pfl_0000000000000001')).toBeTruthy();
  });

  describe('inspection job lifecycle', () => {
    const FID = 'pfl_0000000000000001';

    function lifecycle(jobAfterPoll: Job, onPoll?: () => void) {
      let inspected = false;
      const mock = installMockBridge(
        routes(
          (method, path) => {
            if (method === 'POST' && path === `${FILES}/${FID}/inspect`) return ok(job({ status: 'queued' }), 202);
            if (method === 'GET' && path === '/api/v1/jobs/job_1') {
              onPoll?.();
              if (jobAfterPoll.status === 'succeeded') inspected = true;
              return ok(jobAfterPoll);
            }
            if (method === 'POST' && path === '/api/v1/jobs/job_1/cancel') return ok(job({ status: 'cancelled', cancel_requested: true }));
            if (method === 'GET' && path === `${FILES}/${FID}/inspection`) {
              return inspected ? ok(record(csvInspection())) : fail(404, 'not_inspected', 'No inspection yet');
            }
            return fail(404, 'not_found', 'x');
          },
          () => [
            inspected
              ? projectFile({ status: 'inspected', latest_inspection_id: 'ins_0000000000000001', last_inspected_at: '2026-11-02T10:00:00Z' })
              : projectFile(),
          ],
        ),
      );
      return mock;
    }

    it('on success refreshes the list and shows the new inspection', async () => {
      lifecycle(job({ status: 'succeeded', progress: 1, result: { inspection_id: 'ins_0000000000000001', file_id: FID } }));
      renderPage();
      fireEvent.click(await screen.findByText('data.csv'));
      expect(await screen.findByText('Not inspected yet')).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Inspect data.csv' }));
      expect(await screen.findByTestId('inspection-viewer')).toBeTruthy();
      expect(await screen.findByRole('button', { name: 'Re-inspect data.csv' })).toBeTruthy();
      expect(screen.queryByTestId(`job-progress-${FID}`)).toBeNull();
      expect(screen.getByText('inspected')).toBeTruthy();
    });

    it('on failure shows the job error code and message and offers Inspect again', async () => {
      lifecycle(job({ status: 'failed', error: { code: 'unsupported_format', message: 'Cannot read this file' } }));
      renderPage();
      fireEvent.click(await screen.findByRole('button', { name: 'Inspect data.csv' }));
      expect(await screen.findByText('unsupported_format')).toBeTruthy();
      expect(screen.getByText('Cannot read this file')).toBeTruthy();
      expect(screen.getByText('Inspection failed')).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Inspect data.csv' })).toBeTruthy();
      expect(screen.queryByTestId(`job-progress-${FID}`)).toBeNull();
    });

    it('Cancel posts to /jobs/{id}/cancel', async () => {
      const mock = lifecycle(job({ status: 'running', progress: 0.25, message: 'Profiling' }));
      renderPage();
      fireEvent.click(await screen.findByRole('button', { name: 'Inspect data.csv' }));
      expect(await screen.findByText(/Profiling/)).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(calls(mock, 'POST', '/api/v1/jobs/job_1/cancel')).toHaveLength(1));
      expect(await screen.findByText('Inspection cancelled')).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Inspect data.csv' })).toBeTruthy();
    });
  });

  it('treats a generic 404 on the inspection as an error, not as "not inspected"', async () => {
    installMockBridge(routes(() => fail(404, 'not_found', 'Route missing')));
    renderPage();
    fireEvent.click(await screen.findByText('data.csv'));
    expect(await screen.findByText('Could not load the inspection')).toBeTruthy();
    expect(screen.queryByText('Not inspected yet')).toBeNull();
  });

  it('renders the inspection with honesty banners for an Excel record', async () => {
    const file = projectFile({ name: 'book.xlsx', extension: '.xlsx', status: 'inspected', latest_inspection_id: 'ins_0000000000000001' });
    installMockBridge(
      routes(
        (method, path) => {
          if (method === 'GET' && path === `${FILES}/${file.id}/inspection`) {
            const ins = xlsxInspection({}, { has_macros: true, formulas_without_cached_value: 3 });
            ins.tables[0]!.value_source = 'excel_cached';
            return ok(record(ins, { changed_since_previous: true }));
          }
          return fail(404, 'not_found', 'x');
        },
        () => [file],
      ),
    );
    renderPage();
    fireEvent.click(await screen.findByText('book.xlsx'));
    expect(await screen.findByTestId('inspection-viewer')).toBeTruthy();
    expect(screen.getByText(HONESTY_TEXT.excelCached)).toBeTruthy();
    expect(screen.getByText(HONESTY_TEXT.macros)).toBeTruthy();
    expect(screen.getByTestId('banner-missing-cached').textContent).toContain('3 formula cells');
    expect(screen.getByText('changed since previous inspection')).toBeTruthy();
    expect(screen.getByText('veryHidden')).toBeTruthy();
  });

  it('shows no Excel banners for a CSV record', async () => {
    const file = projectFile({ status: 'inspected', latest_inspection_id: 'ins_0000000000000001' });
    installMockBridge(
      routes(
        (method, path) => (method === 'GET' && path === `${FILES}/${file.id}/inspection` ? ok(record(csvInspection())) : fail(404, 'not_found', 'x')),
        () => [file],
      ),
    );
    renderPage();
    fireEvent.click(await screen.findByText('data.csv'));
    expect(await screen.findByTestId('inspection-viewer')).toBeTruthy();
    expect(screen.queryByTestId('banner-excel-cached')).toBeNull();
    expect(screen.queryByTestId('banner-macros')).toBeNull();
    expect(screen.queryByTestId('banner-missing-cached')).toBeNull();
    expect(screen.queryByText('changed since previous inspection')).toBeNull();
  });

  it('attach flow: files.pick then POST attach for each grant, with per-file errors', async () => {
    const grants: FileGrant[] = [
      { grant_id: 'grt_a', name: 'a.csv', extension: '.csv', size_bytes: 1, created_at: '2026-11-02T10:00:00Z' },
      { grant_id: 'grt_b', name: 'b.xlsx', extension: '.xlsx', size_bytes: 2, created_at: '2026-11-02T10:00:00Z' },
    ];
    const mock = installMockBridge(
      routes(
        (method, path, body) => {
          if (method === 'POST' && path === FILES) {
            const id = (body as { grant_id: string }).grant_id;
            if (id === 'grt_b') return fail(409, 'already_attached', 'File already attached');
            return ok(projectFile({ id: 'pfl_new', grant_id: id, name: 'a.csv' }), 201);
          }
          return fail(404, 'not_found', 'x');
        },
        () => [],
      ),
      undefined,
      () => ok(grants),
    );
    renderPage();
    expect(await screen.findByText('No files attached')).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: 'Add files' })[0]!);
    await waitFor(() => expect(calls(mock, 'POST', FILES)).toHaveLength(2));
    expect(mock.pick).toHaveBeenCalledWith({ kind: 'data', multiple: true });
    expect(calls(mock, 'POST', FILES).map((c) => c[2])).toEqual([{ grant_id: 'grt_a' }, { grant_id: 'grt_b' }]);
    const results = await screen.findByTestId('attach-results');
    expect(results.textContent).toContain('Attached 1 of 2 selected files');
    expect(results.textContent).toContain('already_attached');
    expect(results.textContent).toContain('HTTP 409');
    // List refetched after a successful attach.
    await waitFor(() => expect(calls(mock, 'GET', FILES).length).toBeGreaterThanOrEqual(2));
  });

  it('does nothing when the file dialog is cancelled', async () => {
    const mock = installMockBridge(routes(() => fail(404, 'not_found', 'x'), () => []), undefined, () => ok([]));
    renderPage();
    expect(await screen.findByText('No files attached')).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: 'Add files' })[0]!);
    await waitFor(() => expect(mock.pick).toHaveBeenCalled());
    expect(calls(mock, 'POST', FILES)).toHaveLength(0);
    expect(screen.queryByTestId('attach-results')).toBeNull();
  });

  it('remembers the selected project and ignores a stale stored id', async () => {
    window.localStorage.setItem(LAST_PROJECT_KEY, 'prj_gone');
    const other = { ...PROJECT, id: 'prj_0000000000000002', name: 'Other' };
    const mock = installMockBridge((m, p) => {
      if (m === 'GET' && p === '/api/v1/projects?include_archived=false') return ok([PROJECT, other]);
      if (m === 'GET' && p.endsWith('/files')) return ok([]);
      return fail(404, 'not_found', 'x');
    });
    renderPage();
    const select = (await screen.findByLabelText('Project')) as HTMLSelectElement;
    expect(select.value).toBe(PROJECT.id);
    fireEvent.change(select, { target: { value: other.id } });
    expect(window.localStorage.getItem(LAST_PROJECT_KEY)).toBe(other.id);
    await waitFor(() => expect(calls(mock, 'GET', `/api/v1/projects/${other.id}/files`)).toHaveLength(1));
  });
});
