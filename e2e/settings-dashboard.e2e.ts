/**
 * Dashboard and Settings acceptance: the Dashboard shows the live backend health (the PID matches
 * the backend's own health endpoint), the Settings page loads against the temporary data directory,
 * and a changed setting persists across a renderer reload and an app restart.
 */
import { expect, test } from '@playwright/test';

import { bridgeRequest, launchApp } from './helpers';

test('dashboard shows backend health; a settings change persists across reload and restart', async () => {
  test.setTimeout(180_000);
  const first = await launchApp();
  let { app, page } = first;
  const { dataDir } = first;
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const nav = () => page.getByRole('navigation', { name: 'Sections' });

  // Dashboard: backend panel with health from the real backend.
  await nav().getByText('Dashboard', { exact: true }).click();
  const health = await bridgeRequest<{ status: string; pid: number; version: string }>(page, 'GET', '/api/v1/system/health');
  expect(health.ok).toBe(true);
  expect(health.data!.status).toBe('ok');
  const panel = page.getByTestId('dashboard-backend');
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('ready');
  await expect(panel.locator('dd').first()).toHaveText('ok');
  await expect(panel).toContainText(String(health.data!.pid));
  await expect(panel).toContainText(health.data!.version);

  // Settings: loads, uses the temporary data directory, and saves a change.
  await nav().getByText('Settings', { exact: true }).click();
  await expect(page.getByText(dataDir, { exact: true })).toBeVisible({ timeout: 20_000 });
  const previewRows = page.getByLabel('Default preview rows');
  await expect(previewRows).not.toHaveValue('');
  const original = await previewRows.inputValue();
  const next = original === '137' ? '138' : '137';
  await previewRows.fill(next);
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Settings saved.' })).toBeVisible({ timeout: 20_000 });

  // Persists across a renderer reload...
  await page.reload();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await nav().getByText('Settings', { exact: true }).click();
  await expect(page.getByLabel('Default preview rows')).toHaveValue(next, { timeout: 20_000 });

  // ...and across an app restart on the same data directory.
  await app.close();
  ({ app, page } = await launchApp(dataDir));
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await nav().getByText('Settings', { exact: true }).click();
  await expect(page.getByLabel('Default preview rows')).toHaveValue(next, { timeout: 20_000 });
  await app.close();
});
