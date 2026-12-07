/**
 * Test-only mock of window.workforge. Never imported by application code.
 */
import { vi } from 'vitest';

import type { ApiResult, BackendStatus, FileGrant, HttpMethod, PickFilesOptions, WorkForgeBridge } from '@shared/contracts/bridge';

export type RouteHandler = (method: HttpMethod, path: string, body?: unknown) => ApiResult | Promise<ApiResult>;

export interface MockBridge {
  bridge: WorkForgeBridge;
  request: ReturnType<typeof vi.fn>;
  emitStatus: (s: BackendStatus) => void;
  pick: ReturnType<typeof vi.fn>;
}

export type PickHandler = (options: PickFilesOptions) => ApiResult<FileGrant[]> | Promise<ApiResult<FileGrant[]>>;

export function ok<T>(data: T, status = 200): ApiResult<T> {
  return { ok: true, status, data };
}

export function fail(status: number, code: string, message: string, details?: unknown): ApiResult<never> {
  return { ok: false, status, error: details === undefined ? { code, message } : { code, message, details } };
}

/** Installs a mock bridge. Unhandled routes return 404 not_found. */
export function installMockBridge(
  handler: RouteHandler = () => fail(404, 'not_found', 'Not found'),
  initial: BackendStatus = { state: 'ready', version: '0.1.0' },
  pickHandler: PickHandler = () => fail(501, 'not_implemented', 'not in tests'),
): MockBridge {
  const listeners = new Set<(s: BackendStatus) => void>();
  let current = initial;
  const request = vi.fn((method: HttpMethod, path: string, body?: unknown) => Promise.resolve(handler(method, path, body)));
  const pick = vi.fn((options: PickFilesOptions) => Promise.resolve(pickHandler(options)));
  const bridge: WorkForgeBridge = {
    api: { request: request as unknown as WorkForgeBridge['api']['request'] },
    backend: {
      getStatus: () => Promise.resolve(current),
      restart: () => Promise.resolve(current),
      onStatus: (l) => {
        listeners.add(l);
        return () => listeners.delete(l);
      },
    },
    files: {
      pick: pick as unknown as WorkForgeBridge['files']['pick'],
      saveExport: vi.fn(async () => ({ ok: true as const, status: 200, data: { saved: false } })),
      saveScheduleExport: vi.fn(async () => ({ ok: true as const, status: 200, data: { saved: true, file_name: 'x.xlsx', size_bytes: 1 } })),
      saveReport: vi.fn(async () => ({ ok: true as const, status: 200, data: { saved: true, file_name: 'r.pdf', size_bytes: 1 } })),
      saveAnalysisExport: vi.fn(async () => ({ ok: true as const, status: 200, data: { saved: true, file_name: 'WorkForge-export.pdf', size_bytes: 1 } })),
    },
    app: { version: '0.1.0', platform: 'win32' },
  };
  window.workforge = bridge;
  return {
    bridge,
    request,
    pick,
    emitStatus: (s) => {
      current = s;
      listeners.forEach((l) => l(s));
    },
  };
}
