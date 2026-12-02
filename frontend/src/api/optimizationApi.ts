/** Optimization Lab endpoints. Solve results are read through resultsApi (module 'optimization'). */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type {
  ExampleModel,
  OptimizationModel,
  OptimizationModelBody,
  OptimizeRequest,
  SavedOptimizationModel,
  SavedOptimizationModelSummary,
  SolverSettings,
  TemplateRequest,
  TemplateResult,
  ValidateResponse,
} from './optimizationTypes';
import type { Job } from './types';

const base = (projectId: string) => `/projects/${seg(projectId)}/optimization`;

export const optimizationApi = {
  examples: () => call<ExampleModel[]>('GET', apiPath('/optimization/examples')),
  validate: (model: OptimizationModel, solver?: SolverSettings) =>
    call<ValidateResponse>('POST', apiPath('/optimization/validate'), solver ? { model, solver } : { model }),
  buildTemplate: (projectId: string, body: TemplateRequest) =>
    call<TemplateResult>('POST', apiPath(`${base(projectId)}/templates`), body),
  listModels: (projectId: string) => call<SavedOptimizationModelSummary[]>('GET', apiPath(`${base(projectId)}/models`)),
  getModel: (projectId: string, id: string) => call<SavedOptimizationModel>('GET', apiPath(`${base(projectId)}/models/${seg(id)}`)),
  createModel: (projectId: string, body: OptimizationModelBody) =>
    call<SavedOptimizationModel>('POST', apiPath(`${base(projectId)}/models`), body),
  updateModel: (projectId: string, id: string, body: OptimizationModelBody, expectedVersion?: number) =>
    call<SavedOptimizationModel>('PUT', apiPath(`${base(projectId)}/models/${seg(id)}`, { expected_version: expectedVersion }), body),
  deleteModel: (projectId: string, id: string) =>
    call<{ status: string }>('DELETE', apiPath(`${base(projectId)}/models/${seg(id)}`)),
  solve: (projectId: string, body: OptimizeRequest) => call<Job>('POST', apiPath(`${base(projectId)}/solve`), body),
};
