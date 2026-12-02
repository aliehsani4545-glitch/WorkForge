/**
 * Comparison Studio acceptance: attach two small synthetic CSVs through the (stubbed) native dialog, run a
 * dataset comparison as a real backend job, and see the side-by-side differences, the schema diff and the
 * stored history. The source files must be unchanged.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { launchApp } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('comparison studio: dataset comparison of two synthetic CSVs', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-cmp-'));
  const base = path.join(work, 'base.csv');
  const cur = path.join(work, 'current.csv');
  // Hours mean 25 -> 40 (+15, +60%); 4 -> 5 rows; Dept removed, Team added.
  writeFileSync(base, ['Id,Hours,Dept', '1,10,Ops', '2,20,Ops', '3,30,Sales', '4,40,Sales'].join('\n') + '\n', 'utf8');
  writeFileSync(cur, ['Id,Hours,Team', '1,20,A', '2,30,A', '3,40,B', '4,50,B', '5,60,B'].join('\n') + '\n', 'utf8');
  const before = [sha(base), sha(cur)];

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Comparison', description: '' });
  });
  expect(created.ok).toBe(true);

  await app.evaluate(({ dialog }, files) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: files })) as typeof dialog.showOpenDialog;
  }, [base, cur]);

  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect current.csv' })).toBeVisible({ timeout: 20_000 });

  await nav.getByText('Comparison Studio', { exact: true }).click();
  await expect(page.getByTestId('comparison-studio-page')).toBeVisible();
  await page.getByRole('tab', { name: 'Datasets' }).click();
  await page.getByLabel('Baseline file', { exact: true }).selectOption({ label: 'base.csv' });
  await page.getByLabel('Current file', { exact: true }).selectOption({ label: 'current.csv' });
  const run = page.getByRole('button', { name: 'Run comparison' });
  await expect(run).toBeEnabled({ timeout: 30_000 });
  await run.click();

  const result = page.getByTestId('comparison-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  const table = result.getByRole('table', { name: 'Metric comparison' });
  await expect(table.getByTestId('metric-row-dataset.rows')).toContainText('+1');
  const mean = table.getByTestId('metric-row-Hours.mean');
  await expect(mean).toContainText('25');
  await expect(mean).toContainText('40');
  await expect(mean).toContainText('+15');
  await expect(mean).toContainText('+60%');
  await expect(result.getByTestId('provenance-flags')).toContainText('Different input data');
  await expect(result.getByRole('region', { name: 'Dataset differences' })).toContainText('Columns added: Team');
  await expect(result.getByRole('region', { name: 'Limitations' })).toContainText('not proof of a data error');
  await expect(page.getByRole('list', { name: 'Comparison history' }).getByRole('listitem')).toHaveCount(1);

  await app.close();
  expect([sha(base), sha(cur)]).toEqual(before);
});
