/**
 * Typed access to the preload bridge. The only module that touches `window.workforge`.
 */
import type { ApiResult, HttpMethod, WorkForgeBridge } from '@shared/contracts/bridge';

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
