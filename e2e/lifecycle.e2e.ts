/**
 * Phase 0 acceptance: the app launches, renders, starts the backend,
 * communicates through the secure bridge and shuts the backend down on quit.
 */
import { expect, test } from '@playwright/test';

import { isProcessAlive, launchApp, waitFor } from './helpers';

test('launch -> backend round trip -> graceful shutdown leaves no backend process', async () => {
  const { app, page } = await launchApp();

  const health = page.getByTestId('backend-health');
  await expect(health).toBeVisible({ timeout: 60_000 });
  const text = (await health.textContent()) ?? '';
  expect(text).toMatch(/Health: ok/);
  const pid = Number(/pid (\d+)/.exec(text)?.[1]);
  expect(pid).toBeGreaterThan(0);
  expect(isProcessAlive(pid)).toBe(true);

  await app.close();

  expect(await waitFor(() => !isProcessAlive(pid), 15_000)).toBe(true);
});

test('renderer has no Node access and cannot call main-only routes', async () => {
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const probe = await page.evaluate(async () => {
    const w = window as unknown as {
      require?: unknown; process?: unknown;
      workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean; error?: { code: string } }> } };
    };
    const shutdown = await w.workforge.api.request('POST', '/api/v1/system/shutdown');
    const grant = await w.workforge.api.request('POST', '/api/v1/files/grants', { path: 'C:\\Windows\\win.ini' });
    const traversal = await w.workforge.api.request('GET', '/api/v1/../secret');
    const outside = await w.workforge.api.request('GET', '/etc/passwd');
    const health = await w.workforge.api.request('GET', '/api/v1/system/health');
    return {
      hasRequire: typeof w.require !== 'undefined',
      hasProcess: typeof w.process !== 'undefined',
      shutdown: shutdown.error?.code,
      grant: grant.error?.code,
      traversal: traversal.error?.code,
      outside: outside.error?.code,
      healthOk: health.ok,
    };
  });

  expect(probe.hasRequire).toBe(false);
  expect(probe.hasProcess).toBe(false);
  expect(probe.shutdown).toBe('ipc_rejected');
  expect(probe.grant).toBe('ipc_rejected');
  expect(probe.traversal).toBe('ipc_rejected');
  expect(probe.outside).toBe('ipc_rejected');
  expect(probe.healthOk).toBe(true); // backend still alive after the rejected shutdown attempt

  await app.close();
});
