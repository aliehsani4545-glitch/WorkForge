/** Mirrors backend/app/models/results.py: the shared results index of all analytical modules. */

export type ResultStatus = 'completed' | 'partial' | 'infeasible' | 'not_computable' | 'failed' | 'cancelled';
export type MetricBasis = 'measured' | 'calculated' | 'estimated' | 'simulated' | 'optimised' | 'bound' | 'assumed';
export type Direction = 'higher_is_better' | 'lower_is_better' | 'neutral';
export type FindingClass = 'fact' | 'calculation' | 'assumption' | 'inference' | 'recommendation' | 'unverified' | 'limitation';
export type Severity = 'info' | 'low' | 'medium' | 'high' | 'critical';

export interface EvidenceRef {
  kind: string;
  ref: string;
  detail?: string | null;
}

export interface Metric {
  key: string;
  label: string;
  /** null = not computable (never shown as 0). */
  value: number | string | boolean | null;
  unit?: string | null;
  basis: MetricBasis;
  direction: Direction;
  group?: string | null;
  note?: string | null;
}

export interface Finding {
  id: string;
  finding_class: FindingClass;
  severity: Severity;
  statement: string;
  evidence: EvidenceRef[];
}

export interface InputRef {
  kind: string;
  ref: string;
  fingerprint?: string | null;
  label?: string | null;
}

export interface Provenance {
  inputs: InputRef[];
  parameters: Record<string, unknown>;
  seed?: number | null;
  engine: string;
  engine_version: string;
  deterministic: boolean;
  input_fingerprint: string;
}

export interface AnalysisResult {
  id: string;
  project_id: string;
  created_at: string;
  module: string;
  kind: string;
  title: string;
  status: ResultStatus;
  status_explanation?: string | null;
  quality?: string | null;
  summary?: string | null;
  provenance: Provenance;
  metrics: Metric[];
  findings: Finding[];
}

export interface AnalysisResultSummary {
  id: string;
  module: string;
  kind: string;
  title: string;
  status: ResultStatus;
  quality: string | null;
  created_at: string;
  input_fingerprint: string;
  metric_count: number;
  finding_count: number;
}

export interface AnalysisResultWithPayload<P = Record<string, unknown>> {
  result: AnalysisResult;
  payload: P;
}
