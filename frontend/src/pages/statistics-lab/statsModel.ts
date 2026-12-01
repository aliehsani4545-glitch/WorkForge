/** Statistics Lab: analysis catalogue, form draft, validation into a StatisticsRequest, formatting. */
import type {
  Aggregation,
  AnalysisType,
  HypothesisTestKind,
  Period,
  StatColumn,
  StatisticsOptions,
  StatisticsRequest,
} from '@/api/statisticsTypes';

export type ColumnKind = 'numeric' | 'any' | 'categorical' | 'time';

export interface RoleSpec {
  label: string;
  min: number;
  max: number;
  kind: ColumnKind;
  hint?: string;
}

export type OptionKey =
  | 'alpha'
  | 'confidence'
  | 'outlier'
  | 'correlation'
  | 'multiple'
  | 'aggregations'
  | 'period'
  | 'test'
  | 'robust'
  | 'bins';

export interface AnalysisSpec {
  id: AnalysisType;
  label: string;
  description: string;
  variables: RoleSpec;
  groupBy?: RoleSpec;
  x?: RoleSpec & { required: boolean };
  predictors?: RoleSpec;
  options: OptionKey[];
}

export const ANALYSES: readonly AnalysisSpec[] = [
  {
    id: 'descriptive',
    label: 'Descriptive statistics',
    description: 'Mean, spread, quartiles, shape and a confidence interval for the mean of each numeric column.',
    variables: { label: 'Variables', min: 1, max: 50, kind: 'numeric' },
    options: ['confidence', 'bins'],
  },
  {
    id: 'distribution',
    label: 'Distribution fitting',
    description: 'Fits normal, log-normal, exponential, gamma, Weibull and uniform distributions; normality tests and a Q-Q plot.',
    variables: { label: 'Variable', min: 1, max: 1, kind: 'numeric' },
    options: ['alpha', 'bins'],
  },
  {
    id: 'frequency',
    label: 'Frequency analysis',
    description: 'Counts, shares and cumulative shares of each value; missing values listed separately.',
    variables: { label: 'Columns', min: 1, max: 10, kind: 'any' },
    options: ['bins'],
  },
  {
    id: 'aggregate',
    label: 'Aggregation (group by)',
    description: 'Statistics of value columns per group. A group with no usable value has no sum or mean (never 0).',
    variables: { label: 'Value columns', min: 0, max: 20, kind: 'numeric', hint: 'Leave empty to count rows per group.' },
    groupBy: { label: 'Group by', min: 1, max: 3, kind: 'any' },
    options: ['aggregations'],
  },
  {
    id: 'outliers',
    label: 'Outlier detection',
    description: 'Flags unusual values by IQR fences, MAD (modified z-score) or z-score. Flags are not proof of error.',
    variables: { label: 'Variables', min: 1, max: 50, kind: 'numeric' },
    options: ['outlier'],
  },
  {
    id: 'correlation',
    label: 'Correlation analysis',
    description: 'Pairwise Pearson, Spearman or Kendall correlation with p-values adjusted for multiple comparisons.',
    variables: { label: 'Variables', min: 2, max: 30, kind: 'numeric' },
    options: ['correlation', 'multiple', 'alpha', 'confidence'],
  },
  {
    id: 'trend',
    label: 'Trend analysis',
    description: 'Least-squares and Theil-Sen trend with the Mann-Kendall test, over a date, a number or row order.',
    variables: { label: 'Outcome', min: 1, max: 1, kind: 'numeric' },
    x: { label: 'Over (x axis)', min: 0, max: 1, kind: 'any', required: false, hint: 'Empty = row order.' },
    options: ['alpha', 'confidence'],
  },
  {
    id: 'timeseries',
    label: 'Time-series analysis',
    description: 'Resamples by period, then trend, seasonality (with two full cycles), autocorrelation and stationarity.',
    variables: { label: 'Value', min: 0, max: 1, kind: 'numeric', hint: 'Empty = count rows per period.' },
    x: { label: 'Time column', min: 1, max: 1, kind: 'time', required: true },
    options: ['period', 'alpha', 'confidence'],
  },
  {
    id: 'group_comparison',
    label: 'Group comparison',
    description: 'Compares an outcome between groups: Welch t / ANOVA or rank-based tests, chosen by checked assumptions, with effect sizes.',
    variables: { label: 'Outcome', min: 1, max: 1, kind: 'numeric' },
    groupBy: { label: 'Group column', min: 1, max: 1, kind: 'any' },
    options: ['alpha', 'confidence'],
  },
  {
    id: 'missing',
    label: 'Missing-data analysis',
    description: 'Missing values per column, patterns, co-occurrence and whether missingness relates to other values.',
    variables: { label: 'Columns', min: 0, max: 200, kind: 'any', hint: 'Empty = all columns.' },
    options: ['multiple', 'alpha'],
  },
  {
    id: 'quality_indicators',
    label: 'Statistical quality indicators',
    description: 'Completeness, validity, standard error, relative standard error and a reliability grade per column.',
    variables: { label: 'Columns', min: 1, max: 100, kind: 'any' },
    options: ['confidence', 'alpha'],
  },
  {
    id: 'hypothesis_test',
    label: 'Hypothesis test',
    description: 'One-sample, paired, chi-square independence or normality tests, each with its assumptions checked.',
    variables: { label: 'Variables', min: 1, max: 20, kind: 'any' },
    options: ['test', 'alpha', 'confidence'],
  },
  {
    id: 'regression',
    label: 'OLS regression',
    description: 'Ordinary least squares with diagnostics (heteroscedasticity, residual normality, autocorrelation, VIF, influence).',
    variables: { label: 'Outcome', min: 1, max: 1, kind: 'numeric' },
    predictors: { label: 'Predictors', min: 1, max: 20, kind: 'any', hint: 'Text columns are dummy-coded.' },
    options: ['robust', 'alpha', 'confidence'],
  },
];

