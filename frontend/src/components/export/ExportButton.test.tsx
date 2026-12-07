import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { AnalysisExportRecord, AnalysisExportRequest, ExportView } from '@/api/exportTypes';
import type { Job } from '@/api/types';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { ExportButton } from './ExportButton';

const BASE = `/api/v1/projects/${PROJECT.id}`;
const EID = 'EXP-20261207-abcd1234';

function job(status: Job['status'], extra: Partial<Job> = {}): Job {
  return {
    id: 'job_e', kind: 'analysis.export', status, progress: status === 'succeeded' ? 1 : 0.4, message: 'Rendering PDF',
    project_id: PROJECT.id, created_at: 'x', started_at: 'x', finished_at: null, cancel_requested: false,
    result: status === 'succeeded' ? { export_id: EID, file_name: 'x.pdf', size_bytes: 10 } : null, error: null, ...extra,
  } as Job;
}

function record(over: Partial<AnalysisExportRecord> = {}): AnalysisExportRecord {
  return {
    id: EID, project_id: PROJECT.id, module: 'workbook_xray', module_label: 'Workbook X-Ray', source: { kind: 'xray', file_id: 'pfl_1' },
    source_label: 'X-Ray xry_1 of Schema – Åsa.xlsx', source_file_name: 'Schema – Åsa.xlsx', source_file_sha256: 'a'.repeat(64),
    source_sha256: 'b'.repeat(64), format: 'pdf', mode: 'full', view: null, settings: {}, created_at: '2026-12-07T10:00:00Z',
    status: 'completed', file_name: `${EID}.pdf`, suggested_file_name: 'WorkForge-Workbook-X-Ray-Schema-Asa.pdf',
    media_type: 'application/pdf', size_bytes: 20480, output_sha256: 'c'.repeat(64), analysis_complete: false,
    rows_exported: null, rows_total: null, warnings: 3, notes: ["Table 'Formulas': the PDF shows the first 1,500 of 9,000 rows"], ...over,
  };
}

function setup(opts: { jobStatus?: Job['status']; rec?: AnalysisExportRecord; view?: () => ExportView | null; saved?: boolean } = {}) {
  const posted: AnalysisExportRequest[] = [];
  const mb = installMockBridge((method, path, body) => {
    if (method === 'POST' && path === `${BASE}/exports`) {
      posted.push(body as AnalysisExportRequest);
      return ok(job('running'), 202);
    }
    if (method === 'GET' && path === '/api/v1/jobs/job_e') {
      const s = opts.jobStatus ?? 'succeeded';
      return ok(job(s, s === 'failed' ? { error: { code: 'unknown_view_column', message: 'Unknown column in the view: nope' } } : {}));
    }
    if (method === 'POST' && path === '/api/v1/jobs/job_e/cancel') return ok(job('cancelled'));
    if (method === 'GET' && path === `${BASE}/exports/${EID}`) return ok(opts.rec ?? record());
    return fail(404, 'not_found', path);
  });
  if (opts.saved === false) {
    (mb.bridge.files.saveAnalysisExport as ReturnType<typeof vi.fn>).mockResolvedValue({ ok: true, status: 200, data: { saved: false } });
  }
  render(
    <BackendStatusProvider>
      <ExportButton projectId={PROJECT.id} module="workbook_xray" source={{ kind: 'xray', file_id: 'pfl_1' }} getView={opts.view} />
    </BackendStatusProvider>,
  );
  return { posted, mb };
}

async function openDialog() {
  const btn = await screen.findByTestId('export-button-workbook_xray');
  await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(btn);
  return screen.getByTestId('export-dialog');
}

describe('ExportButton', () => {
  it('exports the full report, saves through the bridge and confirms with status and notes', async () => {
    const { posted, mb } = setup();
    const dialog = await openDialog();
    expect(within(dialog).queryByLabelText(/Current view/)).toBeNull(); // the page passed no view
    fireEvent.click(within(dialog).getByLabelText(/XLSX/));
    fireEvent.click(within(dialog).getByTestId('export-start'));
    const conf = await screen.findByTestId('export-confirmation');
    expect(posted).toEqual([{ module: 'workbook_xray', source: { kind: 'xray', file_id: 'pfl_1' }, mode: 'full', format: 'xlsx', view: null }]);
    expect(mb.bridge.files.saveAnalysisExport).toHaveBeenCalledWith(PROJECT.id, EID);
    expect(conf.textContent).toContain('Saved as WorkForge-export.pdf');
    expect(conf.textContent).toContain('INCOMPLETE analysis');
    expect(within(conf).getByLabelText('Rendering notes').textContent).toContain('first 1,500 of 9,000 rows');
  });

  it('sends the on-screen view, hides chart formats and reports rows of the view', async () => {
    const view: ExportView = { table: 'anomalies', filters: [{ column: 'class', op: 'eq', value: 'high' }], description: 'Class: high' };
    const { posted } = setup({ view: () => view, rec: record({ mode: 'view', view, rows_exported: 4, rows_total: 120, format: 'csv' }) });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByLabelText(/Current view/));
    expect(within(dialog).queryByLabelText(/PNG/)).toBeNull();
    expect(within(dialog).queryByLabelText(/SVG/)).toBeNull();
    fireEvent.click(within(dialog).getByLabelText(/CSV/));
    fireEvent.click(within(dialog).getByTestId('export-start'));
    const conf = await screen.findByTestId('export-confirmation');
    expect(posted[0]).toMatchObject({ mode: 'view', format: 'csv', view });
    expect(conf.textContent).toContain('Current view (filtered)');
    expect(conf.textContent).toContain('4 of 120 rows');
  });

  it('shows a failed job and records nothing', async () => {
    const { mb } = setup({ jobStatus: 'failed' });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByTestId('export-start'));
    expect(await within(dialog).findByText('Export failed')).toBeTruthy();
    expect(within(dialog).getByText(/Unknown column in the view: nope/)).toBeTruthy();
    expect(mb.bridge.files.saveAnalysisExport).not.toHaveBeenCalled();
  });

  it('lets the user cancel a running export', async () => {
    setup({ jobStatus: 'running' });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByTestId('export-start'));
    const progress = await within(dialog).findByTestId('export-progress');
    await waitFor(() => expect((within(progress).getByRole('button', { name: /Cancel/ }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(progress).getByRole('button', { name: /Cancel/ }));
    expect(await within(dialog).findByText(/Export cancelled; nothing was recorded/)).toBeTruthy();
  });

  it('offers Save as again when the Save dialog was cancelled', async () => {
    const { mb } = setup({ saved: false });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByTestId('export-start'));
    const conf = await screen.findByTestId('export-confirmation');
    expect(conf.textContent).toContain('not saved');
    fireEvent.click(within(conf).getByRole('button', { name: /Save as/ }));
    await waitFor(() => expect(mb.bridge.files.saveAnalysisExport).toHaveBeenCalledTimes(2));
  });

  it('is disabled until there is something to export', async () => {
    installMockBridge();
    render(<BackendStatusProvider><ExportButton projectId={PROJECT.id} module="statistics_lab" source={null} disabledReason="Run an analysis first" /></BackendStatusProvider>);
    const btn = await screen.findByTestId('export-button-statistics_lab');
    expect((btn as HTMLButtonElement).disabled).toBe(true);
    expect(btn.getAttribute('title')).toBe('Run an analysis first');
  });
});
