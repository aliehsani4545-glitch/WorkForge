/**
 * Phase 10 acceptance: in the real app, load the example scheduling model, solve it with the
 * local CP-SAT engine through a backend job, and see an honest, independently validated result.
 */
import { expect, test } from '@playwright/test';

import { launchApp } from './helpers';

test('scheduling lab: example -> solve -> validated schedule and fairness', async () => {
  test.setTimeout(180_000);
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Scheduling', description: '' });
  });
  expect(created.ok).toBe(true);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Scheduling Lab', { exact: true }).click();
  await page.getByRole('button', { name: /Load example/ }).click();
  await expect(page.getByLabel('Name of E01')).toHaveValue('Employee 01');

  await page.getByRole('button', { name: 'Pre-check' }).click();
  await expect(page.getByTestId('precheck-result')).toContainText('No necessary condition is violated');

  await page.getByRole('combobox', { name: 'Time limit' }).selectOption('5');
  await page.getByRole('button', { name: /^Solve/ }).click();

  const view = page.getByTestId('schedule-run-view');
  await expect(view).toBeVisible({ timeout: 120_000 });
  // Honest status: a 5 s single-worker run on this model is optimal only if proven.
  await expect(view.getByText(/^(optimal|feasible)$/).first()).toBeVisible();
  await expect(view.getByText(/hard-rule violation/)).toHaveCount(0);

  await view.getByRole('tab', { name: 'Schedule' }).click();
  await expect(page.getByTestId('schedule-grid')).toContainText('Employee 20');
  await view.getByRole('tab', { name: 'Fairness' }).click();
  await expect(page.getByRole('table', { name: 'Fairness per employee' })).toContainText('Employee 01');

  // The run is persisted and listed in the history.
  await expect(page.getByRole('list', { name: 'Schedule runs' }).getByRole('button')).toHaveCount(1);
  await app.close();
});
