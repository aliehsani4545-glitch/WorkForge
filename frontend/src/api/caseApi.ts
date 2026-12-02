/** Analytical case endpoints. Cases are archived, never deleted; versions are permanent. */
import type { Case, CaseCreate, CaseDetail, CaseUpdate, CaseVersionCreate } from './caseTypes';
import { call } from './endpoints';
import { apiPath, seg } from './paths';

const base = (p: string) => `/projects/${seg(p)}/cases`;

export const caseApi = {
  list: (projectId: string, includeArchived = false) =>
    call<Case[]>('GET', apiPath(base(projectId), { include_archived: includeArchived || undefined })),
  create: (projectId: string, body: CaseCreate) => call<CaseDetail>('POST', apiPath(base(projectId)), body),
  get: (projectId: string, caseId: string, version?: number) =>
    call<CaseDetail>('GET', apiPath(`${base(projectId)}/${seg(caseId)}`, { version })),
  update: (projectId: string, caseId: string, body: CaseUpdate) =>
    call<Case>('PATCH', apiPath(`${base(projectId)}/${seg(caseId)}`), body),
  addVersion: (projectId: string, caseId: string, body: CaseVersionCreate) =>
    call<CaseDetail>('POST', apiPath(`${base(projectId)}/${seg(caseId)}/versions`), body),
};
