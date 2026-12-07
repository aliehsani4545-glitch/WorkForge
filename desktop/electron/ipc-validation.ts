/**
 * Validation for renderer -> main IPC requests. Pure functions, unit-tested.
 */
import type { FileFilter } from 'electron';

import { REPORT_FORMATS, type HttpMethod, type PickFilesOptions, type ReportFormat } from '../../shared/contracts/bridge';

const METHODS: ReadonlySet<string> = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE']);

/** Path (without query) must be under /api/v1/ and use a restricted alphabet. */
const PATH_RE = /^\/api\/v1\/[A-Za-z0-9_\-./]*$/;
const QUERY_RE = /^[A-Za-z0-9_\-.~%=&+,:]*$/;

/**
 * Routes the renderer may never call. They are reserved for the main process:
 * shutdown controls the process lifecycle, and grants turn a raw path into
 * file access, so they must only come from a native dialog in main.
 */
const MAIN_ONLY: ReadonlyArray<{ method: HttpMethod | '*'; pattern: RegExp }> = [
  { method: '*', pattern: /^\/api\/v1\/system\/shutdown$/ },
  { method: 'POST', pattern: /^\/api\/v1\/files\/grants$/ },
  // Raw export bytes are written to disk by main after a native Save dialog.
  { method: '*', pattern: /^\/api\/v1\/projects\/[^/]+\/reviews\/exports\/[^/]+\/content$/ },
  { method: '*', pattern: /^\/api\/v1\/projects\/[^/]+\/scheduling\/exports\/[^/]+\/content$/ },
  { method: '*', pattern: /^\/api\/v1\/projects\/[^/]+\/exports\/[^/]+\/content$/ },
];

export function isMainOnlyRoute(method: string, pathname: string): boolean {
  const normalized = pathname.replace(/\/+$/, '');
  return MAIN_ONLY.some((r) => (r.method === '*' || r.method === method) && r.pattern.test(normalized));
}

export const MAX_BODY_BYTES = 10 * 1024 * 1024;

export type Validation<T> = { ok: true; value: T } | { ok: false; reason: string };

export interface ApiRequest {
  method: HttpMethod;
  path: string;
  body?: unknown;
}

export function validateApiRequest(method: unknown, fullPath: unknown, body: unknown): Validation<ApiRequest> {
  if (typeof method !== 'string' || !METHODS.has(method)) return { ok: false, reason: 'invalid method' };
  if (typeof fullPath !== 'string' || fullPath.length > 2048) return { ok: false, reason: 'invalid path' };
  const qIndex = fullPath.indexOf('?');
  const pathname = qIndex === -1 ? fullPath : fullPath.slice(0, qIndex);
  const query = qIndex === -1 ? '' : fullPath.slice(qIndex + 1);
  if (!PATH_RE.test(pathname)) return { ok: false, reason: 'path not allowed' };
  if (pathname.split('/').some((seg) => seg === '..' || seg === '.')) return { ok: false, reason: 'path traversal' };
  if (pathname.includes('//')) return { ok: false, reason: 'path not allowed' };
  if (!QUERY_RE.test(query)) return { ok: false, reason: 'query not allowed' };
  if (isMainOnlyRoute(method, pathname)) return { ok: false, reason: 'route reserved for main process' };
  if (body !== undefined) {
    if (method === 'GET' || method === 'DELETE') return { ok: false, reason: 'body not allowed for method' };
    let size: number;
    try {
      size = Buffer.byteLength(JSON.stringify(body) ?? '', 'utf8');
    } catch {
      return { ok: false, reason: 'body not serializable' };
    }
    if (size > MAX_BODY_BYTES) return { ok: false, reason: 'body too large' };
  }
  return { ok: true, value: { method: method as HttpMethod, path: fullPath, body } };
}

const PROJECT_ID_RE = /^prj_[0-9a-f]{16}$/;
const EXPORT_ID_RE = /^(REV|VRS)-[0-9]{8}-[0-9a-f]{8}$/;
const SCHEDULE_EXPORT_ID_RE = /^SCX-[0-9]{8}-[0-9a-f]{8}$/;
const REPORT_ID_RE = /^rpt_[0-9a-f]{16}$/;
const ANALYSIS_EXPORT_ID_RE = /^EXP-[0-9]{8}-[0-9a-f]{8}$/;

export function validateSaveExportArgs(projectId: unknown, exportId: unknown): Validation<{ projectId: string; exportId: string }> {
  if (typeof projectId !== 'string' || !PROJECT_ID_RE.test(projectId)) return { ok: false, reason: 'invalid project id' };
  if (typeof exportId !== 'string' || !EXPORT_ID_RE.test(exportId)) return { ok: false, reason: 'invalid export id' };
  return { ok: true, value: { projectId, exportId } };
}

