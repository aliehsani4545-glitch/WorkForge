/**
 * Phase 2 acceptance: attach a real workbook through the (stubbed) native
 * dialog, inspect it via a real backend job, and see honest results in the UI.
 */
import { expect, test } from '@playwright/test';
import { copyFileSync, mkdtempSync, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import os from 'node:os';
import path from 'node:path';

import { launchApp, REPO_ROOT } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('attach + inspect a workbook end to end; original file untouched', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-files-'));
  const wb = path.join(work, 'workbook.xlsx');
  copyFileSync(path.join(REPO_ROOT, 'sample_data', 'workbook.xlsx'), wb);
  const before = sha(wb);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  // Create a project through the bridge (exercises the IPC proxy).
  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Files', description: '' });
  });
  expect(created.ok).toBe(true);

  // Stub the native dialog in the main process to "select" our workbook.
  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, wb);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();

  const inspect = page.getByRole('button', { name: 'Inspect workbook.xlsx' });
  await expect(inspect).toBeVisible({ timeout: 20_000 });
  await inspect.click();

  await expect(page.getByRole('button', { name: 'Re-inspect workbook.xlsx' })).toBeVisible({ timeout: 60_000 });
  await page.getByRole('cell', { name: 'workbook.xlsx', exact: true }).click();

  // Honesty: openpyxl-generated workbook has no cached formula values -> warning shown.
  const notices = page.getByLabel('Data honesty notices');
  await expect(notices).toBeVisible({ timeout: 20_000 });
  await expect(notices).toContainText('does not recalculate', { ignoreCase: true });

  await app.close();
  expect(sha(wb)).toBe(before);
});
