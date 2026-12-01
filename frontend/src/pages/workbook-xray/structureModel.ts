/** Pure helpers for the workbook structure view. */
import type { SheetStructure, StructureRegion } from '@/api/structureTypes';

export interface Box { r1: number; c1: number; r2: number; c2: number }

function colIndex(letters: string): number {
  let n = 0;
  for (const ch of letters.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

/** Parse 'A1', 'A1:C9', 'A:C' or '3:7' (with optional $) into a 1-based box; null if not a range. */
export function parseRange(text: string): Box | null {
  const t = text.replace(/\$/g, '').trim();
  const cell = /^([A-Za-z]{1,3})(\d{1,7})$/;
  const [a, b = a] = t.split(':');
  const ma = cell.exec(a);
  const mb = cell.exec(b);
  if (ma && mb) {
    const r1 = Number(ma[2]), r2 = Number(mb[2]), c1 = colIndex(ma[1]), c2 = colIndex(mb[1]);
    return { r1: Math.min(r1, r2), c1: Math.min(c1, c2), r2: Math.max(r1, r2), c2: Math.max(c1, c2) };
  }
  if (/^[A-Za-z]{1,3}$/.test(a) && /^[A-Za-z]{1,3}$/.test(b)) {
    const c1 = colIndex(a), c2 = colIndex(b);
    return { r1: 1, c1: Math.min(c1, c2), r2: 1_048_576, c2: Math.max(c1, c2) };
  }
  if (/^\d+$/.test(a) && /^\d+$/.test(b)) {
    const r1 = Number(a), r2 = Number(b);
    return { r1: Math.min(r1, r2), c1: 1, r2: Math.max(r1, r2), c2: 16_384 };
  }
  return null;
}

export function overlaps(a: string, b: string): boolean {
  const x = parseRange(a);
  const y = parseRange(b);
  if (!x || !y) return false;
  return x.r1 <= y.r2 && y.r1 <= x.r2 && x.c1 <= y.c2 && y.c1 <= x.c2;
}

export interface Focus { sheet: string; range: string | null }

/** Regions touched by a focus (a sheet, or a range on a sheet). */
export function regionsInFocus(regions: StructureRegion[], focus: Focus | null): Set<string> {
  if (!focus) return new Set();
  return new Set(
    regions
      .filter((g) => g.sheet === focus.sheet && (focus.range === null || overlaps(g.range, focus.range)))
      .map((g) => g.region_id),
  );
}

export const CATEGORY_LABEL: Record<string, string> = {
  dashboard: 'Dashboard',
  data_input: 'Data input',
  configuration: 'Configuration',
  reference_data: 'Reference / lookup data',
  calculation_engine: 'Calculation engine',
  historical_records: 'Historical records / log',
  output: 'Output',
  reporting: 'Reporting',
  documentation: 'Documentation',
  hidden_operational: 'Hidden operational',
  unknown: 'Unclassified',
};

export const REGION_LABEL: Record<string, string> = {
  excel_table: 'Excel table (declared)',
  data_table: 'Data region',
  schedule_matrix: 'Schedule matrix',
  dashboard: 'Dashboard block',
  configuration: 'Configuration block',
  lookup: 'Lookup list',
  calculation: 'Calculation block',
  log: 'Log / records',
  documentation: 'Text / documentation',
  form: 'Form',
  unknown: 'Unclassified region',
};

export function pct(x: number): string {
  return `${Math.round(x * 100)} %`;
}

export function hiddenSheets(sheets: SheetStructure[]): SheetStructure[] {
  return sheets.filter((s) => s.state !== 'visible');
}

/** Feature rows for the compatibility matrix: what is present, and what WorkForge does with it. */
export interface FeatureRow { feature: string; present: string; handling: string; risk: 'none' | 'warn' | 'info' }

export function featureRows(f: Record<string, number | boolean | string>): FeatureRow[] {
  const n = (k: string) => Number(f[k] ?? 0);
  const rows: FeatureRow[] = [
    { feature: 'VBA macros', present: f.vba_project ? `yes (${n('vba_project_bytes').toLocaleString()} bytes)` : 'no', handling: 'Inventoried only. Never loaded, never executed.', risk: f.vba_project ? 'info' : 'none' },
    { feature: 'Structured Excel tables', present: String(n('excel_tables')), handling: 'Read as declared regions.', risk: 'none' },
    { feature: 'Charts / drawings / images', present: `${n('charts')} / ${n('drawings')} / ${n('images')}`, handling: 'Counted; not rendered or analysed.', risk: n('charts') + n('images') ? 'info' : 'none' },
    { feature: 'Shapes / text boxes / buttons (DrawingML), VML shapes', present: `${n('drawing_shapes') + n('drawing_groups') + n('drawing_connectors')} / ${n('vml_shapes')}`, handling: 'Counted; assigned macros are never run. A library save can drop shapes (see save preservation).', risk: n('drawing_shapes') + n('drawing_groups') + n('vml_shapes') ? 'warn' : 'none' },
    { feature: 'Pivot tables / caches', present: `${n('pivot_tables')} / ${n('pivot_caches')}`, handling: 'Counted; pivot contents are not analysed.', risk: n('pivot_tables') ? 'warn' : 'none' },
    { feature: 'Slicers / timelines', present: `${n('slicers')} / ${n('timelines')}`, handling: 'Counted only.', risk: n('slicers') + n('timelines') ? 'warn' : 'none' },
    { feature: 'External links', present: String(n('external_links')), handling: 'References to other workbooks are never resolved or opened.', risk: n('external_links') ? 'warn' : 'none' },
    { feature: 'Comments (legacy / threaded)', present: `${n('comments')} / ${n('threaded_comments')}`, handling: 'Counted.', risk: 'none' },
    { feature: 'OLE objects / ActiveX / form controls', present: `${n('ole_objects')} / ${n('activex_controls')} / ${n('form_controls')}`, handling: 'Counted; never activated.', risk: n('ole_objects') + n('activex_controls') ? 'warn' : 'none' },
    { feature: 'Custom XML parts', present: String(n('custom_xml_parts')), handling: 'Counted.', risk: 'none' },
    { feature: 'Merged ranges', present: String(n('merged_ranges')), handling: 'Used for region detection.', risk: 'none' },
    { feature: 'Data validations / conditional formats', present: `${n('data_validations')} / ${n('conditional_formats')}`, handling: 'Used as evidence for input areas.', risk: 'none' },
    { feature: 'Sheet / workbook protection', present: `${n('sheet_protection')} / ${f.workbook_protection ? 'yes' : 'no'}`, handling: 'Reported; never removed.', risk: 'none' },
    { feature: 'Calculation chain / recalc on open', present: `${f.calc_chain ? 'yes' : 'no'} / ${f.full_calc_on_load ? 'yes' : 'no'}`, handling: 'WorkForge does not recalculate formulas.', risk: f.full_calc_on_load ? 'info' : 'none' },
  ];
  return rows;
}
