/** Project risk register (GET /projects/{p}/risk-register). Mirrors backend app/engines/risk_register.py. */
export type RiskSource = 'workbook_structure' | 'data_quality' | 'scheduling' | 'review' | 'analysis_results';
export type RiskBasis = 'confirmed' | 'potential' | 'information';
export type RiskSeverity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export interface RiskEntry {
  key: string;
  source: RiskSource;
  source_ref: string;
  item_ref: string;
  file_id: string | null;
  title: string;
  severity: RiskSeverity;
  basis: RiskBasis;
  evidence: string[];
  affected: string[];
  consequence: string | null;
  next_step: string | null;
  recorded_at: string | null;
}

export interface CoverageItem {
  source: RiskSource;
  analysed: number;
  not_analysed: string[];
  note: string | null;
}

export interface RiskRegister {
  project_id: string;
  generated_at: string;
  entries: RiskEntry[];
  counts_by_severity: Record<string, number>;
  counts_by_basis: Record<string, number>;
  counts_by_source: Record<string, number>;
  coverage: CoverageItem[];
  method: string;
}
