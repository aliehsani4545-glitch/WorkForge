/**
 * Data Studio acceptance: attach a synthetic CSV with missing values and one exact duplicate row,
 * run the data quality report as a real backend job, and see the duplicate and the missing values
 * reported as findings.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { attachFile, createProject, launchApp } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

test('data studio: quality report shows missing values and a duplicate row', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-quality-'));
  const csv = path.join(work, 'staff.csv');
  // 8 rows; row "4,Dana,Ops,35" appears twice; Hours missing twice, Dept missing once.
  const rows = [
    'Id,Name,Dept,Hours',
    '1,Alice,Ops,40',
    '2,Bob,Sales,',
    '3,Cara,,32',
    '4,Dana,Ops,35',
    '4,Dana,Ops,35',
    '5,Erik,Sales,38',
    '6,Fia,Ops,',
    '7,Gus,Sales,30',
  ];
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');
  const before = sha(csv);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await createProject(page, 'E2E Data Studio');
  await attachFile(app, page, csv);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Data Studio', { exact: true }).click();
  const analyze = page.getByRole('button', { name: 'Analyze table' });
  await expect(analyze).toBeEnabled({ timeout: 30_000 });
  await analyze.click();

  const viewer = page.getByTestId('quality-viewer');
  await expect(viewer).toBeVisible({ timeout: 90_000 });
  await expect(viewer.getByTestId('summary-rows')).toContainText('8');
  await expect(viewer.getByTestId('summary-duplicates')).toContainText('1');
  // 3 of the 8 rows have a missing cell.
  await expect(viewer.getByTestId('summary-complete')).toContainText('5');

  const findings = viewer.getByRole('table', { name: 'Data quality findings' });
  await expect(findings).toBeVisible();
  await expect(findings.getByRole('row').filter({ hasText: /duplicate/i }).first()).toBeVisible();
  await expect(findings.getByRole('row').filter({ hasText: /missing/i }).filter({ hasText: 'Hours' }).first()).toBeVisible();

  // The duplicates tab lists the duplicated row group.
  await viewer.getByRole('tab', { name: 'Duplicates (1)' }).click();
  await expect(viewer.getByRole('table', { name: 'Duplicate groups' })).toContainText('Dana');

  await app.close();
  expect(sha(csv)).toBe(before);
});
