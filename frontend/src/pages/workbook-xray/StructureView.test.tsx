import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { WorkbookStructureRecord } from '@/api/structureTypes';
import { PROJECT, projectFile } from '@/test/fileFixtures';
import { fail, installMockBridge, ok } from '@/test/mockBridge';
import fixture from '@/test/structureFixture.json';

import { overlaps, parseRange, regionsInFocus } from './structureModel';
import { StructureView } from './StructureView';

const record = fixture as unknown as WorkbookStructureRecord;
const FILE = projectFile({ name: 'book.xlsx', extension: 'xlsx' });
const PATH = `/api/v1/projects/${PROJECT.id}/files/${FILE.id}/structure`;

function mount(found: boolean, rec: WorkbookStructureRecord = record) {
  installMockBridge((method, path) => {
    if (method === 'GET' && path === PATH) return found ? ok(rec) : fail(404, 'not_analyzed', 'not yet');
    return fail(404, 'not_found', 'Not found');
  });
  let analysed = 0;
  render(
    <BackendStatusProvider>
      <StructureView projectId={PROJECT.id} file={FILE} analyzing={false} analyzeDisabled={false} onAnalyze={() => { analysed += 1; }} />
    </BackendStatusProvider>,
  );
  return () => analysed;
}

describe('structureModel', () => {
  it('parses ranges and detects overlap', () => {
    expect(parseRange('$B$2:D9')).toEqual({ r1: 2, c1: 2, r2: 9, c2: 4 });
    expect(parseRange('A:C')?.r2).toBe(1_048_576);
    expect(overlaps('A1:B21', 'B5')).toBe(true);
    expect(overlaps('A1:B21', 'C5')).toBe(false);
    expect(regionsInFocus(record.structure.regions, { sheet: 'Engine', range: 'A10' })).toEqual(new Set(['rg:Engine!A2:A21']));
  });
});

describe('StructureView', () => {
  it('invites analysis when no record exists', async () => {
    const count = mount(false);
    const btn = await screen.findByRole('button', { name: /Analyse structure/ });
    fireEvent.click(btn);
    expect(count()).toBe(1);
  });

  it('separates worksheets from Excel tables and shows verified cycle status', async () => {
    mount(true);
    await screen.findByText('Workbook structure');
    expect(screen.getByTitle(/Worksheets are not tables/).textContent).toContain('0');
    expect(screen.getByText(/No circular reference found on the cell graph \(verified\)/)).toBeTruthy();
  });

  it('focuses the affected sheet and range when a risk location is selected', async () => {
    mount(true);
    await screen.findByText('Workbook structure');
    fireEvent.click(screen.getByRole('tab', { name: /Risks/ }));
    const risks = screen.getByLabelText('Structure risks');
    expect(risks.textContent).toContain('confirmed issue');
    const loc = Array.from(risks.querySelectorAll('button')).find((b) => b.textContent?.startsWith('Engine'));
    expect(loc).toBeTruthy();
    fireEvent.click(loc!);
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Engine'));
    const table = screen.getByLabelText('Regions');
    const focused = table.querySelectorAll('[data-focused="true"]');
    expect(focused.length).toBe(1);
    expect(focused[0].textContent).toContain('Engine!A2:A21');
  });

  it('lists hidden sheets and what reads them, and the feature inventory', async () => {
    mount(true);
    await screen.findByText('Workbook structure');
    fireEvent.click(screen.getByRole('tab', { name: /Hidden/ }));
    expect(screen.getByLabelText('Hidden sheets').textContent).toContain('Report');
    fireEvent.click(screen.getByRole('tab', { name: 'Compatibility' }));
    expect(screen.getByLabelText('Feature inventory').textContent).toContain('Never loaded, never executed');
    expect(screen.getByLabelText('Save preservation').textContent).toContain('Measured on a temporary copy');
    expect(screen.getByLabelText('Preservation checks').textContent).toContain('preserved');
  });
});

describe('File Intelligence source summary', () => {
  it('shows dynamic references separately, and nothing for records analysed before they existed', async () => {
    mount(true, { ...record, structure: { ...record.structure, dynamic_references: {
      formulas_examined: 3, resolved: 2, unresolved: 1, unresolved_reasons: { input_is_formula: 1 }, defined_name_references: 1,
      resolved_examples: [], unresolved_examples: [],
      additional_sheet_edges: [{ precedent_sheet: 'Data', dependent_sheet: 'Calc', reference_count: 2, basis: 'dynamic_literal' }],
    } } });
    const box = await screen.findByRole('region', { name: 'Dynamic references' });
    expect(box.textContent).toContain('2 INDIRECT/OFFSET resolved, 1 unresolved');
    expect(box.textContent).toContain('input is formula (1)');
    expect(box.textContent).toContain('Data → Calc · 2 · INDIRECT/OFFSET from literals');
  });

  it('shows no dynamic-reference section for an older record', async () => {
    mount(true);
    await screen.findByText('Workbook structure');
    expect(screen.queryByRole('region', { name: 'Dynamic references' })).toBeNull();
  });

  it('never reports worksheets as Excel tables', async () => {
    const { sourceSummary } = await import('@/pages/file-explorer/TablesPanel');
    const t = (kind: 'worksheet' | 'excel_table') => ({ kind }) as never;
    expect(sourceSummary(Array.from({ length: 24 }, () => t('worksheet')))).toBe('24 worksheets · 0 Excel tables');
    expect(sourceSummary([t('worksheet'), t('excel_table')])).toBe('1 worksheet · 1 Excel table');
    expect(sourceSummary([])).toBe('none found');
  });
});
