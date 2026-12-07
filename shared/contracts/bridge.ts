/**
 * Authoritative contract for the Electron preload bridge (`window.workforge`).
 *
 * The renderer never talks to the backend directly and never sees the session
 * token or raw filesystem paths. All backend traffic is proxied by the main
 * process through a validated IPC channel.
 *
 * Owner: lead architect. Do not change without approval.
 */

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface ApiErrorBody {
  code: string;
  message: string;
  details?: unknown;
}

/** Result of a proxied API call. Never throws for HTTP errors. */
export type ApiResult<T = unknown> =
  | { ok: true; status: number; data: T }
  | { ok: false; status: number; error: ApiErrorBody };

export type BackendState = 'starting' | 'ready' | 'error' | 'stopping' | 'stopped';

export interface BackendStatus {
  state: BackendState;
  /** Backend version, once ready. */
  version?: string;
  /** Human-readable detail for error states. */
  message?: string;
}

/** Opaque handle for a file the user selected in a native dialog. */
export interface FileGrant {
  grant_id: string;
  name: string;
  extension: string;
  size_bytes: number;
  created_at: string;
}

export interface SaveExportResult {
  saved: boolean;
  /** File name only (no directory), for display. */
  file_name?: string;
  size_bytes?: number;
}

export interface PickFilesOptions {
  /** Which filter set to show in the dialog. */
  kind: 'data' | 'review';
  multiple?: boolean;
}

export interface WorkForgeBridge {
  api: {
    request<T = unknown>(method: HttpMethod, path: string, body?: unknown): Promise<ApiResult<T>>;
  };
  backend: {
    getStatus(): Promise<BackendStatus>;
    restart(): Promise<BackendStatus>;
    /** Subscribe to status changes; returns an unsubscribe function. */
    onStatus(listener: (status: BackendStatus) => void): () => void;
  };
  files: {
    /** Opens a native file dialog; selected files are registered with the backend. */
    pick(options: PickFilesOptions): Promise<ApiResult<FileGrant[]>>;
    /**
     * Save a stored review export (package or verification response) to a
     * location the user chooses in a native Save dialog. The bytes and the
     * chosen path never reach the renderer. Cancelled -> { saved: false }.
     */
    saveExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>>;
    /** Save a stored schedule export (.xlsx / .xlsm) through a native Save dialog; same guarantees. */
    saveScheduleExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>>;
    /** Save a stored report (Report Studio) rendered in one format through a native Save dialog; same guarantees.
     *  Content comes from GET /api/v1/projects/{projectId}/reports/{reportId}/content?format={format}. */
    saveReport(projectId: string, reportId: string, format: ReportFormat): Promise<ApiResult<SaveExportResult>>;
    /** Save a stored analysis export (any module, any format) through a native Save dialog; same guarantees.
     *  Content comes from GET /api/v1/projects/{projectId}/exports/{exportId}/content (main process only). */
    saveAnalysisExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>>;
  };
  app: {
    version: string;
    platform: string;
  };
}

/** IPC channel names (main <-> preload). */
export const IPC = {
  apiRequest: 'wf:api:request',
  backendGetStatus: 'wf:backend:get-status',
  backendRestart: 'wf:backend:restart',
  backendStatusEvent: 'wf:backend:status',
  filesPick: 'wf:files:pick',
  filesSaveExport: 'wf:files:save-export',
  filesSaveScheduleExport: 'wf:files:save-schedule-export',
  filesSaveReport: 'wf:files:save-report',
  filesSaveAnalysisExport: 'wf:files:save-analysis-export',
} as const;

/** Formats a stored report can be rendered in (Report Studio). */
export const REPORT_FORMATS = ['pdf', 'docx', 'xlsx', 'html', 'md', 'json', 'csv'] as const;
export type ReportFormat = (typeof REPORT_FORMATS)[number];
