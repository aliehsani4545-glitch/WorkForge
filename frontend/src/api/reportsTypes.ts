/** Mirrors backend/app/models/reports.py (Report Studio). */
import type { Direction, FindingClass, InputRef, MetricBasis, ResultStatus, Severity } from './resultsTypes';

export type { ReportFormat } from '@shared/contracts/bridge';

// ---------------------------------------------------------------- definition (editable)
export interface TextSection {
  type: 'text';
  id?: string | null;
  heading?: string | null;
  /** User-written text, always rendered as plain text. */
  body: string;
}

export interface ResultSection {
  type: 'result';
  id?: string | null;
  heading?: string | null;
  result_id: string;
  include_metrics: boolean;
  include_findings: boolean;
  include_provenance: boolean;
}

export interface ResultsTableSection {
  type: 'results_table';
  id?: string | null;
  heading?: string | null;
  result_ids: string[];
  metric_keys?: string[] | null;
}

export interface MethodologySection {
  type: 'methodology';
  id?: string | null;
  heading?: string | null;
}

export type ReportSection = TextSection | ResultSection | ResultsTableSection | MethodologySection;
export type SectionType = ReportSection['type'];

export interface ReportDefinitionCreate {
  title: string;
  description: string;
  audience: string;
  sections: ReportSection[];
}

export interface ReportDefinitionUpdate extends ReportDefinitionCreate {
  expected_version?: number | null;
}

export interface ReportDefinition extends ReportDefinitionCreate {
  id: string;
  project_id: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ReportSummary {
  id: string;
  title: string;
  audience: string;
  section_count: number;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ReportDeleted {
  status: 'deleted';
}

// ---------------------------------------------------------------- resolved model (preview)
export interface ResolvedMetric {
  key: string;
  label: string;
  value: number | string | boolean | null;
  display: string;
  computable: boolean;
  not_computable_reason: string | null;
  unit: string | null;
  basis: MetricBasis;
  direction: Direction;
  group: string | null;
  note: string | null;
}

export interface ReportMetricRow extends ResolvedMetric {
  result_id: string;
  module: string;
}

export interface ResolvedFinding {
  id: string;
  finding_class: FindingClass;
  severity: Severity;
  statement: string;
  evidence: string[];
}

export interface FindingGroup {
  finding_class: FindingClass;
  label: string;
  description: string;
  findings: ResolvedFinding[];
  omitted: number;
}

export interface ResolvedProvenance {
  engine: string;
  engine_version: string;
  deterministic: boolean;
  seed: number | null;
  input_fingerprint: string;
  parameters: Record<string, unknown>;
  parameters_text: string;
  inputs: InputRef[];
}

export interface ResultHeader {
  id: string;
  module: string;
  kind: string;
  title: string;
  status: ResultStatus;
  status_explanation: string | null;
  quality: string | null;
  summary: string | null;
  created_at: string;
}

export interface ResolvedTextSection {
  type: 'text';
  id: string;
  heading: string;
  body: string;
}

export interface ResolvedResultSection {
  type: 'result';
  id: string;
  heading: string;
  result_id: string;
  missing: boolean;
  missing_reason: string | null;
  result: ResultHeader | null;
  include_metrics: boolean;
  include_findings: boolean;
  include_provenance: boolean;
  metrics: ResolvedMetric[];
  metrics_omitted: number;
  finding_groups: FindingGroup[];
  provenance: ResolvedProvenance | null;
}

export interface ComparisonColumn {
  result_id: string;
  title: string | null;
  module: string | null;
  missing: boolean;
}

export interface ComparisonCell {
  present: boolean;
  value: number | string | boolean | null;
  display: string;
}

export interface ComparisonRow {
  key: string;
  label: string;
  unit: string | null;
  basis: MetricBasis | null;
  comparable: boolean;
  reason: string | null;
  cells: ComparisonCell[];
}

export interface ResolvedResultsTableSection {
  type: 'results_table';
  id: string;
  heading: string;
  columns: ComparisonColumn[];
  rows: ComparisonRow[];
  rows_omitted: number;
  comparable: boolean;
  notes: string[];
}

export interface MethodologyEntry {
  result_id: string;
  title: string;
  module: string;
  kind: string;
  created_at: string;
  status: ResultStatus;
  quality: string | null;
  provenance: ResolvedProvenance;
}

export interface ResolvedMethodologySection {
  type: 'methodology';
  id: string;
  heading: string;
  entries: MethodologyEntry[];
  missing_result_ids: string[];
  notes: string[];
}

export type ResolvedSection = ResolvedTextSection | ResolvedResultSection | ResolvedResultsTableSection | ResolvedMethodologySection;

export interface ResolvedReportInfo {
  id: string;
  title: string;
  description: string;
  audience: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ResolvedReport {
  schema_version: 'workforge.report/1';
  engine_version: string;
  generated_at: string;
  project_id: string;
  project_name: string;
  report: ResolvedReportInfo;
  sections: ResolvedSection[];
  included_result_ids: string[];
  missing_result_ids: string[];
  metric_table: ReportMetricRow[];
  metric_table_omitted: number;
  notes: string[];
}
