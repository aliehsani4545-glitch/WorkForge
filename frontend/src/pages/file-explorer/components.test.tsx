import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { csvInspection, projectFile, table, xlsxInspection } from '@/test/fileFixtures';

import { ColumnProfileTable } from './ColumnProfileTable';
import { DataPreviewGrid, PREVIEW_PAGE_ROWS } from './DataPreviewGrid';
import { DiagnosticsPanel } from './DiagnosticsPanel';
import { FileList } from './FileList';
import { HonestyBanners } from './HonestyBanners';
import { HONESTY_TEXT } from './inspectionModel';

describe('HonestyBanners', () => {
  it('shows the cached-values banner for excel_cached tables', () => {
    render(<HonestyBanners inspection={xlsxInspection({ tables: [table({ value_source: 'excel_cached', detection: 'exact' })] })} />);
    expect(screen.getByText(HONESTY_TEXT.excelCached)).toBeTruthy();
    expect(screen.queryByTestId('banner-macros')).toBeNull();
    expect(screen.queryByTestId('banner-missing-cached')).toBeNull();
  });

  it('shows the cached-values banner for mixed tables', () => {
    render(<HonestyBanners inspection={xlsxInspection({ tables: [table({ value_source: 'mixed', detection: 'exact' })] })} />);
    expect(screen.getByTestId('banner-excel-cached')).toBeTruthy();
  });

  it('shows the missing cached value count', () => {
    render(<HonestyBanners inspection={xlsxInspection({}, { formulas_without_cached_value: 7 })} />);
    expect(screen.getByTestId('banner-missing-cached').textContent).toContain('7 formula cells have no cached value');
  });

  it('keeps empty-text results apart from missing values', () => {
    render(<HonestyBanners inspection={xlsxInspection({}, { formulas_without_cached_value: 7, formulas_with_empty_text_result: 3 })} />);
    const text = screen.getByTestId('banner-missing-cached').textContent ?? '';
    expect(text).toContain('7 formula cells have no cached value');
    expect(text).toContain('3 other formula cells return empty text: a known value, not counted as missing');
  });

  it('says that an older inspection may include empty-text results in the missing count', () => {
    render(<HonestyBanners inspection={xlsxInspection({}, { formulas_without_cached_value: 7, formulas_with_empty_text_result: null })} />);
    expect(screen.getByTestId('banner-missing-cached').textContent).toContain('the number may include them. Re-inspect the file');
  });

  it('shows the macros banner', () => {
    render(<HonestyBanners inspection={xlsxInspection({}, { has_macros: true })} />);
    expect(screen.getByText(HONESTY_TEXT.macros)).toBeTruthy();
  });

  it('shows the heuristic note when any table detection is heuristic', () => {
    render(<HonestyBanners inspection={xlsxInspection({ tables: [table({ detection: 'heuristic' })] })} />);
    expect(screen.getByTestId('banner-heuristic')).toBeTruthy();
  });

  it('shows no Excel banners for a plain CSV record', () => {
    render(<HonestyBanners inspection={csvInspection()} />);
    expect(screen.queryByTestId('banner-excel-cached')).toBeNull();
    expect(screen.queryByTestId('banner-missing-cached')).toBeNull();
    expect(screen.queryByTestId('banner-macros')).toBeNull();
    expect(screen.queryByText(HONESTY_TEXT.excelCached)).toBeNull();
  });

  it('shows nothing for an exact, literal, macro-free record', () => {
    const { container } = render(<HonestyBanners inspection={xlsxInspection()} />);
    expect(container.textContent).toBe('');
  });
});