export function getAnalysis(id: AnalysisType): AnalysisSpec {
  return ANALYSES.find((a) => a.id === id)!;
}

const TEST_VARIABLES: Record<HypothesisTestKind, RoleSpec> = {
  one_sample: { label: 'Variable', min: 1, max: 1, kind: 'numeric' },
  paired: { label: 'Paired variables (first - second)', min: 2, max: 2, kind: 'numeric' },
  chi_square: { label: 'Two categorical columns', min: 2, max: 2, kind: 'any' },
  normality: { label: 'Variables', min: 1, max: 20, kind: 'numeric' },
};

export function variableRole(spec: AnalysisSpec, test: HypothesisTestKind): RoleSpec {
  return spec.id === 'hypothesis_test' ? TEST_VARIABLES[test] : spec.variables;
}

export function columnFits(col: StatColumn, kind: ColumnKind): boolean {
  if (kind === 'any' || kind === 'categorical') return true;
  if (kind === 'time') return col.inferred_type === 'date' || col.inferred_type === 'datetime' || col.inferred_type === 'string';
  return col.numeric_count > 0 && col.inferred_type !== 'boolean';
}

export interface StatsDraft {
  analysis: AnalysisType;
  variables: string[];
  groupBy: string[];
  xColumn: string;
  predictors: string[];
  alpha: string;
  confidence: string;
  outlierMethod: StatisticsOptions['outlier_method'];
  outlierThreshold: string;
  correlationMethod: StatisticsOptions['correlation_method'];
  multipleComparison: StatisticsOptions['multiple_comparison'];
  aggregations: Aggregation[];
  period: Period;
  periodAggregation: StatisticsOptions['period_aggregation'];
  test: HypothesisTestKind;
  mu0: string;
  robustSe: boolean;
  bins: string;
}

export const DEFAULT_DRAFT: StatsDraft = {
  analysis: 'descriptive',
  variables: [],
  groupBy: [],
  xColumn: '',
  predictors: [],
  alpha: '0.05',
  confidence: '0.95',
  outlierMethod: 'iqr',
  outlierThreshold: '',
  correlationMethod: 'pearson',
  multipleComparison: 'holm',
  aggregations: ['count', 'mean', 'median', 'min', 'max'],
  period: 'month',
  periodAggregation: 'mean',
  test: 'one_sample',
  mu0: '0',
  robustSe: false,
  bins: '',
};

export type DraftErrors = Partial<Record<'variables' | 'groupBy' | 'xColumn' | 'predictors' | 'alpha' | 'confidence' | 'outlierThreshold' | 'mu0' | 'bins' | 'aggregations' | 'roles', string>>;

export type ParsedDraft = { ok: true; request: StatisticsRequest } | { ok: false; errors: DraftErrors };

function countError(role: RoleSpec, n: number): string | undefined {
  if (n < role.min || n > role.max) {
    if (role.min === role.max) return `Choose exactly ${role.min}.`;
    if (role.max >= 50) return `Choose at least ${role.min}.`;
    return `Choose between ${role.min} and ${role.max}.`;
  }
  return undefined;
}

function num(text: string): number | null {
  if (text.trim() === '') return null;
  const v = Number(text.replace(',', '.'));
  return Number.isFinite(v) ? v : Number.NaN;
}

