/** Model Studio endpoints. Step results are read through resultsApi (results-index steps) or the endpoints of
 * the module that stored them; each run is also in the results index (module 'model_studio'). */
import { call } from './endpoints';
import type {
  OperationInfo,
  TemplateInfo,
  Workflow,
  WorkflowBody,
  WorkflowRun,
  WorkflowRunRequest,
  WorkflowRunSummary,
  WorkflowSummary,
  WorkflowValidation,
} from './modelStudioTypes';
import { apiPath, seg } from './paths';
import type { Job } from './types';

const base = (projectId: string) => `/projects/${seg(projectId)}/workflows`;

export const modelStudioApi = {
  operations: (projectId: string) => call<OperationInfo[]>('GET', apiPath(`${base(projectId)}/operations`)),
  templates: (projectId: string) => call<TemplateInfo[]>('GET', apiPath(`${base(projectId)}/templates`)),
  fromTemplate: (projectId: string, templateId: string, name?: string) =>
    call<Workflow>('POST', apiPath(`${base(projectId)}/from-template`), { template_id: templateId, name: name ?? null }),
  validate: (projectId: string, body: WorkflowBody) => call<WorkflowValidation>('POST', apiPath(`${base(projectId)}/validate`), body),
  list: (projectId: string) => call<WorkflowSummary[]>('GET', apiPath(base(projectId))),
  get: (projectId: string, workflowId: string) => call<Workflow>('GET', apiPath(`${base(projectId)}/${seg(workflowId)}`)),
  create: (projectId: string, body: WorkflowBody) => call<Workflow>('POST', apiPath(base(projectId)), body),
  update: (projectId: string, workflowId: string, body: WorkflowBody, expectedVersion?: number) =>
    call<Workflow>('PUT', apiPath(`${base(projectId)}/${seg(workflowId)}`, { expected_version: expectedVersion }), body),
  remove: (projectId: string, workflowId: string) =>
    call<{ deleted: boolean }>('DELETE', apiPath(`${base(projectId)}/${seg(workflowId)}`)),
  run: (projectId: string, workflowId: string, body: WorkflowRunRequest) =>
    call<Job>('POST', apiPath(`${base(projectId)}/${seg(workflowId)}/runs`), body),
  listRuns: (projectId: string, workflowId: string) =>
    call<WorkflowRunSummary[]>('GET', apiPath(`${base(projectId)}/${seg(workflowId)}/runs`)),
  getRun: (projectId: string, workflowId: string, runId: string) =>
    call<WorkflowRun>('GET', apiPath(`${base(projectId)}/${seg(workflowId)}/runs/${seg(runId)}`)),
};
