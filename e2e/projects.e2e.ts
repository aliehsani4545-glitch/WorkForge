/**
 * Projects acceptance: after a data quality report on an attached synthetic CSV, the project's detail
 * shows the finding in its risk register (with coverage), and an analytical case can pin the file,
 * show it as present, be re-pinned as v2 with a note, and list both versions in its history.
 */
import { expect, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { attachFile, createProject, launchApp } from './helpers';

test('projects: risk register with coverage, and a case pinned in two versions', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-projects-'));
  const csv = path.join(work, 'roster.csv');
  const rows = ['Id,Name,Hours', '1,Alice,40', '2,Bob,', '3,Cara,32', '3,Cara,32', '4,Dana,'];
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await createProject(page, 'E2E Projects');
  await attachFile(app, page, csv);

  // A data quality report produces risk register entries.
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('Data Studio', { exact: true }).click();
  const analyze = page.getByRole('button', { name: 'Analyze table' });
  await expect(analyze).toBeEnabled({ timeout: 30_000 });
  await analyze.click();
  await expect(page.getByTestId('quality-viewer')).toBeVisible({ timeout: 90_000 });

  // Open the project's detail.
  await nav.getByText('Projects', { exact: true }).click();
  await page.getByRole('table', { name: 'Projects' }).getByRole('row').filter({ hasText: 'E2E Projects' }).click();
  const detailTabs = page.getByRole('tablist', { name: 'Project details' });
  await expect(detailTabs).toBeVisible();

  // Risks tab: at least one entry from Data quality, and the coverage list.
  await detailTabs.getByRole('tab', { name: 'Risks' }).click();
  const register = page.getByRole('table', { name: 'Project risk register' });
  await expect(register).toBeVisible({ timeout: 30_000 });
  const dqRows = register.getByRole('row').filter({ hasText: 'Data quality' });
  await expect(dqRows.first()).toBeVisible();
  await expect(register).toContainText('Hours');
  const coverage = page.getByRole('region', { name: 'Coverage' });
  await expect(coverage).toContainText('Data quality: 1 analysed');
  await expect(coverage).toContainText('Workbook structure');

  // Cases tab: create a case pinning the attached file.
  await detailTabs.getByRole('tab', { name: 'Cases' }).click();
  await page.getByRole('button', { name: 'New case' }).click();
  const form = page.getByRole('region', { name: 'New case' });
  await form.getByLabel('Case name').fill('Roster case');
  await form.getByLabel('roster.csv', { exact: true }).check();
  await form.getByRole('button', { name: 'Create case' }).click();
  await expect(form).toBeHidden({ timeout: 20_000 });

  await expect(page.getByRole('table', { name: 'Cases' })).toContainText('Roster case');
  await expect(page.getByRole('heading', { name: /Roster case v1 \(latest\)/ })).toBeVisible();
  const pinned = page.getByRole('table', { name: 'Pinned items' });
  const fileRow = pinned.getByRole('row').filter({ hasText: 'roster.csv' });
  await expect(fileRow).toContainText('present');
  await expect(page.getByText('1 unchanged · 0 changed · 0 missing')).toBeVisible();

  // Pin v2 with a note; the history shows both versions.
  await page.getByLabel('Note for the new version').fill('Re-pinned after review');
  await page.getByRole('button', { name: 'Pin current state as v2' }).click();
  await expect(page.getByRole('heading', { name: /Roster case v2 \(latest\)/ })).toBeVisible({ timeout: 20_000 });
  const history = page.getByRole('region', { name: 'Version history' }).getByRole('listitem');
  await expect(history).toHaveCount(2);
  await expect(page.getByRole('region', { name: 'Version history' })).toContainText('Re-pinned after review');
  await expect(page.getByRole('table', { name: 'Cases' })).toContainText('v2');

  await app.close();
});
