/**
 * Phase 7 acceptance: attach a small synthetic CSV through the (stubbed) native dialog, run statistical
 * analyses as real backend jobs, and see the results, tests with assumptions and charts in the UI.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { launchApp } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('statistics lab: descriptive statistics and a group comparison on a synthetic CSV', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-stats-'));
  const csv = path.join(work, 'hours.csv');
  // Hours: Ops 10, 20, 30, 40 / Sales 20, 30, 40, 50, plus one missing value. Mean of the 8 values = 30.
  const rows = ['Id,Dept,Hours', '1,Ops,10', '2,Sales,20', '3,Ops,20', '4,Sales,30', '5,Ops,30', '6,Sales,40', '7,Ops,40', '8,Sales,50', '9,Ops,'];
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');
  const before = sha(csv);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Statistics', description: '' });
  });
  expect(created.ok).toBe(true);

  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, csv);

  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect hours.csv' })).toBeVisible({ timeout: 20_000 });

  await nav.getByText('Statistics Lab', { exact: true }).click();
  await expect(page.getByTestId('table-shape')).toContainText('9 rows', { timeout: 30_000 });
  await expect(page.getByTestId('quality-context')).toContainText('No Data Intelligence quality report');

  // Descriptive statistics of Hours.
  await page.getByRole('group', { name: /Variables/ }).getByLabel(/Hours/).check();
  await page.getByRole('button', { name: 'Run analysis' }).click();
  const result = page.getByTestId('statistics-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  const table = result.getByRole('table', { name: 'Descriptive statistics' });
  await expect(table.getByRole('row').nth(1)).toContainText('Hours');
  await expect(table.getByRole('row').nth(1)).toContainText('30'); // mean of the 8 usable values
  await expect(result.getByTestId('variables-used')).toContainText('8 of 9 used, 1 missing');
  await expect(result.getByTestId('stat-histogram')).toBeVisible();
  await expect(result.getByTestId('stat-boxplot')).toBeVisible();

  // Group comparison of Hours by Dept: tests with assumptions, box plot, causation caveat.
  await page.getByLabel('Analysis', { exact: true }).selectOption('group_comparison');
  await page.getByLabel('Outcome', { exact: true }).selectOption('Hours');
  await page.getByLabel('Group column', { exact: true }).selectOption('Dept');
  await page.getByRole('button', { name: 'Run analysis' }).click();
  await expect(result.getByRole('article', { name: "Welch's t-test" })).toBeVisible({ timeout: 60_000 });
  await expect(result.getByRole('article', { name: "Welch's t-test" }).getByTestId('assumption').first()).toBeVisible();
  await expect(result.getByRole('region', { name: 'Limitations and warnings' })).toContainText('does not show that group membership causes it');

  // Both runs are in the history from the results index.
  await expect(page.getByRole('list', { name: 'Statistics history' }).getByRole('listitem')).toHaveCount(2);

  await app.close();
  expect(sha(csv)).toBe(before);
});
