import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import { PROJECT } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import { formulaDiff, inconsistency, patternComparison, xray } from '@/test/xrayFixtures';

import { DiffView } from './DiffView';
import { InconsistenciesTable } from './InconsistenciesTable';
import { PatternCheckTool, PatternResult } from './PatternCheckTool';
import { SheetGraph } from './SheetGraph';
import { XRayBanners } from './XRayBanners';
import { XRAY_HONESTY_TEXT } from './xrayModel';

describe('XRayBanners', () => {
  it('always shows the honesty banner, even for a complete, untruncated analysis', () => {
    render(<XRayBanners xray={xray()} />);
    expect(screen.getByTestId('xray-honesty-banner').textContent).toBe(XRAY_HONESTY_TEXT);
    expect(screen.queryByTestId('xray-incomplete-banner')).toBeNull();
    expect(screen.queryByTestId('xray-formulas-truncated-banner')).toBeNull();
    expect(screen.queryByTestId('xray-cycles-truncated-banner')).toBeNull();
  });

  it('warns when the dependency graph is incomplete, listing the reasons, and when output is truncated', () => {
    const x = xray({
      dependency_graph: {
        node_count: 1,
        edge_count: 0,
        formula_nodes: 1,
        range_nodes: 0,
        complete: false,
        incompleteness_reasons: ['1 cell uses INDIRECT/OFFSET', 'Range expansion limit reached'],
      },
      formulas_truncated: true,
      cycles_truncated: true,
    });
    render(<XRayBanners xray={x} />);
    expect(screen.getByTestId('xray-honesty-banner')).toBeTruthy();
    const banner = screen.getByTestId('xray-incomplete-banner');
    expect(banner.textContent).toContain('1 cell uses INDIRECT/OFFSET');
    expect(banner.textContent).toContain('Range expansion limit reached');
    expect(screen.getByTestId('xray-formulas-truncated-banner')).toBeTruthy();
    expect(screen.getByTestId('xray-cycles-truncated-banner')).toBeTruthy();
  });
});

describe('SheetGraph', () => {
  it('renders one focusable node per sheet plus external nodes, and one edge per sheet edge', () => {
    const x = xray();
    render(<SheetGraph xray={x} />);
    const nodes = screen.getAllByTestId('graph-node');
    expect(nodes.filter((n) => n.getAttribute('data-node-kind') === 'sheet')).toHaveLength(x.sheets.length);
    expect(nodes.filter((n) => n.getAttribute('data-node-kind') === 'external')).toHaveLength(1);
    expect(screen.getAllByTestId('graph-edge')).toHaveLength(x.sheet_edges.length);
    for (const n of nodes) {
      expect(n.getAttribute('tabindex')).toBe('0');
      expect(n.getAttribute('aria-label')).toBeTruthy();
    }
    expect(screen.getByRole('button', { name: /^Calc, hidden sheet, 2 formulas/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^Secret, veryHidden sheet/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^\[1\]Rates, external workbook reference/ })).toBeTruthy();
  });

  it('highlights a node’s edges and shows details on click and keyboard', () => {
    render(<SheetGraph xray={xray()} />);
    const calc = screen.getByRole('button', { name: /^Calc,/ });
    fireEvent.click(calc);
    expect(calc.getAttribute('aria-pressed')).toBe('true');
    const states = screen.getAllByTestId('graph-edge').map((e) => e.getAttribute('data-edge-state'));
    expect(states.filter((s) => s === 'active')).toHaveLength(2);
    expect(states.filter((s) => s === 'dim')).toHaveLength(1);
    const details = screen.getByTestId('graph-details');
    expect(details.textContent).toContain('1 edges · 2 refs'); // incoming from Data
    expect(details.textContent).toContain('1 edges · 3 refs'); // outgoing to Data
    fireEvent.keyDown(calc, { key: 'Enter' });
    expect(calc.getAttribute('aria-pressed')).toBe('false');
    const data = screen.getByRole('button', { name: /^Data,/ });
    fireEvent.keyDown(data, { key: ' ' });
    expect(data.getAttribute('aria-pressed')).toBe('true');
  });

  it('offers an accessible table listing every edge', () => {
    const x = xray();
    render(<SheetGraph xray={x} />);
    fireEvent.click(screen.getByRole('switch'));
    const table = screen.getByTestId('sheet-edges-table');
    expect(within(table).getAllByRole('row')).toHaveLength(x.sheet_edges.length + 1);
    expect(within(table).getByText('[1]Rates')).toBeTruthy();
  });
});

