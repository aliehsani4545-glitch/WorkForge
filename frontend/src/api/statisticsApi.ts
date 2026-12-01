/** Statistics Lab endpoints. Results are read through `resultsApi` (module 'statistics'). */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { StatisticsRequest, TableSchema } from './statisticsTypes';
import type { Job } from './types';

export const statisticsApi = {
  columns: (projectId: string, fileId: string, tableId: string) =>
    call<TableSchema>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/statistics/columns`, { table_id: tableId })),
  run: (projectId: string, body: StatisticsRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/statistics/runs`), body),
};
