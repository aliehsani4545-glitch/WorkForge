/**
 * Test-only Rule Engine fixtures shaped like backend/app/models/rules.py
 * Pydantic dumps (defaults and nulls present). Never imported by application code.
 */
import type { Rule, RuleCreate, RuleRun, RuleTemplate } from '@/api/types';

import { PROJECT } from './fileFixtures';

const col = (name: string) => ({ type: 'column' as const, name });

export const MAX_DURATION_TEMPLATE: RuleTemplate = {
  template_id: 'max_duration_hours',
  name: 'Maximum duration (hours)',
  description: 'The time between a start and an end must not exceed a number of hours.',
  parameters_schema: { type: 'object' },
  example: {
    name: 'Shift at most 12 hours',
    description: '',
    binding: { file_id: 'fil_example', table_id: 'data' },
    constraint: 'hard',
    priority: 100,
    severity: 'medium',
    weight: 1,
    enabled: true,
    tags: [],
    body: {
      kind: 'row',
      when: null,
      condition: {
        type: 'compare',
        op: 'le',
        left: { type: 'function', name: 'hours_between', args: [col('Shift Start'), col('Shift End')] },
        right: { type: 'literal', value: 12, value_type: 'auto' },
        upper: null,
        case_sensitive: true,
      },
    },
  },
};

export const ALLOWED_VALUES_TEMPLATE: RuleTemplate = {
  template_id: 'allowed_values',
  name: 'Allowed values',
  description: 'Values must come from a fixed list.',
  parameters_schema: { type: 'object' },
  example: {
    name: 'Valid status',
    description: '',
    binding: { file_id: 'fil_example', table_id: 'data' },
    constraint: 'hard',
    priority: 100,
    severity: 'medium',
    weight: 1,
    enabled: true,
    tags: [],
    body: {
      kind: 'row',
      when: null,
      condition: {
        type: 'compare',
        op: 'in',
        left: col('Status'),
        right: { type: 'literal', value: ['Active', 'On leave', 'Terminated'], value_type: 'auto' },
        upper: null,
        case_sensitive: false,
      },
    },
  },
};

export const MAX_PER_GROUP_TEMPLATE: RuleTemplate = {
  template_id: 'max_per_group',
  name: 'Maximum total per group',
  description: 'The sum of a column per group must not exceed a limit.',
  parameters_schema: { type: 'object' },
  example: {
    name: 'Max 40 hours per employee',
    description: '',
    binding: { file_id: 'fil_example', table_id: 'data' },
    constraint: 'soft',
    priority: 100,
    severity: 'medium',
    weight: 2,
    enabled: true,
    tags: [],
    body: { kind: 'aggregate', when: null, group_by: ['Employee'], aggregate: 'sum', column: 'Hours', op: 'le', value: 40 },
  },
};

export const TEMPLATES: RuleTemplate[] = [MAX_DURATION_TEMPLATE, ALLOWED_VALUES_TEMPLATE, MAX_PER_GROUP_TEMPLATE];

export function rule(over: Partial<Rule> = {}): Rule {
  const base: RuleCreate = MAX_DURATION_TEMPLATE.example;
  return {
    ...(base as Required<RuleCreate>),
    binding: { file_id: 'pfl_0000000000000001', table_id: 'data' },
    id: 'rul_0000000000000001',
    project_id: PROJECT.id,
    version: 1,
    created_at: '2026-11-15T10:00:00Z',
    updated_at: '2026-11-15T10:00:00Z',
    explanation: 'Every row: hours between Shift Start and Shift End is at most 12.',
    ...over,
  };
}

export function ruleRun(over: Partial<RuleRun> = {}): RuleRun {
  return {
    run_id: 'run_0000000000000001',
    project_id: PROJECT.id,
    created_at: '2026-11-15T11:00:00Z',
    results: [
      {
        rule_id: 'rul_a',
        rule_version: 2,
        rule_name: 'Shift at most 12 hours',
        constraint: 'hard',
        severity: 'high',
        status: 'violated',
        evaluated_count: 40,
        violation_count: 2,
        penalty: 0,
        violations: [
          { row_index: 4, group: null, values: { 'Shift Start': '22:00', 'Shift End': '12:00' } },
          { row_index: 9, group: null, values: { 'Shift Start': '06:00', 'Shift End': '23:00' } },
        ],
        violations_truncated: false,
        explanation: 'Every row: hours between Shift Start and Shift End is at most 12.',
        error: null,
        elapsed_ms: 3.2,
      },
      {
        rule_id: 'rul_b',
        rule_version: 1,
        rule_name: 'Max 40 hours per employee',
        constraint: 'soft',
        severity: 'medium',
        status: 'passed',
        evaluated_count: 8,
        violation_count: 0,
        penalty: 0,
        violations: [],
        violations_truncated: false,
        explanation: 'For each Employee: sum of Hours is at most 40.',
        error: null,
        elapsed_ms: 1.1,
      },
      {
        rule_id: 'rul_c',
        rule_version: 1,
        rule_name: 'Department exists',
        constraint: 'hard',
        severity: 'medium',
        status: 'error',
        evaluated_count: 0,
        violation_count: 0,
        penalty: 0,
        violations: [],
        violations_truncated: false,
        explanation: 'Department must exist in Departments.Name.',
        error: { code: 'grant_file_missing', message: 'The reference file is missing.' },
        elapsed_ms: 0.4,
      },
    ],
    hard_violations: 2,
    soft_penalty: 0,
    rules_passed: 1,
    rules_violated: 1,
    rules_errored: 1,
    data_fingerprints: { pfl_0000000000000001: 'cd'.repeat(32) },
    ...over,
  };
}
