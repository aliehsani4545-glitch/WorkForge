/** Report Studio endpoints. Rendered files are saved only through the bridge's `files.saveReport`. */
import type { ApiResult, ReportFormat, SaveExportResult } from '@shared/contracts/bridge';

import { getBridge } from './bridge';
import { call } from './endpoints';
import { apiPath, seg } from './paths';
import type { ReportDefinition, ReportDefinitionCreate, ReportDefinitionUpdate, ReportDeleted, ReportSummary, ResolvedReport } from './reportsTypes';

const base = (projectId: string) => `/projects/${seg(projectId)}/reports`;

/** Renders the report in the backend and saves it through a native Save dialog in the main process. */
async function save(projectId: string, reportId: string, format: ReportFormat): Promise<ApiResult<SaveExportResult>> {
  try {
    return await getBridge().files.saveReport(projectId, reportId, format);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}

export const reportsApi = {
  list: (projectId: string) => call<ReportSummary[]>('GET', apiPath(base(projectId))),
  get: (projectId: string, reportId: string) => call<ReportDefinition>('GET', apiPath(`${base(projectId)}/${seg(reportId)}`)),
  create: (projectId: string, body: ReportDefinitionCreate) => call<ReportDefinition>('POST', apiPath(base(projectId)), body),
  update: (projectId: string, reportId: string, body: ReportDefinitionUpdate) =>
    call<ReportDefinition>('PUT', apiPath(`${base(projectId)}/${seg(reportId)}`), body),
  remove: (projectId: string, reportId: string) => call<ReportDeleted>('DELETE', apiPath(`${base(projectId)}/${seg(reportId)}`)),
  duplicate: (projectId: string, reportId: string) =>
    call<ReportDefinition>('POST', apiPath(`${base(projectId)}/${seg(reportId)}/duplicate`)),
  preview: (projectId: string, reportId: string) =>
    call<ResolvedReport>('GET', apiPath(`${base(projectId)}/${seg(reportId)}/preview`)),
  save,
};
