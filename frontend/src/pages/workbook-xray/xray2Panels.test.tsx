import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { FormulaInconsistency, WorkbookXRay } from '@/api/types';
import type { XRayException, XRayExceptionCreate, XRayGraphQuery } from '@/api/xrayTypes';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import { projectFile } from '@/test/fileFixtures';
import { inconsistency, xray, xrayRecord } from '@/test/xrayFixtures';

import { AnomaliesPanel } from './AnomaliesPanel';
import { DEFAULT_ANOMALY_VIEW, type AnomalyViewState } from './anomalyModel';
import { AnalysisInfoPanel, ArchitecturePanel, ValueStatesPanel } from './CoveragePanels';
import { DependencyExplorer } from './DependencyExplorer';
import { XRayViewer } from './XRayViewer';

const XB = `/api/v1/projects/${PROJECT.id}/files/pfl_1/xray`;

function finding(cell: string, over: Partial<FormulaInconsistency> = {}): FormulaInconsistency {
  return inconsistency({
    cell, finding_key: `${cell.toLowerCase()}`.padEnd(24, 'a'), kind: 'formula_differs', anomaly_class: 'high', difference: 'different operator',
    class_reason: 'The formula uses a different operator than its run.', signals: ['operator'], position: 'interior', ...over,
  });
}

function x2(over: Partial<WorkbookXRay> = {}): WorkbookXRay {
  return xray({
    inconsistencies: [finding('C5'), finding('C9', { anomaly_class: 'likely_intentional', difference: 'summary formula', class_reason: 'A totals formula at the end of its run.' })],
    run_breaks: [finding('C7', { kind: 'empty_in_formula_run', anomaly_class: 'medium', formula: '', difference: 'empty cell' })],
    ...over,
  });
}

function exception(key: string, over: Partial<XRayException> = {}): XRayException {
  return {
    id: 'xex_1', file_id: 'pfl_1', finding_key: key, sheet: 'Data', cell: 'C9', direction: 'column', kind: 'formula_differs', normalized: 'x',
    expected_normalized: 'y', anomaly_class: 'likely_intentional', note: 'totals row', created_at: '2026-12-07T10:00:00Z', status: 'matched', ...over,
  };
}

function Harness({ x, onView }: { x: WorkbookXRay; onView?: (v: AnomalyViewState) => void }) {
  const [view, setView] = useState(DEFAULT_ANOMALY_VIEW);
  return (
    <BackendStatusProvider>
      <AnomaliesPanel projectId={PROJECT.id} fileId="pfl_1" xray={x} minNeighbors={2} view={view} onViewChange={(v) => { setView(v); onView?.(v); }} />
    </BackendStatusProvider>
  );
}

describe('AnomaliesPanel', () => {
  it('lists every finding with its class, filters by class and explains why a finding got its class', async () => {
    installMockBridge((method, path) => (method === 'GET' && path === `${XB}/exceptions` ? ok([]) : fail(404, 'not_found', path)));
    render(<Harness x={x2()} />);
    const panel = await screen.findByTestId('anomalies-panel');
    expect(within(panel).getByTestId('anomalies-count').textContent).toBe('3 of 3 findings shown');
    expect(within(panel).getByTestId('class-filter-high').textContent).toContain('1');
    fireEvent.click(within(panel).getByTestId('class-filter-likely_intentional'));
    expect(within(panel).getByTestId('anomalies-count').textContent).toBe('1 of 3 findings shown');
    fireEvent.click(within(panel).getByRole('button', { name: 'Why' }));
    expect(screen.getByTestId('finding-details').textContent).toContain('A totals formula at the end of its run.');
  });

  it('approves the selected findings as intentional with a note and marks them, without hiding them', async () => {
    const posted: XRayExceptionCreate[] = [];
    let stored: XRayException[] = [];
    installMockBridge((method, path, body) => {
      if (method === 'GET' && path === `${XB}/exceptions`) return ok(stored);
      if (method === 'POST' && path === `${XB}/exceptions`) {
        posted.push(body as XRayExceptionCreate);
        stored = [exception((body as XRayExceptionCreate).finding_keys[0])];
        return ok(stored);
      }
      return fail(404, 'not_found', path);
    });
    render(<Harness x={x2()} />);
    const panel = await screen.findByTestId('anomalies-panel');
    fireEvent.click(within(panel).getByLabelText('Select Data!C9 (column)'));
    fireEvent.click(within(panel).getByTestId('approve-exceptions'));
    fireEvent.change(screen.getByLabelText(/Note/), { target: { value: 'totals row' } });
    fireEvent.click(screen.getByTestId('approve-confirm'));
    await waitFor(() => expect(posted).toEqual([{ finding_keys: [finding('C9').finding_key], note: 'totals row' }]));
    const table = within(panel).getByTestId('anomalies-table');
    expect(await within(table).findByText('approved')).toBeTruthy();
    expect(within(panel).getByTestId('anomalies-count').textContent).toBe('3 of 3 findings shown');
    expect(within(screen.getByTestId('xray-exceptions')).getByText('matched')).toBeTruthy();
  });

  it('says that an earlier-engine record has no classes and cannot be approved', async () => {
    installMockBridge((method, path) => (method === 'GET' && path === `${XB}/exceptions` ? ok([]) : fail(404, 'not_found', path)));
    render(<Harness x={xray({ inconsistencies: [inconsistency()] })} />);
    const panel = await screen.findByTestId('anomalies-panel');
    expect(within(panel).getByRole('note').textContent).toContain('earlier engine version');
    expect(within(panel).getByText('unclassified')).toBeTruthy();
    expect(within(panel).queryByRole('checkbox', { name: /Select Data/ })).toBeNull();
  });
});

