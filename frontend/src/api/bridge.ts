/**
 * Typed access to the preload bridge. The only module that touches `window.workforge`.
 */
import type { ApiResult, FileGrant, HttpMethod, PickFilesOptions, SaveExportResult, WorkForgeBridge } from '@shared/contracts/bridge';

declare global {
  interface Window {
    workforge?: WorkForgeBridge;
  }
}

export function getBridge(): WorkForgeBridge {
  if (!window.workforge) {
    throw new Error('WorkForge bridge unavailable: the UI must run inside the WorkForge desktop app.');
  }
  return window.workforge;
}

export function hasBridge(): boolean {
  return typeof window !== 'undefined' && window.workforge !== undefined;
}

export function api<T = unknown>(method: HttpMethod, path: string, body?: unknown): Promise<ApiResult<T>> {
  return getBridge().api.request<T>(method, path, body);
}

/** Opens the native file dialog in the main process. Thrown errors are normalised into an ApiResult. */
export async function pickFiles(options: PickFilesOptions): Promise<ApiResult<FileGrant[]>> {
  try {
    return await getBridge().files.pick(options);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}

/**
 * Saves a stored review export through a native Save dialog in the main process.
 * The renderer never sees the bytes or the chosen path. Thrown errors are normalised.
 */
export async function saveExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>> {
  try {
    return await getBridge().files.saveExport(projectId, exportId);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}

/** Saves a stored analysis export (any module and format) through a native Save dialog in the main process. */
export async function saveAnalysisExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>> {
  try {
    return await getBridge().files.saveAnalysisExport(projectId, exportId);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}

/** Saves a stored schedule export (.xlsx / .xlsm) through a native Save dialog in the main process. */
export async function saveScheduleExport(projectId: string, exportId: string): Promise<ApiResult<SaveExportResult>> {
  try {
    return await getBridge().files.saveScheduleExport(projectId, exportId);
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: { code: 'bridge_error', message } };
  }
}
