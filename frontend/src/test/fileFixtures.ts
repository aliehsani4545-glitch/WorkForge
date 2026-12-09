/**
 * Test-only File Intelligence fixtures shaped like backend/app/models/files.py.
 * Never imported by application code.
 */
import type { FileInspection, InspectionRecord, Project, ProjectFile, TableInspection, WorkbookMetadata } from '@/api/types';

export const PROJECT: Project = {
  id: 'prj_0000000000000001',
  name: 'Budget',
  description: '',
  archived: false,
  created_at: '2026-11-01T10:00:00Z',
  updated_at: '2026-11-01T10:00:00Z',
  file_count: 1,
};

export function projectFile(over: Partial<ProjectFile> = {}): ProjectFile {
  return {
    id: 'pfl_0000000000000001',
    project_id: PROJECT.id,
    grant_id: 'grt_1',
    name: 'data.csv',
    extension: '.csv',
    size_bytes: 2048,
    sha256: null,
    status: 'attached',
    attached_at: '2026-11-01T10:00:00Z',
    last_inspected_at: null,
    latest_inspection_id: null,
    ...over,
  };
}

export function table(over: Partial<TableInspection> = {}): TableInspection {
  return {
    table_id: 'data',
    name: 'data.csv',
    kind: 'dataset',
    detection: 'heuristic',
    sheet: null,
    sheet_state: null,
    range: null,
    header_row: 1,
    row_count: 8,
    column_count: 2,
    columns: [
      {
        index: 0,
        name: 'id',
        inferred_type: 'integer',
        type_counts: { integer: 8 },
        null_count: 0,
        non_null_count: 8,
        distinct_count: 8,
        sample_values: [1, 2, 3],
        formula_count: 0,
      },
      {
        index: 1,
        name: 'amount',
        inferred_type: 'float',
        type_counts: { float: 6 },
        null_count: 2,
        non_null_count: 6,
        distinct_count: 5,
        sample_values: [1.5, 2.25],
        formula_count: 0,
      },
    ],
    duplicate_row_count: 0,
    empty_row_count: 0,
    preview: [
      [1, 1.5],
      [2, null],
    ],
    preview_truncated: true,
    value_source: 'literal',
    ...over,
  };
}

export function workbook(over: Partial<WorkbookMetadata> = {}): WorkbookMetadata {
  return {
    sheet_names: ['Data', 'Calc', 'Secret'],
    hidden_sheets: ['Calc'],
    very_hidden_sheets: ['Secret'],
    defined_names: [{ name: 'TaxRate', value: 'Calc!$B$1', scope: null, hidden: false }],
    formula_cell_count: 10,
    formulas_without_cached_value: 0,
    formulas_with_empty_text_result: 0,
    has_macros: false,
    external_link_count: 0,
    merged_cell_range_count: 1,
    data_validation_count: 0,
    conditional_format_count: 0,
    properties: { creator: 'someone' },
    ...over,
  };
}

export function csvInspection(over: Partial<FileInspection> = {}): FileInspection {
  return {
    format: 'csv',
    file_name: 'data.csv',
    size_bytes: 2048,
    sha256: 'a'.repeat(64),
    encoding: 'utf-8',
    delimiter: ',',
    tables: [table()],
    workbook: null,
    diagnostics: [],
    elapsed_ms: 12.5,
    engine_version: '1.0',
    ...over,
  };
}

export function xlsxInspection(over: Partial<FileInspection> = {}, wb: Partial<WorkbookMetadata> = {}): FileInspection {
  return csvInspection({
    format: 'xlsx',
    file_name: 'book.xlsx',
    encoding: null,
    delimiter: null,
    tables: [table({ table_id: 'sheet:Data', name: 'Data', kind: 'worksheet', detection: 'exact', sheet: 'Data', sheet_state: 'visible', range: 'A1:B9' })],
    workbook: workbook(wb),
    ...over,
  });
}

export function record(inspection: FileInspection, over: Partial<InspectionRecord> = {}): InspectionRecord {
  return {
    inspection_id: 'ins_0000000000000001',
    file_id: 'pfl_0000000000000001',
    project_id: PROJECT.id,
    created_at: '2026-11-02T10:00:00Z',
    sha256: inspection.sha256,
    engine_version: inspection.engine_version,
    changed_since_previous: null,
    inspection,
    ...over,
  };
}
