/**
 * Phase 9 acceptance: in the real app, open the small assignment example, solve it through a backend job
 * with the local OR-Tools solvers, and see a proven-optimal, independently re-checked result.
 */
import { expect, test } from '@playwright/test';

import { launchApp } from './helpers';

test('optimization lab: example -> solve -> proven optimal result', async () => {
  test.setTimeout(180_000);
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Optimization', description: '' });
  });
  expect(created.ok).toBe(true);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Optimization Lab', { exact: true }).click();
  await page.getByRole('button', { name: /Assignment 3 x 3/ }).click();
  await expect(page.getByTestId('model-editor')).toBeVisible();

  await page.getByRole('button', { name: 'Validate' }).click();
  await expect(page.getByTestId('validation-result')).toContainText('Valid');

  await page.getByRole('combobox', { name: 'Time limit' }).selectOption('5');
  await page.getByRole('button', { name: 'Solve' }).click();

  const view = page.getByTestId('optimization-result');
  await expect(view).toBeVisible({ timeout: 120_000 });
  await expect(view.getByText('proven optimal', { exact: true })).toBeVisible();
  await expect(view.getByTestId('objective-value')).toHaveText('9');
  await expect(view).toContainText('every hard constraint holds');

  // The result is stored in the shared results index and listed in the history.
  await expect(page.getByRole('list', { name: 'Optimization results' }).getByRole('button')).toHaveCount(1);
  await app.close();
});

test('optimization lab: two objectives -> trade-off curve with verified points', async () => {
  test.setTimeout(180_000);
  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const created = await page.evaluate(async () => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean }> } } };
    return w.workforge.api.request('POST', '/api/v1/projects', { name: 'E2E Trade-off', description: '' });
  });
  expect(created.ok).toBe(true);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Optimization Lab', { exact: true }).click();
  await page.getByRole('button', { name: /Profit vs emissions/ }).click();
  await expect(page.getByTestId('model-editor')).toBeVisible();
  await page.getByRole('combobox', { name: 'Trade-off curve' }).selectOption('profit|emissions');
  await page.getByRole('button', { name: 'Solve' }).click();

  const view = page.getByTestId('optimization-result');
  await expect(view).toBeVisible({ timeout: 120_000 });
  await view.getByRole('tab', { name: 'Trade-off (7)' }).click();
  const curve = view.getByTestId('tradeoff-view');
  await expect(curve.getByRole('row')).toHaveCount(8);
  await expect(curve).toContainText('anchor');
  await expect(curve).not.toContainText('not verified');
  await app.close();
});
