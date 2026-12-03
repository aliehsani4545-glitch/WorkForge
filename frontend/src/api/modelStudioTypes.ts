/** Mirrors backend/app/models/model_studio.py: Model Studio workflows, validation, catalogue and runs. */
import type { ErrorBody } from './types';

export type ParameterType = 'file' | 'table' | 'column' | 'columns' | 'number' | 'integer' | 'string' | 'boolean';

export interface WorkflowParameter {
  name: string;
  label?: string;
  type: ParameterType;
  /** null = required (a run must set it). */
  default?: unknown;
  description?: string;
}

export interface ParameterBinding {
  source: 'parameter';
  target: string;
  parameter: string;
}

export interface StepOutputBinding {
  source: 'step_output';
  target: string;
  step: string;
  output: string;
}

export interface StepMetricBinding {
  source: 'step_metric';
  target: string;
  step: string;
  metric_key: string;
}

export type Binding = ParameterBinding | StepOutputBinding | StepMetricBinding;

export interface WorkflowStep {
  id: string;
  title?: string;
  operation: string;
  params?: Record<string, unknown>;
  bindings?: Binding[];
  after?: string[];
}

export interface WorkflowBody {
  name: string;
  description?: string;
  parameters?: WorkflowParameter[];
  steps: WorkflowStep[];
}

export interface Workflow extends WorkflowBody {
  id: string;
  project_id: string;
  version: number;
  template_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowSummary {
  id: string;
  name: string;
  description: string;
  version: number;
  step_count: number;
  template_id: string | null;
  updated_at: string;
  last_run_status: string | null;
  last_run_at: string | null;
}

export interface ValidationIssue {
  step_id: string | null;
  field: string | null;
  code: string;
  message: string;
}

export interface WorkflowValidation {
  valid: boolean;
  issues: ValidationIssue[];
  notes: ValidationIssue[];
}

export type RecordKind = 'result' | 'quality_record' | 'rule_run' | 'schedule_run' | 'xray_record';

export interface OperationOutput {
  name: string;
  kind: 'result_id' | 'record_id' | 'columns' | 'value';
  description: string;
}

export interface OperationInfo {
  id: string;
  module: string;
  label: string;
  description: string;
  record_kind: RecordKind;
  outputs: OperationOutput[];
  params_schema: Record<string, unknown>;
  default_params: Record<string, unknown>;
}

export interface TemplateInfo {
  id: string;
  name: string;
  description: string;
  data_flow: string[];
  workflow: WorkflowBody;
}

export interface FromTemplateRequest {
  template_id: string;
  name?: string | null;
}

export type RunStatus = 'running' | 'completed' | 'partial' | 'failed' | 'cancelled';
export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'cancelled';

export interface StepOutputRef {
  kind: RecordKind;
  ref: string;
}

export interface StepRun {
  step_id: string;
  title: string;
  operation: string;
  module: string;
  status: StepStatus;
  depends_on: string[];
  started_at: string | null;
  finished_at: string | null;
  record: StepOutputRef | null;
  result_status: string | null;
  summary: string | null;
  figures: Record<string, number | string | boolean | null>;
  outputs: Record<string, unknown>;
  resolved_params: Record<string, unknown> | null;
  error: ErrorBody | null;
}

export interface WorkflowRunRequest {
  parameters?: Record<string, unknown>;
  expected_version?: number | null;
}

export interface WorkflowRun {
  id: string;
  project_id: string;
  workflow_id: string;
  workflow_version: number;
  workflow_name: string;
  job_id: string | null;
  status: RunStatus;
  status_explanation: string | null;
  parameters: Record<string, unknown>;
  definition: WorkflowBody;
  steps: StepRun[];
  result_id: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface WorkflowRunSummary {
  id: string;
  workflow_id: string;
  workflow_version: number;
  status: RunStatus;
  result_id: string | null;
  step_count: number;
  steps_succeeded: number;
  created_at: string;
  finished_at: string | null;
}

/** Job result of a workflow run. */
export interface WorkflowRunStarted {
  run_id: string;
  result_id: string;
  status: RunStatus;
}
