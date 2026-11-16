import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { endpoints } from './endpoints';
import { apiPath, encodeStrict } from './paths';
import { useApi } from './useApi';

describe('useApi', () => {
  it('loads data through window.workforge and refetches', async () => {
    let version = 1;
    const mock = installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/system/health') {
        return ok({ status: 'ok', version: `0.${version}`, pid: 42, uptime_seconds: 1 });
      }
      return fail(404, 'not_found', 'nope');
    });

    const { result } = renderHook(() => useApi(() => endpoints.health(), []));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data?.version).toBe('0.1');
    expect(result.current.error).toBeUndefined();

    version = 2;
    act(() => result.current.refetch());
    await waitFor(() => expect(result.current.data?.version).toBe('0.2'));
    expect(mock.request).toHaveBeenCalledTimes(2);
  });

  it('exposes API errors with code, message and status', async () => {
    installMockBridge(() => fail(404, 'not_found', 'No route'));
    const { result } = renderHook(() => useApi(() => endpoints.listProjects(), []));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toBeUndefined();
    expect(result.current.error).toEqual({ code: 'not_found', message: 'No route' });
    expect(result.current.errorStatus).toBe(404);
  });

  it('turns a missing bridge into a bridge_error instead of throwing', async () => {
    delete window.workforge;
    const { result } = renderHook(() => useApi(() => endpoints.health(), []));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error?.code).toBe('bridge_error');
  });

  it('does not request while disabled', () => {
    const mock = installMockBridge();
    const { result } = renderHook(() => useApi(() => endpoints.health(), [], { enabled: false }));
    expect(result.current.loading).toBe(false);
    expect(mock.request).not.toHaveBeenCalled();
  });
});

describe('paths', () => {
  it('strictly encodes query values for the IPC allowlist', () => {
    expect(encodeStrict("a b!'()*")).toBe('a%20b%21%27%28%29%2A');
    expect(apiPath('/projects', { include_archived: false })).toBe('/api/v1/projects?include_archived=false');
    expect(apiPath('/jobs', { project_id: undefined, limit: 50 })).toBe('/api/v1/jobs?limit=50');
  });
});