describe('DependencyExplorer', () => {
  const graph: XRayGraphQuery = {
    center: 'Data!C5', direction: 'both', depth: 2, truncated: true, limit: 200, complete: false, notes: ['Only the first 200 nodes are shown.'],
    nodes: [
      { id: 'Data!C5', sheet: 'Data', kind: 'formula', formula: '=SUM(A1:A9)', value_state: 'missing_cache', depth: 0 },
      { id: 'Data!A1:A9', sheet: 'Data', kind: 'range', cell_count: 9, depth: 1 },
      { id: 'Out!B2', sheet: 'Out', kind: 'formula', formula: '=Data!C5', value_state: 'cached_number', depth: 1 },
    ],
    edges: [{ source: 'Data!C5', target: 'Data!A1:A9', kind: 'reads' }, { source: 'Out!B2', target: 'Data!C5', kind: 'reads' }],
  };

  it('searches, then lists upstream and downstream with completeness notes, never the whole graph', async () => {
    const paths: string[] = [];
    installMockBridge((_method, path) => {
      paths.push(path);
      if (path === `${XB}/index`) return ok({ xray_id: 'xry_1', available: true, size_bytes: 100 });
      if (path.startsWith(`${XB}/graph/search?`)) return ok([{ id: 'Data!C5', kind: 'formula', sheet: 'Data' }]);
      if (path.startsWith(`${XB}/graph?`)) return ok(graph);
      return fail(404, 'not_found', path);
    });
    render(<BackendStatusProvider><DependencyExplorer projectId={PROJECT.id} fileId="pfl_1" /></BackendStatusProvider>);
    fireEvent.change(await screen.findByLabelText('Find a cell, range or sheet'), { target: { value: 'C5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    fireEvent.click(within(await screen.findByTestId('explorer-hits')).getByRole('button', { name: /Data!C5/ }));
    const result = await screen.findByTestId('explorer-result');
    expect(paths.find((p) => p.startsWith(`${XB}/graph?`))).toBe(`${XB}/graph?ref=Data%21C5&direction=both&depth=2&limit=200`);
    expect(within(result).getByText('incomplete')).toBeTruthy();
    expect(within(result).getByText(/truncated at 200 nodes/)).toBeTruthy();
    expect(within(result).getByText('no cached value (unknown, not 0)')).toBeTruthy();
    expect(within(screen.getByTestId('explorer-upstream')).getByText('Data!A1:A9')).toBeTruthy();
    expect(within(screen.getByTestId('explorer-downstream')).getByText('Out!B2')).toBeTruthy();
  });

  it('explains when the analysis has no dependency index', async () => {
    installMockBridge((_m, path) => (path === `${XB}/index` ? ok({ xray_id: 'xry_1', available: false, size_bytes: null }) : fail(404, 'not_found', path)));
    render(<BackendStatusProvider><DependencyExplorer projectId={PROJECT.id} fileId="pfl_1" /></BackendStatusProvider>);
    expect(await screen.findByText('No dependency index for this analysis')).toBeTruthy();
  });
});

describe('coverage and architecture panels', () => {
  it('say so instead of guessing for an earlier-engine record', () => {
    render(<><AnalysisInfoPanel xray={xray()} /><ValueStatesPanel xray={xray()} /><ArchitecturePanel xray={xray()} /></>);
    expect(screen.getAllByText(/earlier engine version/)).toHaveLength(3);
  });

  it('report missing cached values as unknown, never as zero, and show the architecture disclaimer', () => {
    const x = xray({
      value_states: {
        cached_values_read: true, formula_cells: { cached_number: 10, cached_zero: 2, missing_cache: 3 }, constant_cells: { number: 4 },
        missing_cache_cells: ['Data!C5'], missing_cache_total: 3, depends_on_unknown: 5, depends_on_unknown_by_sheet: { Data: 5 },
        referenced_empty_cells: 1, referenced_empty_examples: ['Data!A1'], propagation_complete: true, explanation: 'Cached values as saved.',
      },
      architecture: { sheets: [], bottlenecks: [], layers: [], sheet_cycles: [], disclaimer: 'Roles are structural heuristics.' },
    });
    render(<><ValueStatesPanel xray={x} /><ArchitecturePanel xray={x} /></>);
    const vs = screen.getByTestId('value-states');
    expect(within(vs).getByText('cached zero')).toBeTruthy();
    expect(within(vs).getByText('no cached value (unknown, not 0)')).toBeTruthy();
    expect(within(vs).getByText('3 (unknown, never treated as 0)')).toBeTruthy();
    expect(screen.getByTestId('architecture').textContent).toContain('Roles are structural heuristics.');
    expect(screen.getByTestId('architecture-legacy').textContent).toContain('Re-analyse');   // no method: older record
  });

  it('show role confidence, hidden support apart from the role, alternatives and the method', () => {
    const sheet = {
      name: 'Settings', state: 'hidden' as const, role: 'configuration' as const, confidence: 'high' as const, hidden_support: true,
      name_hint: 'configuration', alternatives: ['input'], evidence: ['20 constant cells'], layer: 0, formula_count: 0,
      constant_count: 20, precedent_sheets: [], dependent_sheets: ['A', 'B', 'C'], betweenness: 0, articulation_point: false,
    };
    const x = xray({ architecture: { sheets: [sheet, { ...sheet, name: 'Old', role: 'hidden_support', confidence: null, hidden_support: undefined, alternatives: undefined }],
      bottlenecks: [], layers: [], sheet_cycles: [], disclaimer: 'Structural only.', method: 'Signals: formula cells F ...' } });
    render(<ArchitecturePanel xray={x} />);
    const panel = screen.getByTestId('architecture');
    expect(panel.textContent).toContain('Configuration');
    expect(panel.textContent).toContain('high confidence');
    expect(panel.textContent).toContain('hidden support');
    expect(panel.textContent).toContain('also fits: input');
    expect(panel.textContent).toContain('Hidden support (older record)');
    expect(panel.textContent).toContain('How roles and confidence are derived');
    expect(screen.queryByTestId('architecture-legacy')).toBeNull();
  });
});

describe('AnomaliesPanel paging', () => {
  it('keeps the rows already shown when a row is ticked after "Show more"', async () => {
    installMockBridge((method, path) => (method === 'GET' && path === `${XB}/exceptions` ? ok([]) : fail(404, 'not_found', path)));
    const many = Array.from({ length: 250 }, (_v, i) => finding(`C${1000 + i}`, { finding_key: (1000 + i).toString(16).padStart(24, '0') }));
    render(<Harness x={xray({ inconsistencies: many })} />);
    const panel = await screen.findByTestId('anomalies-panel');
    fireEvent.click(within(panel).getByRole('button', { name: /Show 50 more/ }));
    const last = within(panel).getByLabelText('Select Data!C1249 (column)');
    fireEvent.click(last);
    expect((within(panel).getByLabelText('Select Data!C1249 (column)') as HTMLInputElement).checked).toBe(true);
    // A filter change starts again at the first page.
    fireEvent.change(within(panel).getByLabelText('Search sheet, cell or difference'), { target: { value: 'C1' } });
    expect(within(panel).queryByLabelText('Select Data!C1249 (column)')).toBeNull();
    expect(within(panel).getByRole('button', { name: /Show 50 more/ })).toBeTruthy();
  }, 60_000); // 250 rows in jsdom
});

describe('XRayViewer reload', () => {
  it('fetches the record again in place when an analysis finishes, keeping the open tab', async () => {
    const book = projectFile({ id: 'pfl_1', name: 'book.xlsx', extension: '.xlsx', status: 'inspected' });
    let gets = 0;
    installMockBridge((method, path) => {
      if (method === 'GET' && path === XB) { gets += 1; return ok(xrayRecord(x2(), { file_id: 'pfl_1' })); }
      if (method === 'GET' && path === `${XB}/exceptions`) return ok([]);
      return fail(404, 'not_found', path);
    });
    const props = { projectId: PROJECT.id, file: book, analyzing: false, analyzeDisabled: false, onAnalyze: () => undefined, onRecordKnown: () => undefined };
    const { rerender } = render(<BackendStatusProvider><XRayViewer {...props} reloadToken={0} /></BackendStatusProvider>);
    fireEvent.click(await screen.findByRole('tab', { name: /^Anomalies/ }));
    expect(await screen.findByTestId('anomalies-panel')).toBeTruthy();
    rerender(<BackendStatusProvider><XRayViewer {...props} reloadToken={1} /></BackendStatusProvider>);
    await waitFor(() => expect(gets).toBe(2));
    expect(screen.getByTestId('anomalies-panel')).toBeTruthy();
  });
});
