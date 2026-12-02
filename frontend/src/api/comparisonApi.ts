/** Comparison Studio endpoints. Comparisons are stored in the results index (module 'comparison'). */
import type { ComparisonReport, ComparisonRequest } from './comparisonTypes';
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { AnalysisResultSummary, AnalysisResultWithPayload } from './resultsTypes';
import type { Job } from './types';

export const comparisonApi = {
  start: (projectId: string, body: ComparisonRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/comparisons`), body),
  history: (projectId: string, limit = 200) =>
    call<AnalysisResultSummary[]>('GET', apiPath(`/projects/${seg(projectId)}/comparisons`, { limit })),
  get: (projectId: string, resultId: string) =>
    call<AnalysisResultWithPayload<ComparisonReport>>('GET', apiPath(`/projects/${seg(projectId)}/comparisons/${seg(resultId)}`)),
};
