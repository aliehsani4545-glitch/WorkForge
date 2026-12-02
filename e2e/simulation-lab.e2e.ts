/**
 * Phase 8 acceptance: in the real app, create a parametric simulation model, run a seeded Monte Carlo
 * simulation as a backend job, and see its results (percentiles, histogram, tornado, scenario comparison)
 * stored in the results index. Running it again with the same seed gives identical metrics.
 */
import { expect, test } from '@playwright/test';

import { launchApp } from './helpers';

type Bridge = { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean; data?: unknown }> } } };

test('simulation lab: example model -> seeded Monte Carlo -> results', async () => {
  test.setTimeout(180_000);
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => (window as unknown as Bridge).workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Simulation', description: '' }));
  expect(created.ok).toBe(true);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Simulation Lab', { exact: true }).click();
  await expect(page.getByText('No model open')).toBeVisible();
  await page.getByRole('button', { name: /Parametric example/ }).click();
  await expect(page.getByLabel('Formula of utilisation')).toHaveValue('workload / (staff * hours)');

  await page.getByLabel('Model name').fill('E2E workload model');
  await page.getByLabel('Runs', { exact: true }).fill('2000');
  await page.getByLabel('Seed', { exact: true }).fill('123');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('list', { name: 'Simulation models' })).toContainText('E2E workload model');

  await page.getByRole('button', { name: /Run simulation/ }).click();
  const view = page.getByTestId('sim-result-view');
  await expect(view).toBeVisible({ timeout: 120_000 });
  await expect(view.getByTestId('sim-disclaimer')).toContainText('not forecasts');
  const table = view.getByRole('table', { name: 'Scenario comparison' });
  for (const name of ['Baseline', 'Best case', 'Worst case', 'Demand +20 %', 'One person fewer']) await expect(table).toContainText(name);
  await expect(view.getByTestId('sim-histogram')).toBeVisible();
  await expect(view.getByTestId('tornado-bar').first()).toBeVisible();
  await expect(page.getByRole('list', { name: 'Simulation results' }).getByRole('button')).toHaveCount(1);

  // Same model and seed again: identical metrics in the results index.
  await page.getByRole('button', { name: /Run simulation/ }).click();
  await expect(page.getByRole('list', { name: 'Simulation results' }).getByRole('button')).toHaveCount(2, { timeout: 120_000 });
  const same = await page.evaluate(async () => {
    const w = (window as unknown as Bridge).workforge.api;
    const projects = (await w.request('GET', '/api/v1/projects')).data as Array<{ id: string; name: string }>;
    const pid = projects.find((p) => p.name === 'E2E Simulation')!.id;
    const list = (await w.request('GET', `/api/v1/projects/${pid}/results?module=simulation`)).data as Array<{ id: string }>;
    const [a, b] = await Promise.all(list.map(async (r) => (await w.request('GET', `/api/v1/projects/${pid}/results/${r.id}`)).data as { result: { metrics: Array<{ key: string; value: unknown }>; provenance: { seed: number } } }));
    return { equal: JSON.stringify(a!.result.metrics) === JSON.stringify(b!.result.metrics), seed: a!.result.provenance.seed, count: a!.result.metrics.length };
  });
  expect(same).toEqual({ equal: true, seed: 123, count: same.count });
  expect(same.count).toBeGreaterThan(20);
  await app.close();
});
