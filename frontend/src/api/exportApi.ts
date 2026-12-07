/** Universal analysis export endpoints. Files are saved only through the bridge's `files.saveAnalysisExport`. */
import { saveAnalysisExport } from './bridge';
import { call } from './endpoints';
import type { AnalysisExportRecord, AnalysisExportRequest, ExportCapabilities, ExportModule } from './exportTypes';
import { apiPath, seg } from './paths';
import type { Job } from './types';

const base = (projectId: string) => `/projects/${seg(projectId)}/exports`;

export const exportApi = {
  capabilities: () => call<ExportCapabilities>('GET', apiPath('/exports/capabilities')),
  start: (projectId: string, body: AnalysisExportRequest) => call<Job>('POST', apiPath(base(projectId)), body),
  history: (projectId: string, module?: ExportModule) =>
    call<AnalysisExportRecord[]>('GET', apiPath(base(projectId), module ? { module } : undefined)),
  get: (projectId: string, exportId: string) => call<AnalysisExportRecord>('GET', apiPath(`${base(projectId)}/${seg(exportId)}`)),
  save: saveAnalysisExport,
};
