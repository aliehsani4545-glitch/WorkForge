import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { XRayFocusRecord, XRayFocusRequest } from '@/api/xrayTypes';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import { job } from '@/test/reviewFixtures';
import { xray } from '@/test/xrayFixtures';

import { FocusPanel, splitTargets } from './FocusPanel';

const XB = `/api/v1/projects/${PROJECT.id}/files/pfl_1/xray`;

function record(over: Partial<XRayFocusRecord> = {}): XRayFocusRecord {
  return {
    focus_id: 'xfc_0000000000000001', xray_id: 'xry_0000000000000001', file_id: 'pfl_1', created_at: '2026-12-09T10:00:00Z',
    updated_at: '2026-12-09T10:01:00Z', sha256: 'a'.repeat(64), status: 'partial', stale: false,
    request: { targets: ['Calc'], direction: 'both', unit_size: 100, list_limit: 200 }, targets_resolved: ['Calc!A1:XFC1048576'],
    units: [{
      unit_id: '0:0', target: 'Calc!A1:XFC1048576', sheet: 'Calc', area: 'Calc!A1:B10', formula_cells: 100, approximate_cells: 0,
      missing_cache_cells: 3, depends_on_unknown_cells: 2, depends_on_unknown_examples: ['Calc!B1'], depends_on_unknown_with_cache: 1, upstream_formulas: 5,
      upstream_by_sheet: { Input: 5 }, upstream_missing_cache: 1, upstream_dynamic_examples: [], downstream_formulas: 7,
      downstream_by_sheet: { Out: 7 }, downstream_examples: ['Out!A1'],
      inputs: { formula_cells: 4, constant_cells: 10, empty_cells: 6, ranges_read: 2 }, seconds: 0.01,
    }],
    pending_units: ['0:1'],
    coverage: {
      target_formula_cells: 150, analysed: 100, approximate: 0, not_analysed: 50, units_total: 2, units_done: 1, fraction_analysed: 0.666667,
      workbook_formula_cells: 400, outside_targets: 250, explanation: '150 distinct formula cells in the targets.',
    },
    workbook_depends_on_unknown: 12, workbook_depends_on_unknown_with_cache: 3, method: 'Answered from the stored dependency index.',
    ...over,
  };
}

describe('FocusPanel', () => {
  it('splits ranges on new lines and semicolons', () => {
    expect(splitTargets(' Calc!A1:B2 \n\nOut!A:A; Data ')).toEqual(['Calc!A1:B2', 'Out!A:A', 'Data']);
  });

  it('shows analysed, approximate and not-analysed cells apart and resumes a partial run with its own request', async () => {
    const started: XRayFocusRequest[] = [];
    let stored = [record()];
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === `${XB}/focus`) return ok(stored);
      if (method === 'POST' && path === `${XB}/focus`) {
        started.push(body as XRayFocusRequest);
        return ok(job({ id: 'job_f', kind: 'workbook.xray.focus', status: 'queued' }), 202);
      }
      if (method === 'GET' && path === '/api/v1/jobs/job_f') {
        stored = [record({ status: 'complete', pending_units: [], coverage: { ...record().coverage, analysed: 150, not_analysed: 0, units_done: 2, fraction_analysed: 1 } })];
        return ok(job({ id: 'job_f', kind: 'workbook.xray.focus', status: 'succeeded', result: { focus_id: 'xfc_0000000000000001' } }));
      }
      return fail(404, 'not_found', path);
    });
    render(<FocusPanel projectId={PROJECT.id} fileId="pfl_1" xray={xray()} />);
    const result = await screen.findByTestId('focus-result');
    const cov = within(result).getByTestId('focus-coverage').textContent ?? '';
    expect(cov).toContain('100 analysed');
    expect(cov).toContain('0 approximate');
    expect(cov).toContain('50 not analysed');
    expect(result.textContent).toContain('12 formula cells depend on a formula without a cached value');
    fireEvent.click(within(result).getByRole('button', { name: /Resume \(1 units left\)/ }));
    await waitFor(() => expect(started).toEqual([record().request]));
    await waitFor(() => expect(screen.getByTestId('focus-result').textContent).toContain('complete'));
    expect(screen.queryByRole('button', { name: /Resume/ })).toBeNull();
  });

  it('marks results of an older X-Ray as stale and offers no resume; shows a refused run', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === `${XB}/focus`) return ok([record({ stale: true })]);
      if (method === 'POST' && path === `${XB}/focus`) return fail(422, 'invalid_target', "Not a sheet or range of this workbook: 'Nope'");
      return fail(404, 'not_found', path);
    });
    render(<FocusPanel projectId={PROJECT.id} fileId="pfl_1" xray={xray()} />);
    const result = await screen.findByTestId('focus-result');
    expect(result.textContent).toContain('older X-Ray');
    expect(within(result).queryByRole('button', { name: /Resume/ })).toBeNull();
    fireEvent.change(screen.getByLabelText(/Ranges/), { target: { value: 'Nope' } });
    fireEvent.click(screen.getByRole('button', { name: /Analyse 1 target/ }));
    expect((await screen.findByRole('alert')).textContent).toContain('Not a sheet or range');
  });
});
