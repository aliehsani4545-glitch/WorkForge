/**
 * Test-only Workbook X-Ray fixtures shaped like backend/app/models/xray.py.
 * Never imported by application code.
 */
import type {
  FormulaCell,
  FormulaInconsistency,
  FormulaPatternComparison,
  WorkbookFormulaDiff,
  WorkbookXRay,
  XRayRecord,
} from '@/api/types';

import { PROJECT } from './fileFixtures';

export function formulaCell(over: Partial<FormulaCell> = {}): FormulaCell {
  return {
    sheet: 'Data',
    cell: 'C2',
    row: 2,
    column: 3,
    formula: '=A2*B2',
    normalized: '=RC[-2]*RC[-1]',
    references: [{ raw: 'A2', kind: 'cell', sheet: null, target: 'A2', external_workbook: null }],
    functions: [],
    is_volatile: false,
    has_dynamic_reference: false,
    has_error_literal: false,
    ...over,
  };
}

export function inconsistency(over: Partial<FormulaInconsistency> = {}): FormulaInconsistency {
  return {
    sheet: 'Data',
    cell: 'C5',
    formula: '=A5+B5',
    normalized: '=RC[-2]+RC[-1]',
    expected_normalized: '=RC[-2]*RC[-1]',
    expected_example_cell: 'C4',
    expected_example_formula: '=A4*B4',
    direction: 'column',
    region: 'C2:C6',
    matching_neighbors: 4,
    differing_neighbors: 1,
    finding_class: 'potential_problem',
    explanation: 'Differs from the 4 formulas around it in C2:C6.',
    ...over,
  };
}

export function xray(over: Partial<WorkbookXRay> = {}): WorkbookXRay {
  return {
    file_name: 'book.xlsx',
    sha256: 'b'.repeat(64),
    sheets: [
      { name: 'Data', state: 'visible', dimensions: 'A1:C6', formula_count: 5, constant_cell_count: 12, outgoing_reference_count: 2, incoming_reference_count: 3 },
      { name: 'Calc', state: 'hidden', dimensions: 'A1:B3', formula_count: 2, constant_cell_count: 1, outgoing_reference_count: 3, incoming_reference_count: 2 },
      { name: 'Secret', state: 'veryHidden', dimensions: null, formula_count: 0, constant_cell_count: 1, outgoing_reference_count: 0, incoming_reference_count: 0 },
    ],
    formula_count: 7,
    formulas: [
      formulaCell(),
      formulaCell({ cell: 'C3', row: 3, formula: '=A3*B3' }),
      formulaCell({ cell: 'C5', row: 5, formula: '=A5+B5', normalized: '=RC[-2]+RC[-1]' }),
      formulaCell({ sheet: 'Calc', cell: 'B1', row: 1, column: 2, formula: '=NOW()', normalized: '=NOW()', functions: ['NOW'], is_volatile: true }),
      formulaCell({
        sheet: 'Calc',
        cell: 'B2',
        row: 2,
        column: 2,
        formula: '=INDIRECT("Data!A1")',
        normalized: '=INDIRECT("Data!A1")',
        functions: ['INDIRECT'],
        is_volatile: true,
        has_dynamic_reference: true,
      }),
    ],
    formulas_truncated: false,
    groups: [{ group_id: 'g1', sheet: 'Data', normalized: '=RC[-2]*RC[-1]', example_formula: '=A2*B2', orientation: 'column', range: 'C2:C4', cell_count: 3 }],
    inconsistencies: [inconsistency()],
    sheet_edges: [
      { source_sheet: 'Data', target_sheet: 'Calc', reference_count: 2, external: false },
      { source_sheet: 'Calc', target_sheet: 'Data', reference_count: 3, external: false },
      { source_sheet: 'Data', target_sheet: '[1]Rates', reference_count: 1, external: true },
    ],
    dependency_graph: { node_count: 12, edge_count: 10, formula_nodes: 7, range_nodes: 0, complete: true, incompleteness_reasons: [] },
    cycles: [{ cells: ['Data!C2', 'Calc!B1'] }],
    cycles_truncated: false,
    broken_references: [{ sheet: 'Data', cell: 'C6', formula: '=#REF!+1', reason: 'ref_error', detail: 'Contains #REF!' }],
    named_ranges: [
      { name: 'TaxRate', value: 'Calc!$B$1', scope: null, valid: true, reason: null, referenced_by_count: 2 },
      { name: 'Old', value: 'Gone!$A$1', scope: null, valid: false, reason: 'missing_sheet', referenced_by_count: 0 },
    ],
    volatile_cell_count: 2,
    dynamic_reference_cells: ['Calc!B2'],
    function_usage: { NOW: 1, INDIRECT: 1, SUM: 4 },
    diagnostics: [],
    elapsed_ms: 42,
    engine_version: '1.0',
    ...over,
  };
}

export function xrayRecord(x: WorkbookXRay = xray(), over: Partial<XRayRecord> = {}): XRayRecord {
  return {
    xray_id: 'xry_0000000000000001',
    file_id: 'pfl_0000000000000001',
    project_id: PROJECT.id,
    created_at: '2026-11-10T10:00:00Z',
    sha256: x.sha256,
    parameters: { max_formulas: 100_000, min_neighbors: 2, mode: 'deep', priority_ranges: [] },
    xray: x,
    ...over,
  };
}

export function patternComparison(over: Partial<FormulaPatternComparison> = {}): FormulaPatternComparison {
  return {
    sheet: 'Data',
    cell: 'C5',
    exists: true,
    formula: '=A5+B5',
    normalized: '=RC[-2]+RC[-1]',
    column_run: ['C2', 'C3', 'C4', 'C5', 'C6'],
    row_run: [],
    column_majority_normalized: '=RC[-2]*RC[-1]',
    column_majority_count: 4,
    row_majority_normalized: null,
    row_majority_count: 0,
    differs_from_column_majority: true,
    differs_from_row_majority: null,
    flagged_inconsistency: inconsistency(),
    comparable_cells: [
      { cell: 'C4', formula: '=A4*B4', normalized: '=RC[-2]*RC[-1]' },
      { cell: 'C6', formula: '=A6*B6', normalized: '=RC[-2]*RC[-1]' },
    ],
    ...over,
  };
}

export function formulaDiff(over: Partial<WorkbookFormulaDiff> = {}): WorkbookFormulaDiff {
  return {
    left_file: 'book_v1.xlsx',
    right_file: 'book_v2.xlsx',
    left_sha256: 'c'.repeat(64),
    right_sha256: 'd'.repeat(64),
    sheets_added: ['Summary'],
    sheets_removed: [],
    formulas_added: 1,
    formulas_removed: 1,
    formulas_changed: 1,
    changes: [
      { sheet: 'Data', cell: 'C5', left: '=A5*B5', right: '=A5+B5', pattern_changed: true },
      { sheet: 'Summary', cell: 'A1', left: null, right: '=SUM(Data!C:C)', pattern_changed: true },
      { sheet: 'Data', cell: 'D9', left: '=C9', right: null, pattern_changed: true },
    ],
    changes_truncated: false,
    diagnostics: [],
    ...over,
  };
}