/** Validates the draft into the exact request body (mirrors the backend role rules). */
export function parseDraft(draft: StatsDraft, fileId: string, tableId: string): ParsedDraft {
  const spec = getAnalysis(draft.analysis);
  const errors: DraftErrors = {};
  const vr = variableRole(spec, draft.test);
  const ve = countError(vr, draft.variables.length);
  if (ve) errors.variables = ve;
  const groupBy = spec.groupBy ? draft.groupBy : [];
  if (spec.groupBy) {
    const ge = countError(spec.groupBy, groupBy.length);
    if (ge) errors.groupBy = ge;
  }
  const x = spec.x && draft.xColumn ? draft.xColumn : null;
  if (spec.x?.required && !x) errors.xColumn = 'Choose a time column.';
  const predictors = spec.predictors ? draft.predictors : [];
  if (spec.predictors) {
    const pe = countError(spec.predictors, predictors.length);
    if (pe) errors.predictors = pe;
  }
  if (spec.id !== 'aggregate') {
    const other = new Set([...groupBy, ...predictors, ...(x ? [x] : [])]);
    const clash = draft.variables.filter((v) => other.has(v));
    if (clash.length) errors.roles = `A column cannot have two roles: ${clash.join(', ')}.`;
  }
  const alpha = num(draft.alpha);
  if (alpha === null || Number.isNaN(alpha) || alpha <= 0 || alpha >= 0.5) errors.alpha = 'Between 0 and 0.5.';
  const confidence = num(draft.confidence);
  if (confidence === null || Number.isNaN(confidence) || confidence <= 0.5 || confidence >= 1) errors.confidence = 'Between 0.5 and 1.';
  const thr = num(draft.outlierThreshold);
  if (thr !== null && (Number.isNaN(thr) || thr <= 0)) errors.outlierThreshold = 'A positive number, or empty for the default.';
  const mu0 = num(draft.mu0);
  if (mu0 === null || Number.isNaN(mu0)) errors.mu0 = 'A number.';
  const bins = num(draft.bins);
  if (bins !== null && (Number.isNaN(bins) || !Number.isInteger(bins) || bins < 2 || bins > 100)) errors.bins = 'A whole number 2-100, or empty.';
  if (draft.aggregations.length === 0) errors.aggregations = 'Choose at least one.';
  if (Object.keys(errors).length) return { ok: false, errors };
  return {
    ok: true,
    request: {
      file_id: fileId,
      table_id: tableId,
      analysis: draft.analysis,
      variables: draft.variables,
      group_by: groupBy,
      x_column: x,
      predictors,
      options: {
        alpha: alpha!,
        confidence: confidence!,
        outlier_method: draft.outlierMethod,
        outlier_threshold: thr,
        correlation_method: draft.correlationMethod,
        multiple_comparison: draft.multipleComparison,
        aggregations: draft.aggregations,
        period: draft.period,
        period_aggregation: draft.periodAggregation,
        distributions: ['norm', 'lognorm', 'expon', 'gamma', 'weibull_min', 'uniform'],
        test: draft.test,
        mu0: mu0!,
        robust_se: draft.robustSe,
        bins: bins,
        max_categories: 50,
      },
    },
  };
}

// ---------------------------------------------------------------- formatting
export function fmt(v: unknown, digits = 4): string {
  if (v === null || v === undefined) return 'n/a';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v !== 'number') return String(v);
  if (!Number.isFinite(v)) return 'n/a';
  if (Number.isInteger(v)) return v.toLocaleString('en-US');
  const abs = Math.abs(v);
  if (abs !== 0 && (abs < 1e-3 || abs >= 1e7)) return v.toExponential(2);
  return v.toLocaleString('en-US', { maximumSignificantDigits: digits > 0 ? Math.max(digits, 1) : 4, maximumFractionDigits: 6 });
}

export function fmtP(p: number | null | undefined): string {
  if (p === null || p === undefined || !Number.isFinite(p)) return 'n/a';
  return p < 1e-4 ? '< 0.0001' : p.toFixed(4);
}

export function fmtPct(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return 'n/a';
  return `${(v * 100).toFixed(1)}%`;
}

export function fmtCell(v: unknown, kind: string): string {
  if (v === null || v === undefined) return kind === 'text' ? '' : 'n/a';
  if (kind === 'p_value') return fmtP(v as number);
  if (kind === 'percent') return fmtPct(v as number);
  return fmt(v);
}

/** Epoch days -> ISO date (UTC). */
export function dayToDate(days: number): string {
  return new Date(Math.round(days * 86_400_000)).toISOString().slice(0, 10);
}
