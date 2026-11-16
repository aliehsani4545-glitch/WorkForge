/** Pure helpers for Data Studio: option parsing, labels, job-result guards. */
import type {
  CorrelationMethod,
  DataQualityRecord,
  DataQualityRequest,
  DatasetComparison,
  FindingClass,
  Job,
  OutlierMethodName,
  QualityFinding,
  Severity,
} from '@/api/types';
import type { BadgeTone } from '@/components/ui';

export const DRIFT_CAVEAT =
  'Drift tests flag a statistically significant difference, not proof of a data error. Large datasets make tiny differences significant; read the statistic and PSI too.';

export const OUTLIER_CAVEAT = 'Outliers are statistical, not proof of error: values outside the bounds may be legitimate.';

export const SEVERITIES: readonly Severity[] = ['critical', 'high', 'medium', 'low', 'info'];

export const SEVERITY_TONE: Record<Severity, BadgeTone> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: 'info',
  info: 'neutral',
};

export const CLASS_META: Record<FindingClass, { label: string; tone: BadgeTone; description: string }> = {
  confirmed: { label: 'confirmed', tone: 'danger', description: 'A fact computed exactly from the data.' },
  potential_problem: { label: 'potential problem', tone: 'warning', description: 'May indicate a problem; needs human judgement.' },
  heuristic: { label: 'heuristic', tone: 'info', description: 'Produced by a heuristic method; not proof of an error.' },
};

export const OUTLIER_DEFAULT_THRESHOLD: Record<OutlierMethodName, number> = { iqr: 1.5, mad: 3.5 };

export function sortFindings(findings: readonly QualityFinding[]): QualityFinding[] {
  return [...findings].sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity) || a.finding_id.localeCompare(b.finding_id));
}

export function countBySeverity(findings: readonly QualityFinding[]): Record<Severity, number> {
  const out: Record<Severity, number> = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
  for (const f of findings) out[f.severity] += 1;
  return out;
}

export function humanize(s: string): string {
  return s.replace(/_/g, ' ');
}

export function fmtNum(v: number | null | undefined, digits = 3): string {
  if (v === null || v === undefined) return 'n/a';
  if (!Number.isFinite(v)) return String(v);
  if (Number.isInteger(v)) return v.toLocaleString();
  const abs = Math.abs(v);
  if (abs !== 0 && (abs < 1e-3 || abs >= 1e7)) return v.toExponential(2);
  return v.toLocaleString(undefined, { maximumFractionDigits: digits });
}

export function fmtPct(fraction: number): string {
  if (!Number.isFinite(fraction)) return 'n/a';
  return `${(fraction * 100).toFixed(fraction > 0 && fraction < 0.001 ? 2 : 1)}%`;
}

export function fmtValue(v: unknown): string {
  if (v === null || v === undefined) return 'null';
  if (typeof v === 'string') return v;
  if (typeof v === 'number') return fmtNum(v);
  return JSON.stringify(v);
}

// ---------------------------------------------------------------- options
export interface QualityOptionsDraft {
  duplicateKeyColumns: string[];
  outlierMethod: OutlierMethodName;
  /** '' = engine default. */
  outlierThreshold: string;
  pearson: boolean;
  spearman: boolean;
  missingWarn: string;
  missingHigh: string;
}

export const DEFAULT_QUALITY_DRAFT: QualityOptionsDraft = {
  duplicateKeyColumns: [],
  outlierMethod: 'iqr',
  outlierThreshold: '',
  pearson: true,
  spearman: true,
  missingWarn: '0.05',
  missingHigh: '0.30',
};

export type QualityOptionErrors = Partial<Record<'outlierThreshold' | 'missingWarn' | 'missingHigh', string>>;

export type ParsedQualityOptions =
  | { ok: true; request: Omit<DataQualityRequest, 'table_id'> }
  | { ok: false; errors: QualityOptionErrors };

function parseFraction(raw: string): number | null {
  const t = raw.trim();
  if (t === '') return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

export function parseQualityOptions(d: QualityOptionsDraft): ParsedQualityOptions {
  const errors: QualityOptionErrors = {};
  let threshold: number | null = null;
  if (d.outlierThreshold.trim() !== '') {
    const n = Number(d.outlierThreshold.trim());
    if (!Number.isFinite(n) || n <= 0) errors.outlierThreshold = 'Must be a number greater than 0 (or empty for the default).';
    else threshold = n;
  }
  const warn = parseFraction(d.missingWarn);
  const high = parseFraction(d.missingHigh);
  if (warn === null || warn < 0 || warn > 1) errors.missingWarn = 'Must be a fraction between 0 and 1.';
  if (high === null || high < 0 || high > 1) errors.missingHigh = 'Must be a fraction between 0 and 1.';
  if (!errors.missingWarn && !errors.missingHigh && warn !== null && high !== null && warn > high)
    errors.missingHigh = 'Must be at least the warning fraction.';
  if (Object.keys(errors).length > 0) return { ok: false, errors };
  const methods: CorrelationMethod[] = [];
  if (d.pearson) methods.push('pearson');
  if (d.spearman) methods.push('spearman');
  return {
    ok: true,
    request: {
      duplicate_key_columns: [...d.duplicateKeyColumns],
      outlier_method: d.outlierMethod,
      outlier_threshold: threshold,
      correlation_methods: methods,
      missing_warn_fraction: warn!,
      missing_high_fraction: high!,
    },
  };
}

/** Draft that reproduces the request stored with a record. */
export function draftFromRecord(r: DataQualityRecord): QualityOptionsDraft {
  return {
    duplicateKeyColumns: [...r.request.duplicate_key_columns],
    outlierMethod: r.request.outlier_method,
    outlierThreshold: r.request.outlier_threshold === null ? '' : String(r.request.outlier_threshold),
    pearson: r.request.correlation_methods.includes('pearson'),
    spearman: r.request.correlation_methods.includes('spearman'),
    missingWarn: String(r.request.missing_warn_fraction),
    missingHigh: String(r.request.missing_high_fraction),
  };
}

// ---------------------------------------------------------------- keys and job results
const SEP = '\u0000';

export function tableKey(fileId: string, tableId: string): string {
  return `${fileId}${SEP}${tableId}`;
}

export function splitTableKey(key: string): { fileId: string; tableId: string } {
  const i = key.indexOf(SEP);
  return { fileId: key.slice(0, i), tableId: key.slice(i + 1) };
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** The comparison stored as `Job.result`, or null when the shape is unexpected. */
export function comparisonFromJob(job: Job): DatasetComparison | null {
  const r = job.result;
  if (!isObj(r)) return null;
  if (!Array.isArray(r.drift) || !Array.isArray(r.columns_added) || !Array.isArray(r.columns_removed) || !Array.isArray(r.findings)) return null;
  return r as unknown as DatasetComparison;
}

export function outlierMethodLabel(method: OutlierMethodName, threshold: number): string {
  return method === 'iqr' ? `IQR fences, k = ${threshold}` : `MAD modified z-score, |z| > ${threshold}`;
}
