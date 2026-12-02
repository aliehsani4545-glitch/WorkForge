/**
 * Workbook X-Ray acceptance: attach a small synthetic workbook (written with openpyxl) whose formula
 * column C = A*B has one cell that breaks the pattern (C6 = A6+B6). Run the X-Ray and the deep
 * structure analysis as real backend jobs and see the inconsistency flagged in both, while the
 * original file stays byte-for-byte unchanged.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { attachFile, createProject, launchApp, runBackendPython } from './helpers';

const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

const MAKE_WORKBOOK = `
import sys
from openpyxl import Workbook
wb = Workbook()
ws = wb.active
ws.title = "Data"
ws.append(["Qty", "Price", "Total"])
for r in range(2, 12):
    ws.cell(row=r, column=1, value=r)
    ws.cell(row=r, column=2, value=10 * r)
    ws.cell(row=r, column=3, value=f"=A{r}*B{r}")
ws["C6"] = "=A6+B6"  # the one formula that breaks the repeated pattern
ws["C13"] = "=SUM(C2:C11)"
wb.save(sys.argv[1])
`;

test('workbook x-ray: inconsistent formula found by X-Ray and structure analysis; source untouched', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-xray-'));
  const script = path.join(work, 'make_workbook.py');
  writeFileSync(script, MAKE_WORKBOOK, 'utf8');
  const wb = path.join(work, 'pattern.xlsx');
  runBackendPython(script, [wb]);
  const before = sha(wb);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await createProject(page, 'E2E X-Ray');
  await attachFile(app, page, wb);

  await page.getByRole('navigation', { name: 'Sections' }).getByText('Workbook X-Ray', { exact: true }).click();
  await page.getByRole('button', { name: 'Analyze pattern.xlsx' }).click();

  const viewer = page.getByTestId('xray-viewer');
  await expect(viewer).toBeVisible({ timeout: 90_000 });
  // The analysed bytes are the original's bytes.
  await expect(viewer).toContainText(before);
  const inconsistencies = viewer.getByTestId('inconsistencies-table');
  await expect(inconsistencies).toBeVisible();
  const row = inconsistencies.getByRole('row').filter({ hasText: 'C6' });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText('A6+B6');
  await expect(row).toContainText('Data');

  // Deep structure analysis of the same workbook.
  await page.getByRole('button', { name: 'Analyse structure' }).click();
  await expect(page.getByRole('button', { name: 'Re-analyse structure' })).toBeVisible({ timeout: 90_000 });
  await page.getByRole('tab', { name: /^Risks \(\d+\)$/ }).click();
  const risks = page.getByRole('list', { name: 'Structure risks' });
  const patternRisk = risks.getByRole('listitem').filter({ hasText: 'Formulas that break a repeated pattern' });
  await expect(patternRisk).toHaveCount(1);
  await expect(patternRisk).toContainText('Data!C6');

  await app.close();
  expect(sha(wb)).toBe(before);
});