describe('InconsistenciesTable', () => {
  it('labels each finding as a potential problem', () => {
    render(<InconsistenciesTable items={[inconsistency(), inconsistency({ cell: 'C5', direction: 'row', region: 'A5:E5' })]} minNeighbors={2} />);
    const table = screen.getByTestId('inconsistencies-table');
    expect(within(table).getAllByText('Potential problem')).toHaveLength(2);
    expect(within(table).getAllByText('=A4*B4')).toHaveLength(2);
    expect(screen.getByText(/not proof of an error/)).toBeTruthy();
  });
});

describe('DiffView', () => {
  it('renders sheets added/removed, counts, changes and the honesty banner', () => {
    render(<DiffView diff={formulaDiff()} />);
    expect(screen.getByTestId('xray-honesty-banner')).toBeTruthy();
    expect(screen.getAllByText('Summary').length).toBeGreaterThan(0);
    expect(screen.getByTestId('diff-count-added').textContent).toContain('1');
    const changes = screen.getByTestId('diff-changes');
    expect(within(changes).getAllByRole('row')).toHaveLength(4);
    expect(within(changes).getByText('=A5+B5')).toBeTruthy();
    expect(within(changes).getByText('(added)')).toBeTruthy();
    expect(within(changes).getByText('(removed)')).toBeTruthy();
  });
});

describe('PatternCheckTool', () => {
  const FID = 'pfl_0000000000000001';
  const PATTERN = `/api/v1/projects/${PROJECT.id}/files/${FID}/xray/pattern`;

  function renderTool() {
    return render(
      <BackendStatusProvider>
        <PatternCheckTool projectId={PROJECT.id} fileId={FID} sheets={xray().sheets} />
      </BackendStatusProvider>,
    );
  }

  it('validates the cell as A1 and issues no request for invalid input', async () => {
    const mock = installMockBridge(() => fail(404, 'not_found', 'x'));
    renderTool();
    const input = screen.getByLabelText('Cell');
    const submit = await screen.findByRole('button', { name: 'Check pattern' });
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    for (const bad of ['A1:B2', 'Data!C5', 'XFE1', 'A0', 'hello']) {
      fireEvent.change(input, { target: { value: bad } });
      fireEvent.click(submit);
      expect(await screen.findByRole('alert')).toBeTruthy();
    }
    expect(mock.request.mock.calls.filter(([, p]) => String(p).startsWith(PATTERN))).toHaveLength(0);
  });

  it('calls the pattern endpoint with the normalised cell and renders the comparison', async () => {
    const mock = installMockBridge((method, path) =>
      method === 'GET' && path === `${PATTERN}?sheet=Data&cell=C5` ? ok(patternComparison()) : fail(404, 'not_found', path),
    );
    renderTool();
    const submit = await screen.findByRole('button', { name: 'Check pattern' });
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByLabelText('Cell'), { target: { value: '$c$5' } });
    fireEvent.click(submit);
    const result = await screen.findByTestId('pattern-result');
    expect(mock.request.mock.calls.some(([m, p]) => m === 'GET' && p === `${PATTERN}?sheet=Data&cell=C5`)).toBe(true);
    expect(result.textContent).toContain('=A5+B5');
    expect(result.textContent).toContain('=RC[-2]*RC[-1] (4 of 5 in run)');
    expect(screen.getByTestId('pattern-flagged').textContent).toContain('Potential problem');
    expect(within(screen.getByTestId('pattern-comparable')).getAllByRole('row')).toHaveLength(3);
    // Row comparison is not applicable (null), shown as n/a rather than "No".
    expect(result.textContent).toContain('n/a');
  });

  it('encodes sheet names with spaces strictly and shows a no-formula state', async () => {
    const sheets = [{ ...xray().sheets[0]!, name: "Q1 (draft)" }];
    installMockBridge((method, path) =>
      method === 'GET' && path === `${PATTERN}?sheet=Q1%20%28draft%29&cell=A1`
        ? ok(patternComparison({ sheet: 'Q1 (draft)', cell: 'A1', exists: false, formula: null, normalized: null, flagged_inconsistency: null }))
        : fail(404, 'not_found', path),
    );
    render(
      <BackendStatusProvider>
        <PatternCheckTool projectId={PROJECT.id} fileId={FID} sheets={sheets} />
      </BackendStatusProvider>,
    );
    const submit = await screen.findByRole('button', { name: 'Check pattern' });
    await waitFor(() => expect((submit as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getByLabelText('Cell'), { target: { value: 'a1' } });
    fireEvent.click(submit);
    expect(await screen.findByText('No formula in Q1 (draft)!A1')).toBeTruthy();
  });

  it('PatternResult renders without a flagged inconsistency', () => {
    render(<PatternResult result={patternComparison({ flagged_inconsistency: null, differs_from_column_majority: false })} />);
    expect(screen.queryByTestId('pattern-flagged')).toBeNull();
    expect(screen.getByText(/not flagged/)).toBeTruthy();
  });
});
