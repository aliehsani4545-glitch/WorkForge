/** Results index endpoints (shared by all analytical modules). */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { AnalysisResultSummary, AnalysisResultWithPayload } from './resultsTypes';

export const resultsApi = {
  list: (projectId: string, opts: { module?: string; kind?: string; limit?: number } = {}) =>
    call<AnalysisResultSummary[]>('GET', apiPath(`/projects/${seg(projectId)}/results`, {
      module: opts.module, kind: opts.kind, limit: opts.limit,
    })),
  get: <P = Record<string, unknown>>(projectId: string, resultId: string) =>
    call<AnalysisResultWithPayload<P>>('GET', apiPath(`/projects/${seg(projectId)}/results/${seg(resultId)}`)),
};
