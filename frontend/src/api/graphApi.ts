/** Graph Studio endpoints. Stored builds and analyses are read through resultsApi (module graph_intelligence). */
import { call } from './endpoints';
import type {
  GraphAnalysisRequest,
  GraphBuildInfo,
  GraphBuildRequest,
  GraphView,
  GraphViewRequest,
  NodeDetail,
  NodeSearchHit,
  TableColumn,
} from './graphTypes';
import { apiPath, seg } from './paths';
import type { Job } from './types';

export const GRAPH_MODULE = 'graph_intelligence';

export const graphApi = {
  columns: (projectId: string, fileId: string, tableId: string) =>
    call<TableColumn[]>('GET', apiPath(`/projects/${seg(projectId)}/graph/files/${seg(fileId)}/columns`, { table_id: tableId })),
  build: (projectId: string, body: GraphBuildRequest) => call<Job>('POST', apiPath(`/projects/${seg(projectId)}/graph/builds`), body),
  analyse: (projectId: string, body: GraphAnalysisRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/graph/analyses`), body),
  buildInfo: (projectId: string, resultId: string) =>
    call<GraphBuildInfo>('GET', apiPath(`/projects/${seg(projectId)}/graph/builds/${seg(resultId)}`)),
  view: (projectId: string, resultId: string, body: GraphViewRequest) =>
    call<GraphView>('POST', apiPath(`/projects/${seg(projectId)}/graph/builds/${seg(resultId)}/view`), body),
  node: (projectId: string, resultId: string, node: string) =>
    call<NodeDetail>('POST', apiPath(`/projects/${seg(projectId)}/graph/builds/${seg(resultId)}/node`), { node }),
  search: (projectId: string, resultId: string, q: string, limit = 20) =>
    call<NodeSearchHit[]>('POST', apiPath(`/projects/${seg(projectId)}/graph/builds/${seg(resultId)}/search`), { q, limit }),
};
