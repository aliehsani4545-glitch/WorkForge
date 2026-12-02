/**
 * Rule Builder acceptance: on a synthetic CSV, create a "Id must be unique" rule through the editor,
 * run it as a real backend job and see the run result with exactly the two rows sharing an Id.
 */
import { expect, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { attachFile, createProject, launchApp } from './helpers';

test('rule builder: create a unique-key rule, run it and see its violations', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-rules-'));
  const csv = path.join(work, 'employees.csv');
  // Id 3 appears on data rows 2 and 3 (0-based); every other Id is unique.
  const rows = ['Id,Name,Hours', '1,Alice,40', '2,Bob,38', '3,Cara,32', '3,Dana,35', '5,Erik,30'];
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await createProject(page, 'E2E Rules');
  await attachFile(app, page, csv);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Rule Builder', { exact: true }).click();
  await page.getByRole('button', { name: 'New rule' }).first().click();

  const editor = page.getByTestId('rule-editor');
  await expect(editor).toBeVisible();
  await editor.getByLabel('Name', { exact: true }).fill('Id is unique');
  // The binding auto-selects the only file and table.
  await expect(editor.getByRole('combobox', { name: 'Table', exact: true })).not.toHaveValue('', { timeout: 30_000 });
  await editor.getByRole('combobox', { name: 'Rule kind' }).selectOption('unique');
  // The table was not analysed in Data Studio, so its columns are typed (the backend checks them on save).
  await expect(editor.getByTestId('columns-unknown')).toBeVisible();
  const keyColumns = editor.getByRole('group', { name: /^Columns/ });
  await keyColumns.getByLabel('Add columns').fill('Id');
  await keyColumns.getByRole('button', { name: 'Add' }).click();
  await expect(keyColumns.getByRole('button', { name: 'Remove Id' })).toBeVisible();
  await editor.getByRole('button', { name: 'Create rule' }).click();
  await expect(editor).toBeHidden({ timeout: 20_000 });

  const rulesTable = page.getByRole('table', { name: 'Rules' });
  await expect(rulesTable).toContainText('Id is unique');
  await expect(rulesTable).toContainText('unique');

  await page.getByRole('button', { name: 'Run all enabled (1)' }).click();
  const view = page.getByTestId('run-view');
  await expect(view).toBeVisible({ timeout: 60_000 });
  await expect(view.getByTestId('total-hard')).toContainText('2');
  const results = view.getByRole('table', { name: 'Rule results' });
  const row = results.getByRole('row').filter({ hasText: 'Id is unique' });
  await expect(row).toContainText('violated');

  await row.getByRole('button', { name: 'Show details for Id is unique' }).click();
  const violations = view.getByRole('table', { name: 'Violations of Id is unique' });
  await expect(violations.getByRole('row')).toHaveCount(3); // header + 2 rows
  await expect(violations).toContainText('row 2');
  await expect(violations).toContainText('row 3');
  await expect(violations).toContainText('Id=3');

  // The run is in the history.
  await expect(page.getByRole('list', { name: 'Rule runs' }).getByRole('button')).toHaveCount(1);
  await app.close();
});
