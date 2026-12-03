/**
 * Phase 7 acceptance: attach a small synthetic CSV edge list through the (stubbed) native dialog, build a
 * graph in Graph Studio through a real backend job, see real nodes, and run a cycle analysis.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { launchApp } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('graph studio: CSV edge list -> build -> real nodes -> cycles', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-graph-'));
  const csv = path.join(work, 'flows.csv');
  writeFileSync(csv, 'from,to\nPump,Valve\nValve,Tank\nTank,Pump\nTank,Outlet\nSensor,Pump\n', 'utf8');
  const before = sha(csv);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Graph', description: '' });
  });
  expect(created.ok).toBe(true);

  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, csv);
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect flows.csv' })).toBeVisible({ timeout: 20_000 });

  await nav.getByText('Graph Studio', { exact: true }).click();
  await expect(page.getByTestId('graph-studio-page')).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Source column' })).toHaveValue('from', { timeout: 30_000 });
  await expect(page.getByRole('combobox', { name: 'Target column' })).toHaveValue('to');
  const build = page.getByRole('button', { name: 'Build graph' });
  await expect(build).toBeEnabled();
  await build.click();

  const workspace = page.getByTestId('graph-workspace');
  await expect(workspace).toBeVisible({ timeout: 60_000 });
  const canvas = page.getByTestId('graph-canvas');
  for (const name of ['Pump', 'Valve', 'Tank', 'Outlet', 'Sensor']) {
    await expect(canvas.locator(`[data-node-id="${name}"]`)).toBeVisible({ timeout: 30_000 });
  }
  await expect(page.getByTestId('view-summary')).toContainText('Showing 5 of 5 nodes');
  await expect(page.getByTestId('graph-edge')).toHaveCount(5);

  // Node details are traceable to the CSV rows.
  await canvas.locator('[data-node-id="Tank"] circle').click();
  await expect(page.getByTestId('node-details')).toContainText('data:1');

  await page.getByRole('tab', { name: 'Cycles' }).click();
  await page.getByRole('button', { name: 'Run cycles' }).click();
  const result = page.getByTestId('analysis-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toContainText('Cycle of 3 nodes: Pump -> Valve -> Tank -> Pump');

  // Both the graph and the analysis are in the results index history.
  await expect(page.getByTestId('history-row')).toHaveCount(2);
  await app.close();
  expect(sha(csv)).toBe(before);
});

test('graph studio: event log -> process graph with directly-follows counts', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-process-'));
  const csv = path.join(work, 'events.csv');
  writeFileSync(csv, 'case,activity,time\nc1,Register,2026-03-01T09:00\nc1,Check,2026-03-01T11:00\nc1,Approve,2026-03-01T15:00\n'
    + 'c2,Register,2026-03-01T08:00\nc2,Check,2026-03-01T09:00\nc2,Approve,2026-03-01T10:00\n', 'utf8');
  const before = sha(csv);
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Process', description: '' });
  });
  expect(created.ok).toBe(true);
  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, csv);
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect events.csv' })).toBeVisible({ timeout: 20_000 });

  await nav.getByText('Graph Studio', { exact: true }).click();
  await page.getByRole('tab', { name: 'Process (event log)' }).click();
  await expect(page.getByRole('combobox', { name: 'Case column' })).toHaveValue('case', { timeout: 30_000 });
  await expect(page.getByRole('combobox', { name: 'Activity column' })).toHaveValue('activity');
  await expect(page.getByRole('combobox', { name: 'Time column' })).toHaveValue('time');
  await page.getByRole('button', { name: 'Build graph' }).click();

  await expect(page.getByTestId('graph-workspace')).toBeVisible({ timeout: 60_000 });
  const canvas = page.getByTestId('graph-canvas');
  for (const id of ['act:Register', 'act:Check', 'act:Approve', '__start__', '__end__']) {
    await expect(canvas.locator(`[data-node-id="${id}"]`)).toBeVisible({ timeout: 30_000 });
  }
  await expect(page.getByTestId('graph-edge')).toHaveCount(4);

  // Entity columns of the same table: activity linked to case (undirected).
  await nav.getByText('Graph Studio', { exact: true }).click();
  await page.getByRole('tab', { name: 'Entity columns' }).click();
  const group = page.getByRole('group', { name: 'Entity columns' });
  await group.getByLabel('case', { exact: true }).check({ timeout: 30_000 });
  await group.getByLabel('activity', { exact: true }).check();
  await page.getByRole('button', { name: 'Build graph' }).click();
  await expect(page.getByTestId('graph-canvas').locator('[data-node-id="case:c1"]')).toBeVisible({ timeout: 60_000 });

  // A process graph and an entity graph mean different things: Comparison Studio says so instead of diffing.
  await nav.getByText('Comparison Studio', { exact: true }).click();
  await page.getByRole('tab', { name: 'Graphs' }).click();
  const baseline = page.getByLabel('Baseline graph', { exact: true });
  await expect(baseline.locator('option')).toHaveCount(3, { timeout: 30_000 });
  await baseline.selectOption({ index: 1 });
  await page.getByLabel('Current graph', { exact: true }).selectOption({ index: 2 });
  await page.getByRole('button', { name: 'Run comparison' }).click();
  await expect(page.getByTestId('graph-diff')).toContainText('not computed', { timeout: 60_000 });
  await app.close();
  expect(sha(csv)).toBe(before);
});
