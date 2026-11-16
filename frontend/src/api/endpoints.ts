/**
 * Typed endpoint functions. Every call goes through the preload bridge and
 * resolves to an ApiResult; transport failures are normalised by `call`.
 */
import type { ApiResult, HttpMethod } from '@shared/contracts/bridge';

import { api } from './bridge';
import { apiPath, seg } from './paths';
import type {
  AppSettings,
  AppSettingsUpdate,
  AuditEvent,
  BackupInfo,
  EngineInfo,
  HealthResponse,
  InspectionRecord,
  InspectRequest,
  Job,
  Project,
  ProjectCreate,
  ProjectDeleteResult,
  ProjectFile,
  ProjectFileDetachResult,
  ProjectUpdate,
  SelftestRequest,
  SystemInfo,
  FormulaPatternComparison,
  XRayDiffRequest,
  XRayRecord,
  XRayRequest,
} from './types';

/** Calls the bridge and converts thrown errors (no bridge, IPC failure) into an ApiResult. */
export async function call<T>(method: HttpMethod, path: string, body?: unknown): Promise<ApiResult<T>> {
  try {
    return await api<T>(method, path, body);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}

export const endpoints = {
  health: () => call<HealthResponse>('GET', apiPath('/system/health')),
  systemInfo: () => call<SystemInfo>('GET', apiPath('/system/info')),
  engines: () => call<EngineInfo[]>('GET', apiPath('/engines')),

  listProjects: (includeArchived = false) =>
    call<Project[]>('GET', apiPath('/projects', { include_archived: includeArchived })),
  getProject: (id: string) => call<Project>('GET', apiPath(`/projects/${seg(id)}`)),
  createProject: (body: ProjectCreate) => call<Project>('POST', apiPath('/projects'), body),
  updateProject: (id: string, body: ProjectUpdate) => call<Project>('PATCH', apiPath(`/projects/${seg(id)}`), body),
  deleteProject: (id: string, confirmName: string) =>
    call<ProjectDeleteResult>('DELETE', apiPath(`/projects/${seg(id)}`, { confirm: confirmName })),
  projectActivity: (id: string, limit = 100) =>
    call<AuditEvent[]>('GET', apiPath(`/projects/${seg(id)}/activity`, { limit })),
  listBackups: (id: string) => call<BackupInfo[]>('GET', apiPath(`/projects/${seg(id)}/backups`)),
  createBackup: (id: string) => call<BackupInfo>('POST', apiPath(`/projects/${seg(id)}/backups`)),

  listProjectFiles: (projectId: string) => call<ProjectFile[]>('GET', apiPath(`/projects/${seg(projectId)}/files`)),
  getProjectFile: (projectId: string, fileId: string) =>
    call<ProjectFile>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}`)),
  attachProjectFile: (projectId: string, grantId: string) =>
    call<ProjectFile>('POST', apiPath(`/projects/${seg(projectId)}/files`), { grant_id: grantId }),
  detachProjectFile: (projectId: string, fileId: string) =>
    call<ProjectFileDetachResult>('DELETE', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}`)),
  inspectProjectFile: (projectId: string, fileId: string, body: InspectRequest = {}) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/inspect`), body),
  getInspection: (projectId: string, fileId: string) =>
    call<InspectionRecord>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/inspection`)),

  analyzeWorkbook: (projectId: string, fileId: string, body: XRayRequest = {}) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/xray`), body),
  getXRay: (projectId: string, fileId: string) =>
    call<XRayRecord>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/xray`)),
  getFormulaPattern: (projectId: string, fileId: string, sheet: string, cell: string) =>
    call<FormulaPatternComparison>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/xray/pattern`, { sheet, cell })),
  diffWorkbooks: (projectId: string, body: XRayDiffRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/xray/diff`), body),

  getSettings: () => call<AppSettings>('GET', apiPath('/settings')),
  updateSettings: (body: AppSettingsUpdate) => call<AppSettings>('PATCH', apiPath('/settings'), body),

  listJobs: (opts: { projectId?: string; limit?: number } = {}) =>
    call<Job[]>('GET', apiPath('/jobs', { project_id: opts.projectId, limit: opts.limit ?? 50 })),
  getJob: (id: string) => call<Job>('GET', apiPath(`/jobs/${seg(id)}`)),
  cancelJob: (id: string) => call<Job>('POST', apiPath(`/jobs/${seg(id)}/cancel`)),
  startSelftest: (body: SelftestRequest) => call<Job>('POST', apiPath('/jobs/selftest'), body),
};
