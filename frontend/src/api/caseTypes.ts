/** Analytical cases (/projects/{p}/cases). Mirrors backend app/models/cases.py. */
export type CaseRefKind = 'file' | 'table' | 'schedule_model' | 'simulation_model' | 'optimization_model' | 'result' | 'review_import';
export type RefStatus = 'present' | 'changed' | 'missing';

export interface CaseRefIn {
  kind: CaseRefKind;
  ref: string;
  table_id?: string | null;
  role?: string | null;
}

export interface CaseRef extends CaseRefIn {
  label: string;
  fingerprint: string | null;
}

export interface CaseVersion {
  id: string;
  case_id: string;
  version: number;
  parent_id: string | null;
  created_at: string;
  note: string;
  content_hash: string;
  refs: CaseRef[];
}

export interface CaseVersionSummary {
  id: string;
  version: number;
  parent_id: string | null;
  created_at: string;
  note: string;
  content_hash: string;
  ref_count: number;
}

export interface Case {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
  latest_version: number;
  archived: boolean;
}

export interface CaseCreate {
  name: string;
  description?: string;
  refs?: CaseRefIn[];
  note?: string;
}

export interface CaseUpdate {
  name?: string | null;
  description?: string | null;
  archived?: boolean | null;
}

export interface CaseVersionCreate {
  refs: CaseRefIn[];
  note: string;
  expected_version?: number | null;
}

export interface ResolvedRef {
  ref: CaseRef;
  status: RefStatus;
  current_label: string | null;
  current_fingerprint: string | null;
  explanation: string;
}

export interface CaseDetail {
  case: Case;
  version: CaseVersion;
  resolved: ResolvedRef[];
  counts: Record<string, number>;
  versions: CaseVersionSummary[];
}