describe('FileList', () => {
  const noop = () => {};
  const props = { selectedId: null, onSelect: noop, jobState: () => undefined, onInspect: noop, onCancel: noop, onDetach: noop };

  it('offers Inspect for never-inspected files and Re-inspect otherwise', () => {
    const files = [
      projectFile({ id: 'pfl_a', name: 'new.csv' }),
      projectFile({ id: 'pfl_b', name: 'old.csv', status: 'inspected', latest_inspection_id: 'ins_1', last_inspected_at: '2026-11-02T10:00:00Z' }),
      projectFile({ id: 'pfl_c', name: 'broken.csv', status: 'failed', latest_inspection_id: 'ins_2' }),
    ];
    render(<FileList {...props} files={files} />);
    expect(screen.getByRole('button', { name: 'Inspect new.csv' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Re-inspect old.csv' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Re-inspect broken.csv' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Inspect old.csv' })).toBeNull();
  });

  it('renders the status badge for each status', () => {
    const statuses = ['attached', 'inspected', 'missing', 'failed'] as const;
    render(<FileList {...props} files={statuses.map((s) => projectFile({ id: `pfl_${s}`, name: `${s}.csv`, status: s }))} />);
    for (const s of statuses) expect(screen.getByText(s)).toBeTruthy();
  });

  it('does not select the row when an action button is pressed', () => {
    const onSelect = vi.fn();
    const onInspect = vi.fn();
    render(<FileList {...props} onSelect={onSelect} onInspect={onInspect} files={[projectFile()]} />);
    const btn = screen.getByRole('button', { name: 'Inspect data.csv' });
    fireEvent.click(btn);
    fireEvent.keyDown(btn, { key: 'Enter' });
    expect(onInspect).toHaveBeenCalledTimes(1);
    expect(onSelect).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('data.csv'));
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it('shows inline progress with Cancel while a job runs', () => {
    const onCancel = vi.fn();
    const job = {
      id: 'job_1',
      kind: 'file.inspect',
      project_id: 'prj',
      status: 'running' as const,
      progress: 0.4,
      message: 'Profiling columns',
      created_at: '',
      started_at: null,
      finished_at: null,
      cancel_requested: false,
      result: null,
      error: null,
    };
    render(<FileList {...props} onCancel={onCancel} jobState={() => ({ job, error: null, starting: false, cancelling: false })} files={[projectFile()]} />);
    const progress = screen.getByTestId('job-progress-pfl_0000000000000001');
    expect(within(progress).getByRole('progressbar').getAttribute('aria-valuenow')).toBe('40');
    expect(within(progress).getByText(/Profiling columns/)).toBeTruthy();
    fireEvent.click(within(progress).getByRole('button', { name: 'Cancel' }));
    expect(onCancel).toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Inspect data.csv' })).toBeNull();
  });
});

describe('ColumnProfileTable', () => {
  it('shows null percentages computed from null_count / row_count', () => {
    render(<ColumnProfileTable table={table()} />);
    // amount: 2 nulls of 8 rows; id: 0 of 8.
    expect(screen.getByText('(25.0%)')).toBeTruthy();
    expect(screen.getByText('(0%)')).toBeTruthy();
  });

  it('shows a dash instead of a percentage for an empty table', () => {
    const t = table({ row_count: 0, columns: [{ ...table().columns[0]!, null_count: 0 }] });
    render(<ColumnProfileTable table={t} />);
    expect(screen.getByText('(—)')).toBeTruthy();
  });
});

describe('DataPreviewGrid', () => {
  it('renders nulls as muted null and states the truncation from the record', () => {
    render(<DataPreviewGrid table={table()} />);
    expect(screen.getByTestId('preview-truncated').textContent).toBe('Preview truncated - showing first 2 of 8 rows.');
    const grid = screen.getByTestId('data-preview');
    expect(within(grid).getByText('null')).toBeTruthy();
    expect(within(grid).getByText('1.5').className).toContain('text-right');
  });

  it('caps rendered rows and reveals more on demand', () => {
    const preview = Array.from({ length: PREVIEW_PAGE_ROWS + 20 }, (_, i) => [i, `r${i}`]);
    render(<DataPreviewGrid table={table({ preview, row_count: preview.length, preview_truncated: false })} />);
    const grid = screen.getByTestId('data-preview');
    expect(grid.querySelectorAll('tbody tr')).toHaveLength(PREVIEW_PAGE_ROWS);
    expect(screen.queryByTestId('preview-truncated')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Show 20 more' }));
    expect(grid.querySelectorAll('tbody tr')).toHaveLength(PREVIEW_PAGE_ROWS + 20);
  });
});

describe('DiagnosticsPanel', () => {
  it('groups diagnostics by level with code and location', () => {
    render(
      <DiagnosticsPanel
        diagnostics={[
          { level: 'warning', code: 'large_sheet', message: 'Sheet is large', location: { sheet: 'Data' } },
          { level: 'error', code: 'bad_cell', message: 'Broken', location: { sheet: 'S1', cell: 'B2' } },
          { level: 'info', code: 'note', message: 'FYI', location: null },
        ]}
      />,
    );
    expect(within(screen.getByTestId('diagnostics-error')).getByText('bad_cell')).toBeTruthy();
    expect(within(screen.getByTestId('diagnostics-error')).getByText('sheet: S1, cell: B2')).toBeTruthy();
    expect(within(screen.getByTestId('diagnostics-warning')).getByText('Sheet is large')).toBeTruthy();
    expect(within(screen.getByTestId('diagnostics-info')).getByText('note')).toBeTruthy();
  });
});
