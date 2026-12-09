/** Workbook X-Ray 2.0 endpoints: dependency explorer (persisted index) and approved exceptions. */
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { Job } from './types';
import type {
  GraphDirection, XRayException, XRayExceptionCreate, XRayExceptionDeleted, XRayFocusRecord, XRayFocusRequest, XRayGraphQuery,
  XRayIndexStatus, XRayNodeHit, XRayRangeDetail,
} from './xrayTypes';

const base = (projectId: string, fileId: string) => `/projects/${seg(projectId)}/files/${seg(fileId)}/xray`;

export const xrayApi = {
  indexStatus: (projectId: string, fileId: string) => call<XRayIndexStatus>('GET', apiPath(`${base(projectId, fileId)}/index`)),
  graph: (projectId: string, fileId: string, ref: string, direction: GraphDirection, depth: number, limit: number) =>
    call<XRayGraphQuery>('GET', apiPath(`${base(projectId, fileId)}/graph`, { ref, direction, depth, limit })),
  range: (projectId: string, fileId: string, ref: string, offset: number, limit: number) =>
    call<XRayRangeDetail>('GET', apiPath(`${base(projectId, fileId)}/graph/range`, { ref, offset, limit })),
  search: (projectId: string, fileId: string, q: string, limit = 25) =>
    call<XRayNodeHit[]>('GET', apiPath(`${base(projectId, fileId)}/graph/search`, { q, limit })),
  exceptions: (projectId: string, fileId: string) => call<XRayException[]>('GET', apiPath(`${base(projectId, fileId)}/exceptions`)),
  addExceptions: (projectId: string, fileId: string, body: XRayExceptionCreate) =>
    call<XRayException[]>('POST', apiPath(`${base(projectId, fileId)}/exceptions`), body),
  deleteException: (projectId: string, fileId: string, id: string) =>
    call<XRayExceptionDeleted>('DELETE', apiPath(`${base(projectId, fileId)}/exceptions/${seg(id)}`)),
  startFocus: (projectId: string, fileId: string, body: XRayFocusRequest) =>
    call<Job>('POST', apiPath(`${base(projectId, fileId)}/focus`), body),
  listFocus: (projectId: string, fileId: string) => call<XRayFocusRecord[]>('GET', apiPath(`${base(projectId, fileId)}/focus`)),
  getFocus: (projectId: string, fileId: string, focusId: string) =>
    call<XRayFocusRecord>('GET', apiPath(`${base(projectId, fileId)}/focus/${seg(focusId)}`)),
};
