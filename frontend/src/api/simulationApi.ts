/** Simulation Lab endpoints. Results are read through resultsApi (module 'simulation'). */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { NumericColumn, SimulationModel, SimulationModelBody, SimulationModelSummary, SimulationRunRequest } from './simulationTypes';
import type { Job } from './types';

const base = (projectId: string) => `/projects/${seg(projectId)}/simulation`;

export const simulationApi = {
  listModels: (projectId: string) => call<SimulationModelSummary[]>('GET', apiPath(`${base(projectId)}/models`)),
  getModel: (projectId: string, modelId: string) => call<SimulationModel>('GET', apiPath(`${base(projectId)}/models/${seg(modelId)}`)),
  createModel: (projectId: string, body: SimulationModelBody) => call<SimulationModel>('POST', apiPath(`${base(projectId)}/models`), body),
  updateModel: (projectId: string, modelId: string, body: SimulationModelBody, expectedVersion?: number) =>
    call<SimulationModel>('PUT', apiPath(`${base(projectId)}/models/${seg(modelId)}`, { expected_version: expectedVersion }), body),
  deleteModel: (projectId: string, modelId: string) =>
    call<{ status: 'deleted' }>('DELETE', apiPath(`${base(projectId)}/models/${seg(modelId)}`)),
  startRun: (projectId: string, body: SimulationRunRequest) => call<Job>('POST', apiPath(`${base(projectId)}/runs`), body),
  numericColumns: (projectId: string, fileId: string, tableId: string) =>
    call<NumericColumn[]>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/numeric-columns`, { table_id: tableId })),
};
