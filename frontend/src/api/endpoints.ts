/**
 * Typed endpoint functions. Every call goes through the preload bridge and
 * resolves to an ApiResult; transport failures are normalised by `call`.
 */
import type { ApiResult, HttpMethod } from '@shared/contracts/bridge';

import { api } from './bridge';
import type { SavedOptimizationModel } from './optimizationTypes';
import { apiPath, seg } from './paths';
import type {
  PrecheckReport,
  ScheduleModel,
  ScheduleModelBody,
  ScheduleModelSummary,
  ScheduleRun,
  ScheduleRunRequest,
  ScheduleRunSummary,
  SchedulingProblem,
} from './schedulingTypes';
import type { ScheduleExportRecord, ScheduleExportRequest } from './scheduleExportTypes';
import type { ScheduleFileLink, ScheduleImpactRecord, ScheduleImpactRequest } from './scheduleImpactTypes';
import type { ScheduleImportRecord, ScheduleImportRequest, ScheduleImportResult } from './scheduleImportTypes';
import type { WorkbookStructureRecord } from './structureTypes';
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
  DataQualityRecord,
  DataQualityRequest,
  DatasetCompareRequest,
  Rule,
  RuleCreate,
  RuleDeleted,
  RuleRun,
  RuleRunRequest,
  RuleRunSummary,
  RuleTemplate,
  RuleUpdate,
  Finding,
  FindingDetail,
  FindingFilters,
  InternalFinding,
  MethodDescriptor,
  ReviewExportPreview,
  ReviewExportRecord,
  ReviewExportRequest,
  ReviewHistoryEvent,
  ReviewImport,
  ReviewImportDetail,
  ReviewComparison,
  ReviewImportRaw,
  ReviewImportRequest,
  UserDecision,
  UserDecisionCreate,
  VerificationResponseRequest,
  VerifyRequest,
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
  listAllBackups: () => call<BackupInfo[]>('GET', apiPath('/backups')),
  restoreBackup: (backupId: string, name?: string) =>
    call<Project>('POST', apiPath(`/backups/${seg(backupId)}/restore`), name ? { name } : {}),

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
  analyzeStructure: (projectId: string, fileId: string) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/structure`)),
  getStructure: (projectId: string, fileId: string) =>
    call<WorkbookStructureRecord>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/structure`)),
  diffWorkbooks: (projectId: string, body: XRayDiffRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/xray/diff`), body),

  listFileTables: (projectId: string, fileId: string) =>
    call<string[]>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/tables`)),
  analyzeQuality: (projectId: string, fileId: string, body: DataQualityRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/quality`), body),
  getQuality: (projectId: string, fileId: string, tableId: string) =>
    call<DataQualityRecord>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/quality`, { table_id: tableId })),
  compareDatasets: (projectId: string, body: DatasetCompareRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/datasets/compare`), body),

  listRuleTemplates: () => call<RuleTemplate[]>('GET', apiPath('/rules/templates')),
  listRules: (projectId: string) => call<Rule[]>('GET', apiPath(`/projects/${seg(projectId)}/rules`)),
  getRule: (projectId: string, ruleId: string) => call<Rule>('GET', apiPath(`/projects/${seg(projectId)}/rules/${seg(ruleId)}`)),
  createRule: (projectId: string, body: RuleCreate) => call<Rule>('POST', apiPath(`/projects/${seg(projectId)}/rules`), body),
  updateRule: (projectId: string, ruleId: string, body: RuleUpdate) =>
    call<Rule>('PATCH', apiPath(`/projects/${seg(projectId)}/rules/${seg(ruleId)}`), body),
  deleteRule: (projectId: string, ruleId: string) =>
    call<RuleDeleted>('DELETE', apiPath(`/projects/${seg(projectId)}/rules/${seg(ruleId)}`)),
  startRuleRun: (projectId: string, body: RuleRunRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/rules/runs`), body),
  listRuleRuns: (projectId: string) => call<RuleRunSummary[]>('GET', apiPath(`/projects/${seg(projectId)}/rules/runs`)),
  getRuleRun: (projectId: string, runId: string) =>
    call<RuleRun>('GET', apiPath(`/projects/${seg(projectId)}/rules/runs/${seg(runId)}`)),

  listReviewMethods: () => call<MethodDescriptor[]>('GET', apiPath('/review/methods')),
  previewReviewExport: (projectId: string, body: ReviewExportRequest) =>
    call<ReviewExportPreview>('POST', apiPath(`/projects/${seg(projectId)}/reviews/exports/preview`), body),
  startReviewExport: (projectId: string, body: ReviewExportRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/reviews/exports`), body),
  listReviewExports: (projectId: string) =>
    call<ReviewExportRecord[]>('GET', apiPath(`/projects/${seg(projectId)}/reviews/exports`)),
  importReview: (projectId: string, body: ReviewImportRequest) =>
    call<ReviewImportDetail>('POST', apiPath(`/projects/${seg(projectId)}/reviews/imports`), body),
  listReviewImports: (projectId: string) =>
    call<ReviewImport[]>('GET', apiPath(`/projects/${seg(projectId)}/reviews/imports`)),
  getReviewImport: (projectId: string, importId: string) =>
    call<ReviewImportDetail>('GET', apiPath(`/projects/${seg(projectId)}/reviews/imports/${seg(importId)}`)),
  getReviewImportRaw: (projectId: string, importId: string) =>
    call<ReviewImportRaw>('GET', apiPath(`/projects/${seg(projectId)}/reviews/imports/${seg(importId)}/raw`)),
  compareReviews: (projectId: string, a: string, b: string) =>
    call<ReviewComparison>('GET', apiPath(`/projects/${seg(projectId)}/reviews/compare`, { a, b })),
  listFindings: (projectId: string, filters: FindingFilters = {}) =>
    call<Finding[]>('GET', apiPath(`/projects/${seg(projectId)}/reviews/findings`, { ...filters })),
  getFinding: (projectId: string, key: string) =>
    call<FindingDetail>('GET', apiPath(`/projects/${seg(projectId)}/reviews/findings/${seg(key)}`)),
  verifyFinding: (projectId: string, key: string, body: VerifyRequest = {}) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/reviews/findings/${seg(key)}/verify`), body),
  verifyAllFindings: (projectId: string, importId: string, onlyPending = true) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/reviews/imports/${seg(importId)}/verify-all`), { only_pending: onlyPending }),
  addOptimizationScenarioFromFinding: (projectId: string, key: string) =>
    call<SavedOptimizationModel>('POST', apiPath(`/projects/${seg(projectId)}/reviews/findings/${seg(key)}/optimization-scenario`)),
  addScheduleScenarioFromFinding: (projectId: string, key: string, expectedVersion?: number) =>
    call<ScheduleModel>('POST', apiPath(`/projects/${seg(projectId)}/reviews/findings/${seg(key)}/schedule-scenario`),
      expectedVersion === undefined ? {} : { expected_version: expectedVersion }),
  createDecision: (projectId: string, key: string, body: UserDecisionCreate) =>
    call<UserDecision>('POST', apiPath(`/projects/${seg(projectId)}/reviews/findings/${seg(key)}/decisions`), body),
  startVerificationResponse: (projectId: string, importId: string, body: VerificationResponseRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/reviews/imports/${seg(importId)}/verification-response`), body),
  reviewHistory: (projectId: string) =>
    call<ReviewHistoryEvent[]>('GET', apiPath(`/projects/${seg(projectId)}/reviews/history`)),
  internalFindings: (projectId: string) =>
    call<InternalFinding[]>('GET', apiPath(`/projects/${seg(projectId)}/reviews/internal-findings`)),

  schedulingExample: () => call<SchedulingProblem>('GET', apiPath('/scheduling/example')),
  schedulingPrecheck: (problem: SchedulingProblem) => call<PrecheckReport>('POST', apiPath('/scheduling/precheck'), problem),
  listScheduleModels: (projectId: string) =>
    call<ScheduleModelSummary[]>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/models`)),
  getScheduleModel: (projectId: string, modelId: string) =>
    call<ScheduleModel>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/models/${seg(modelId)}`)),
  startScheduleExport: (projectId: string, body: ScheduleExportRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/scheduling/exports`), body),
  listScheduleExports: (projectId: string, runId?: string) =>
    call<ScheduleExportRecord[]>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/exports`, runId ? { run_id: runId } : undefined)),
  getScheduleExport: (projectId: string, exportId: string) =>
    call<ScheduleExportRecord>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/exports/${seg(exportId)}`)),
  startScheduleImpact: (projectId: string, modelId: string, body: ScheduleImpactRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/scheduling/models/${seg(modelId)}/impact`), body),
  listScheduleImpacts: (projectId: string, modelId?: string) =>
    call<ScheduleImpactRecord[]>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/impacts`, modelId ? { model_id: modelId } : undefined)),
  getScheduleImpact: (projectId: string, impactId: string) =>
    call<ScheduleImpactRecord>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/impacts/${seg(impactId)}`)),
  scheduleFileLinks: (projectId: string, fileId: string) =>
    call<ScheduleFileLink[]>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/scheduling-links`)),
  startScheduleImport: (projectId: string, fileId: string) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/schedule-import`)),
  getScheduleImport: (projectId: string, fileId: string) =>
    call<ScheduleImportRecord>('GET', apiPath(`/projects/${seg(projectId)}/files/${seg(fileId)}/schedule-import`)),
  applyScheduleImport: (projectId: string, importId: string, body: ScheduleImportRequest) =>
    call<ScheduleImportResult>('POST', apiPath(`/projects/${seg(projectId)}/schedule-imports/${seg(importId)}/apply`), body),
  createScheduleModel: (projectId: string, body: ScheduleModelBody) =>
    call<ScheduleModel>('POST', apiPath(`/projects/${seg(projectId)}/scheduling/models`), body),
  updateScheduleModel: (projectId: string, modelId: string, body: ScheduleModelBody, expectedVersion?: number) =>
    call<ScheduleModel>(
      'PUT',
      apiPath(`/projects/${seg(projectId)}/scheduling/models/${seg(modelId)}`, { expected_version: expectedVersion }),
      body,
    ),
  deleteScheduleModel: (projectId: string, modelId: string) =>
    call<{ status: 'deleted' }>('DELETE', apiPath(`/projects/${seg(projectId)}/scheduling/models/${seg(modelId)}`)),
  startScheduleRun: (projectId: string, body: ScheduleRunRequest) =>
    call<Job>('POST', apiPath(`/projects/${seg(projectId)}/scheduling/runs`), body),
  listScheduleRuns: (projectId: string) =>
    call<ScheduleRunSummary[]>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/runs`)),
  getScheduleRun: (projectId: string, runId: string) =>
    call<ScheduleRun>('GET', apiPath(`/projects/${seg(projectId)}/scheduling/runs/${seg(runId)}`)),

  getSettings: () => call<AppSettings>('GET', apiPath('/settings')),
  updateSettings: (body: AppSettingsUpdate) => call<AppSettings>('PATCH', apiPath('/settings'), body),

  listJobs: (opts: { projectId?: string; limit?: number } = {}) =>
    call<Job[]>('GET', apiPath('/jobs', { project_id: opts.projectId, limit: opts.limit ?? 50 })),
  getJob: (id: string) => call<Job>('GET', apiPath(`/jobs/${seg(id)}`)),
  cancelJob: (id: string) => call<Job>('POST', apiPath(`/jobs/${seg(id)}/cancel`)),
  startSelftest: (body: SelftestRequest) => call<Job>('POST', apiPath('/jobs/selftest'), body),
};
