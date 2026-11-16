/**
 * Test-only Data Intelligence fixtures shaped like backend/app/models/data_quality.py
 * (Pydantic dumps: every field present). Never imported by application code.
 */
import type { CorrelationMatrix, DataQualityRecord, DataQualityReport, DatasetComparison, QualityFinding } from '@/api/types';

import { PROJECT } from './fileFixtures';

export function finding(over: Partial<QualityFinding> = {}): QualityFinding {
  return {
    finding_id: 'DQ-missing-Salary',
    category: 'missing_values',
    severity: 'high',
    finding_class: 'confirmed',
    columns: ['Salary'],
    claim: 'Salary is missing in 12 of 40 rows (30.0%).',
    method: 'Null count / row count; high when fraction >= 0.30 (missing_high_fraction).',
    evidence: { null_count: 12 },
    ...over,
  };
}

export const CORR: CorrelationMatrix = {
  method: 'pearson',
  columns: ['Hours', 'Salary', 'Const'],
  matrix: [
    [1, 0.42, null],
    [0.42, 1, null],
    [null, null, null],
  ],
  pair_counts: [
    [40, 28, 40],
    [28, 28, 28],
    [40, 28, 40],
  ],
};

export function qualityReport(over: Partial<DataQualityReport> = {}): DataQualityReport {
  return {
    table_id: 'data',
    row_count: 40,
    column_count: 3,
    columns: [
      {
        name: 'Hours',
        inferred_type: 'float',
        row_count: 40,
        null_count: 0,
        null_fraction: 0,
        distinct_count: 20,
        unique_fraction: 0.5,
        numeric: {
          count: 40,
          mean: 7.5,
          std: 2.1,
          min: 1,
          p25: 6,
          median: 8,
          p75: 9,
          max: 30,
          skewness: 2.4,
          kurtosis: 6.1,
          zero_count: 0,
          negative_count: 0,
          non_finite_count: 0,
        },
        histogram: [
          { lower: 0, upper: 10, count: 30 },
          { lower: 10, upper: 20, count: 0 },
          { lower: 20, upper: 30, count: 10 },
        ],
        top_values: null,
        min_length: null,
        max_length: null,
        date_min: null,
        date_max: null,
      },
    ],
    missing_patterns: [{ columns_missing: ['Salary'], row_count: 12 }],
    complete_row_count: 28,
    duplicates: { key_columns: [], duplicate_row_count: 2, group_count: 1, groups: [{ key: { Hours: 8 }, row_indices: [3, 9, 17], count: 3 }], groups_truncated: false },
    outliers: [
      {
        column: 'Hours',
        method: { method: 'iqr', threshold: 1.5 },
        lower_bound: 1.5,
        upper_bound: 13.5,
        outlier_count: 1,
        outlier_row_indices: [12],
        indices_truncated: false,
        example_values: [30],
      },
    ],
    correlations: [CORR, { ...CORR, method: 'spearman' }],
    category_variants: [],
    findings: [
      finding(),
      finding({
        finding_id: 'DQ-outliers-Hours',
        category: 'outliers',
        severity: 'low',
        finding_class: 'heuristic',
        columns: ['Hours'],
        claim: '1 value of Hours lies outside the IQR fences.',
        method: 'Tukey IQR fences with k = 1.5 (Q1 - k*IQR, Q3 + k*IQR).',
      }),
      finding({
        finding_id: 'DQ-variants-Dept',
        category: 'category_inconsistency',
        severity: 'medium',
        finding_class: 'potential_problem',
        columns: ['Dept'],
        claim: '"Sales" and "sales " differ only by case/whitespace.',
        method: 'Case-fold and collapse whitespace, then group.',
      }),
    ],
    thresholds: { missing_warn_fraction: 0.05, iqr_k: 1.5 },
    diagnostics: [],
    elapsed_ms: 12.5,
    engine_version: '1.0',
    ...over,
  };
}

export function qualityRecord(over: Partial<DataQualityRecord> = {}): DataQualityRecord {
  return {
    quality_id: 'dqr_0000000000000001',
    project_id: PROJECT.id,
    file_id: 'pfl_0000000000000001',
    table_id: 'data',
    created_at: '2026-11-15T10:00:00Z',
    sha256: 'ab'.repeat(32),
    request: {
      table_id: 'data',
      duplicate_key_columns: [],
      outlier_method: 'iqr',
      outlier_threshold: null,
      correlation_methods: ['pearson', 'spearman'],
      missing_warn_fraction: 0.05,
      missing_high_fraction: 0.3,
    },
    report: qualityReport(),
    ...over,
  };
}

export function comparison(over: Partial<DatasetComparison> = {}): DatasetComparison {
  return {
    baseline_table: 'jan.csv:data',
    current_table: 'feb.csv:data',
    baseline_rows: 100,
    current_rows: 120,
    columns_added: ['Bonus'],
    columns_removed: [],
    type_changes: [{ column: 'Hours', baseline: 'integer', current: 'float' }],
    drift: [
      {
        column: 'Hours',
        kind: 'numeric',
        test: 'ks_2samp',
        statistic: 0.31,
        p_value: 0.0004,
        psi: 0.22,
        baseline_summary: {},
        current_summary: {},
        note: null,
      },
    ],
    alpha: 0.05,
    findings: [],
    diagnostics: [],
    ...over,
  };
}
