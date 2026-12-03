/**
 * Model Studio acceptance: attach a small synthetic CSV through the (stubbed) native dialog, create a workflow
 * from the "data quality, then descriptive statistics" template, run it as a real backend job and check each
 * step's stored result in the UI.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { launchApp } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('model studio: template workflow runs data quality then statistics on the clean columns', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-model-'));
  const csv = path.join(work, 'hours.csv');
  // Hours 10..48 (mean 29) and Id are clean; Bonus is 40 % missing (flagged); Dept is text.
  const rows = ['Id,Hours,Bonus,Dept'];
  for (let i = 0; i < 20; i++) rows.push(`${i + 1},${10 + 2 * i},${i % 5 < 2 ? '' : 100 + i},${i % 2 ? 'Ops' : 'Sales'}`);
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');
  const before = sha(csv);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Model Studio', description: '' });
  });
  expect(created.ok).toBe(true);

  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, csv);

  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect hours.csv' })).toBeVisible({ timeout: 20_000 });

  await nav.getByText('Model Studio', { exact: true }).click();
  await expect(page.getByText('No workflows yet', { exact: false })).toBeVisible({ timeout: 30_000 });
  await page.getByRole('button', { name: 'Use template Data quality, then descriptive statistics on the clean columns' }).click();
  const editor = page.getByTestId('workflow-editor');
  await expect(editor.getByTestId('step-card')).toHaveCount(2);

  await page.getByLabel(/Data file/).selectOption({ label: 'hours.csv' });
  await page.getByRole('button', { name: 'Run workflow' }).click();

  const detail = page.getByTestId('run-detail');
  await expect(detail).toBeVisible({ timeout: 60_000 });
  await expect(detail.getByText('completed', { exact: true }).first()).toBeVisible({ timeout: 90_000 });
  const steps = detail.getByTestId('run-step');
  await expect(steps).toHaveCount(2);
  await expect(steps.nth(0)).toContainText('succeeded');
  await expect(steps.nth(0)).toContainText('2 of 3 numeric columns not flagged');
  await expect(steps.nth(1)).toContainText('succeeded');

  // Step 2 is a Statistics Lab result in the results index: its metrics are shown.
  await steps.nth(1).getByRole('button', { name: /Show result RES-/ }).click();
  const metrics = steps.nth(1).getByRole('table', { name: /Metrics of RES-/ });
  await expect(metrics).toContainText('Mean of Hours');
  await expect(metrics.getByRole('row', { name: /Mean of Hours/ })).toContainText('29');
  // Step 1 is a Data Intelligence quality record, linked to Data Studio.
  await steps.nth(0).getByRole('button', { name: /Show result dqr_/ }).click();
  await expect(steps.nth(0).getByTestId('step-record')).toContainText('quality record');

  // The run is in the history.
  await expect(page.getByRole('list', { name: 'Workflow runs' }).getByRole('listitem')).toHaveCount(1);

  await app.close();
  expect(sha(csv)).toBe(before);
});