export function validateSaveScheduleExportArgs(projectId: unknown, exportId: unknown): Validation<{ projectId: string; exportId: string }> {
  if (typeof projectId !== 'string' || !PROJECT_ID_RE.test(projectId)) return { ok: false, reason: 'invalid project id' };
  if (typeof exportId !== 'string' || !SCHEDULE_EXPORT_ID_RE.test(exportId)) return { ok: false, reason: 'invalid export id' };
  return { ok: true, value: { projectId, exportId } };
}

export function validateSaveAnalysisExportArgs(projectId: unknown, exportId: unknown): Validation<{ projectId: string; exportId: string }> {
  if (typeof projectId !== 'string' || !PROJECT_ID_RE.test(projectId)) return { ok: false, reason: 'invalid project id' };
  if (typeof exportId !== 'string' || !ANALYSIS_EXPORT_ID_RE.test(exportId)) return { ok: false, reason: 'invalid export id' };
  return { ok: true, value: { projectId, exportId } };
}

export function validateSaveReportArgs(projectId: unknown, reportId: unknown, format: unknown): Validation<{ projectId: string; reportId: string; format: ReportFormat }> {
  if (typeof projectId !== 'string' || !PROJECT_ID_RE.test(projectId)) return { ok: false, reason: 'invalid project id' };
  if (typeof reportId !== 'string' || !REPORT_ID_RE.test(reportId)) return { ok: false, reason: 'invalid report id' };
  if (typeof format !== 'string' || !(REPORT_FORMATS as readonly string[]).includes(format)) return { ok: false, reason: 'invalid report format' };
  return { ok: true, value: { projectId, reportId, format: format as ReportFormat } };
}

const EXTENSION_BY_MEDIA_TYPE: Readonly<Record<string, string>> = {
  'application/pdf': 'pdf',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'xlsx',
  'application/zip': 'zip',
  'application/json': 'json',
  'text/csv': 'csv',
  'text/html': 'html',
  'image/png': 'png',
  'image/svg+xml': 'svg',
};

/** The file extension for a download's Content-Type (parameters such as charset ignored); 'bin' if unknown. */
export function extensionForMediaType(contentType: string | null): string {
  const media = (contentType ?? '').split(';')[0].trim().toLowerCase();
  return EXTENSION_BY_MEDIA_TYPE[media] ?? 'bin';
}

/** Keep only a safe base name for the Save dialog default. */
export function safeDefaultFileName(name: string | null, fallback: string): string {
  const base = (name ?? '').split(/[\\/]/).pop() ?? '';
  return /^[A-Za-z0-9_-][A-Za-z0-9._-]{0,115}\.(zip|json|md|xlsx|xlsm|pdf|docx|html|csv|png|svg)$/.test(base) ? base : fallback;
}

export function validatePickOptions(raw: unknown): Validation<PickFilesOptions> {
  if (typeof raw !== 'object' || raw === null) return { ok: false, reason: 'invalid options' };
  const o = raw as Record<string, unknown>;
  if (o.kind !== 'data' && o.kind !== 'review') return { ok: false, reason: 'invalid kind' };
  if (o.multiple !== undefined && typeof o.multiple !== 'boolean') return { ok: false, reason: 'invalid multiple' };
  return { ok: true, value: { kind: o.kind, multiple: o.multiple as boolean | undefined } };
}

/** Is the IPC sender our own top-level app frame? */
export function isTrustedSenderUrl(senderUrl: string | undefined, appUrl: string): boolean {
  if (!senderUrl) return false;
  try {
    const s = new URL(senderUrl);
    const a = new URL(appUrl);
    if (a.protocol === 'file:') return s.protocol === 'file:' && s.pathname === a.pathname;
    // Compare protocol + host explicitly: Node's URL reports origin "null"
    // for non-special schemes such as our app:// protocol.
    return s.protocol === a.protocol && s.host === a.host && s.host !== '';
  } catch {
    return false;
  }
}

export const FILE_FILTERS: Record<PickFilesOptions['kind'], FileFilter[]> = {
  data: [
    { name: 'Data files', extensions: ['xlsx', 'xlsm', 'csv', 'tsv', 'json', 'parquet'] },
    { name: 'Documents', extensions: ['txt', 'md', 'xml', 'docx', 'pdf'] },
    { name: 'All files', extensions: ['*'] },
  ],
  review: [
    { name: 'Review packages', extensions: ['json', 'zip', 'md'] },
  ],
};
