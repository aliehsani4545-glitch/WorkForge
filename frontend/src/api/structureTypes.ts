/** Deep workbook structure contracts (mirror of backend app/models/workbook_structure.py). */

export type CellStateName =
  | 'empty' | 'literal' | 'formula_cached' | 'formula_missing_cache' | 'formula_error' | 'formula_unresolved' | 'formula_unsupported';

export type RegionType =
  | 'excel_table' | 'data_table' | 'schedule_matrix' | 'dashboard' | 'configuration' | 'lookup' | 'calculation'
  | 'log' | 'documentation' | 'form' | 'unknown';

export type SheetCategory =
  | 'dashboard' | 'data_input' | 'configuration' | 'reference_data' | 'calculation_engine' | 'historical_records'
  | 'output' | 'reporting' | 'documentation' | 'hidden_operational' | 'unknown';

export interface StructureEvidence { kind: string; detail: string; weight: number }
export interface StructureClassification { category: string; confidence: number; evidence: StructureEvidence[] }
export type CellStateCounts = Record<CellStateName, number>;

export interface ColumnInfo {
  column: string;
  header: string | null;
  dominant_type: string;
  type_counts: Record<string, number>;
  unknown_count: number;
}

export interface StructureRegion {
  region_id: string;
  sheet: string;
  range: string;
  detection: 'declared' | 'detected';
  type: RegionType;
  labels: string[];
  confidence: number;
  needs_review: boolean;
  alternatives: StructureClassification[];
  evidence: StructureEvidence[];
  uncertainties: string[];
  header_row: number | null;
  columns: ColumnInfo[];
  cell_states: CellStateCounts;
  referenced_by_formulas: number;
  references_out: number;
  title: string | null;
}

export interface FormulaFamily {
  family_id: string;
  sheet: string;
  normalized: string;
  example_cell: string;
  example_formula: string;
  cell_count: number;
  ranges: string[];
  functions: string[];
  complexity: number;
  nesting_depth: number;
  cells_scanned_per_eval: number;
  target_sheets: string[];
}

export interface DependencyEdge {
  precedent_sheet: string;
  dependent_sheet: string;
  reference_count: number;
  formula_cells: number;
  precedent_ranges: string[];
  dependent_ranges: string[];
  example_cell: string;
  example_formula: string;
  precedent_regions: string[];
  dependent_regions: string[];
}

export interface PropagationPath { sheets: string[]; explanation: string; weakest_edge_references: number }
export interface SheetCycle { sheets: string[]; note: string }
export interface CellRoleCounts { input: number; intermediate: number; output: number; unreferenced_literal: number }

export interface SheetStructure {
  name: string;
  state: 'visible' | 'hidden' | 'veryHidden';
  used_range: string | null;
  classifications: StructureClassification[];
  primary_category: SheetCategory;
  regions: string[];
  cell_states: CellStateCounts;
  cell_roles: CellRoleCounts;
  formula_count: number;
  formula_family_count: number;
  merged_range_count: number;
  largest_merged_cells: number;
  data_validation_count: number;
  conditional_format_count: number;
  chart_count: number;
  excel_table_count: number;
  freeze_panes: string | null;
  autofilter: string | null;
  print_area: string | null;
  inbound_references: number;
  outbound_references: number;
  unknown_downstream_formulas: number;
}

export interface MissingCacheImpact {
  missing_cache_cells: number;
  /** Formula cells whose cached result is empty text (a known value). null/absent: older record, counted as missing. */
  empty_text_cells?: number | null;
  affected_downstream_formulas: number;
  affected_by_sheet: Record<string, number>;
  rounds: number;
  complete: boolean;
  explanation: string;
  recalculation: string;
}

export interface StructureRisk {
  risk_id: string;
  kind: 'confirmed_issue' | 'potential_risk' | 'information';
  severity: 'critical' | 'high' | 'medium' | 'low' | 'informational';
  title: string;
  evidence: string[];
  affected: { sheet: string; range: string }[];
  consequence: string;
  count: number;
}

export interface BuiltInName { name: string; sheet: string | null; value: string }

export interface FeatureInventory {
  sheets: number;
  hidden_sheets: number;
  very_hidden_sheets: number;
  defined_names_user: number;
  defined_names_builtin: number;
  excel_tables: number;
  charts: number;
  drawings: number;
  drawing_frames: number;
  drawing_pictures: number;
  drawing_shapes: number;
  drawing_groups: number;
  drawing_connectors: number;
  vml_shapes: number;
  images: number;
  pivot_tables: number;
  pivot_caches: number;
  slicers: number;
  timelines: number;
  external_links: number;
  comments: number;
  threaded_comments: number;
  vba_project: boolean;
  vba_project_bytes: number;
  ole_objects: number;
  activex_controls: number;
  form_controls: number;
  custom_xml_parts: number;
  printer_settings: number;
  calc_chain: boolean;
  full_calc_on_load: boolean;
  merged_ranges: number;
  data_validations: number;
  conditional_formats: number;
  sheet_protection: number;
  workbook_protection: boolean;
  [extra: string]: number | boolean | string;
}

export interface WorkbookStructure {
  file_name: string;
  sha256: string;
  sheets: SheetStructure[];
  regions: StructureRegion[];
  formula_families: FormulaFamily[];
  formula_family_total: number;
  dependency_edges: DependencyEdge[];
  propagation_paths: PropagationPath[];
  sheet_cycles: SheetCycle[];
  cell_level_cycles_verified: 'none_found' | 'found' | 'not_analysed';
  missing_cache: MissingCacheImpact;
  risks: StructureRisk[];
  builtin_names: BuiltInName[];
  features: FeatureInventory;
  cell_states: CellStateCounts;
  timings_ms: Record<string, number>;
  limitations: string[];
  /** Absent in analyses made before dynamic reference resolution existed. */
  dynamic_references?: DynamicReferenceReport | null;
  engine_version: string;
}

export interface ResolvedDynamicRef { cell: string; function: 'INDIRECT' | 'OFFSET' | 'NAME'; expression: string; target: string; basis: 'dynamic_literal' | 'defined_name' }
export interface UnresolvedDynamicRef { cell: string; function: 'INDIRECT' | 'OFFSET'; reason: string; expression: string }
export interface DynamicEdge { precedent_sheet: string; dependent_sheet: string; reference_count: number; basis: 'dynamic_literal' | 'defined_name' }
/** INDIRECT/OFFSET and defined names resolved only when every input is a literal; kept apart from dependency_edges. */
export interface DynamicReferenceReport {
  formulas_examined: number;
  resolved: number;
  unresolved: number;
  unresolved_reasons: Record<string, number>;
  defined_name_references: number;
  resolved_examples: ResolvedDynamicRef[];
  unresolved_examples: UnresolvedDynamicRef[];
  additional_sheet_edges: DynamicEdge[];
}

export interface FeatureCheck { feature: string; before: string; after: string; status: 'preserved' | 'lost' | 'changed' | 'not_present' }

export interface FeaturePreservation {
  library: string;
  keep_vba: boolean;
  checks: FeatureCheck[];
  dropped_parts: string[];
  dropped_part_count: number;
  formulas_compared: number;
  formulas_changed: number;
  values_compared: number;
  values_changed: number;
  empty_text_cells_dropped: number;
  safe_to_save_with_library: boolean;
  summary: string;
  seconds: number;
}

export interface WorkbookStructureRecord {
  structure_id: string;
  file_id: string;
  project_id: string;
  created_at: string;
  sha256: string;
  structure: WorkbookStructure;
  preservation?: FeaturePreservation | null;
  preservation_error?: string | null;
}
