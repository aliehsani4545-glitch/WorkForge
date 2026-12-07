/**
 * Workbook X-Ray 2.0 and analysis export, end to end on a small synthetic workbook (written with openpyxl):
 * column C = A*B with one formula that breaks the pattern (C6 = A6+B6) and a total C13 = SUM(C2:C11).
 *
 * - Anomalies tab: the finding is listed with a class; approving it as intentional marks it (still listed) and the
 *   approval shows as matched.
 * - Dependency explorer: searching C6 lists what it reads (A6, B6) and what reads it (C13 through C2:C11).
 * - Export: the full report as PDF and the current view as CSV (ZIP) are made by backend jobs and saved through the
 *   stubbed native Save dialog; the ZIP states that it is filtered and holds exactly the rows shown.
 * The workbook stays byte-for-byte unchanged.
 */
import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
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
ws["C6"] = "=A6+B6"
ws["C13"] = "=SUM(C2:C11)"
wb.save(sys.argv[1])
`;

const READ_ZIP = `
import csv, io, json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
names = z.namelist()
readme = z.read("README.txt").decode("utf-8")
meta = json.loads(z.read("metadata.json").decode("utf-8"))
tables = [n for n in names if n.endswith(".csv")]
rows = {n: list(csv.reader(io.StringIO(z.read(n).decode("utf-8-sig")))) for n in tables}
print(json.dumps({"names": names, "readme": readme, "meta": meta, "rows": rows}))
`;

test('x-ray 2.0 and export: classify, approve, explore dependencies, export PDF and the current view', async () => {
  test.setTimeout(240_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-xray2-'));
  const make = path.join(work, 'make_workbook.py');
  writeFileSync(make, MAKE_WORKBOOK, 'utf8');
  const readZip = path.join(work, 'read_zip.py');
  writeFileSync(readZip, READ_ZIP, 'utf8');
  const wb = path.join(work, 'pattern.xlsx');
  runBackendPython(make, [wb]);
  const before = sha(wb);

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  await createProject(page, 'E2E X-Ray export');
  await attachFile(app, page, wb);
  await page.getByRole('navigation', { name: 'Sections' }).getByText('Workbook X-Ray', { exact: true }).click();
  await page.getByRole('button', { name: 'Analyze pattern.xlsx' }).click();
  const viewer = page.getByTestId('xray-viewer');
  await expect(viewer).toBeVisible({ timeout: 90_000 });

  // --- anomalies: listed with a class, approved as intentional, still listed
  await viewer.getByRole('tab', { name: /^Anomalies/ }).click();
  const panel = viewer.getByTestId('anomalies-panel');
  await expect(panel).toBeVisible();
  const table = panel.getByTestId('anomalies-table');
  const row = table.getByRole('row').filter({ hasText: 'C6' }).filter({ hasText: 'A6+B6' });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(/Critical|High|Medium|Low|Informational|Likely intentional/);
  const total = (await panel.getByTestId('anomalies-count').textContent()) ?? '';
  await row.getByRole('checkbox').check();
  await panel.getByTestId('approve-exceptions').click();
  await page.getByLabel('Note (optional)').fill('checked by hand');
  await page.getByTestId('approve-confirm').click();
  await expect(row).toContainText('approved');
  await expect(panel.getByTestId('xray-exceptions')).toContainText('matched');
  await expect(panel.getByTestId('xray-exceptions')).toContainText('checked by hand');
  await expect(panel.getByTestId('anomalies-count')).toHaveText(total);

  // --- dependency explorer: upstream and downstream of C6
  await viewer.getByRole('tab', { name: 'Dependency explorer' }).click();
  const explorer = viewer.getByTestId('dependency-explorer');
  await explorer.getByLabel('Find a cell, range or sheet').fill('Data!C6');
  await explorer.getByRole('button', { name: 'Search' }).click();
  await explorer.getByTestId('explorer-hits').getByRole('button', { name: /^Data!C6 / }).click();
  const result = explorer.getByTestId('explorer-result');
  await expect(result).toBeVisible({ timeout: 20_000 });
  await expect(result.getByTestId('explorer-upstream')).toContainText('Data!A6');
  await expect(result.getByTestId('explorer-upstream')).toContainText('Data!B6');
  await expect(result.getByTestId('explorer-downstream')).toContainText('Data!C13');

  // --- export the full report as PDF through the native Save dialog (stubbed to a temp path)
  const pdf = path.join(work, 'xray-report.pdf');
  await app.evaluate(({ dialog }, f) => {
    dialog.showSaveDialog = (async () => ({ canceled: false, filePath: f })) as typeof dialog.showSaveDialog;
  }, pdf);
  await viewer.getByTestId('export-button-workbook_xray').click();
  const dialog = page.getByTestId('export-dialog');
  await dialog.getByLabel(/PDF report/).check();
  await dialog.getByTestId('export-start').click();
  const conf = dialog.getByTestId('export-confirmation');
  await expect(conf).toBeVisible({ timeout: 90_000 });
  await expect(conf).toContainText('Saved as');
  await expect(conf).toContainText('Full report');
  expect(existsSync(pdf)).toBe(true);
  const pdfBytes = readFileSync(pdf);
  expect(pdfBytes.subarray(0, 5).toString('latin1')).toBe('%PDF-');
  expect(pdfBytes.length).toBeGreaterThan(2000);
  await page.keyboard.press('Escape');

  // --- export the current view (anomalies searched for C6) as CSV in a ZIP that states the filter
  await viewer.getByRole('tab', { name: /^Anomalies/ }).click();
  await panel.getByLabel('Search sheet, cell or difference').fill('C6');
  const shownText = (await panel.getByTestId('anomalies-count').textContent()) ?? '';
  const shown = Number(/^(\d+) of/.exec(shownText)?.[1]);
  expect(shown).toBeGreaterThan(0);
  const zip = path.join(work, 'xray-view.zip');
  await app.evaluate(({ dialog: d }, f) => {
    d.showSaveDialog = (async () => ({ canceled: false, filePath: f })) as typeof d.showSaveDialog;
  }, zip);
  await viewer.getByTestId('export-button-workbook_xray').click();
  await dialog.getByLabel(/Current view/).check();
  await expect(dialog.getByLabel(/PNG charts/)).toHaveCount(0);
  await dialog.getByLabel(/CSV \(ZIP\)/).check();
  await dialog.getByTestId('export-start').click();
  await expect(conf).toBeVisible({ timeout: 90_000 });
  await expect(conf).toContainText('Current view (filtered)');
  await expect(conf).toContainText(`${shown} of`);
  const z = JSON.parse(runBackendPython(readZip, [zip])) as { names: string[]; readme: string; meta: Record<string, unknown>; rows: Record<string, string[][]> };
  expect(z.names).toEqual(expect.arrayContaining(['metadata.json', 'README.txt']));
  expect(z.readme).toMatch(/filtered/i);
  expect(z.readme).toContain('C6');
  const csvTables = Object.values(z.rows);
  expect(csvTables).toHaveLength(1);
  expect(csvTables[0].length - 1).toBe(shown); // header + the rows shown on screen
  expect(csvTables[0][0][0]).toBe('Finding key');

  await app.close();
  expect(sha(wb)).toBe(before);
});
