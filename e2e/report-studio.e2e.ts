/**
 * Report Studio acceptance: a real Statistics Lab result (synthetic CSV attached through the stubbed native dialog,
 * analysis run as a backend job) is put into a report through the UI, the preview shows it with its findings and
 * methodology, and Save as HTML writes a self-contained file through the native Save dialog (stubbed path).
 */
import { expect, test } from '@playwright/test';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { launchApp } from './helpers';

type Req = (m: string, p: string, b?: unknown) => Promise<{ ok: boolean; data?: unknown; error?: unknown }>;

test('report studio: build a report from a statistics result, preview it and save it as HTML', async () => {
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-report-'));
  const csv = path.join(work, 'hours.csv');
  writeFileSync(csv, ['Id,Dept,Hours', '1,Ops,10', '2,Sales,20', '3,Ops,20', '4,Sales,30', '5,Ops,30', '6,Sales,40', '7,Ops,40', '8,Sales,50'].join('\n') + '\n', 'utf8');
  const out = path.join(work, 'saved-report.html');

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });

  const project = await page.evaluate(async () => {
    const req = (window as unknown as { workforge: { api: { request: Req } } }).workforge.api.request;
    return req('POST', '/api/v1/projects', { name: 'E2E Reports', description: '' });
  });
  expect(project.ok).toBe(true);
  const projectId = (project.data as { id: string }).id;

  // Attach the CSV through File Explorer (native dialog stubbed to return the synthetic file).
  await app.evaluate(({ dialog }, file) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as typeof dialog.showOpenDialog;
  }, csv);
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await expect(page.getByRole('button', { name: 'Inspect hours.csv' })).toBeVisible({ timeout: 20_000 });

  // A real analysis result in the results index: descriptive statistics of Hours, run as a backend job.
  const job = await page.evaluate(async (pid) => {
    const req = (window as unknown as { workforge: { api: { request: Req } } }).workforge.api.request;
    const files = (await req('GET', `/api/v1/projects/${pid}/files`)).data as { id: string }[];
    const started = await req('POST', `/api/v1/projects/${pid}/statistics/runs`, { file_id: files[0].id, table_id: 'data', analysis: 'descriptive', variables: ['Hours'] });
    if (!started.ok) return { status: 'start_failed', error: started.error };
    const id = (started.data as { id: string }).id;
    for (let i = 0; i < 240; i++) {
      const j = (await req('GET', `/api/v1/jobs/${id}`)).data as { status: string };
      if (['succeeded', 'failed', 'cancelled'].includes(j.status)) return j;
      await new Promise((r) => setTimeout(r, 250));
    }
    return { status: 'timeout' };
  }, projectId);
  expect(job.status).toBe('succeeded');

  // Build the report in Report Studio.
  await nav.getByText('Report Studio', { exact: true }).click();
  await page.getByRole('button', { name: 'New report' }).click();
  const editor = page.getByTestId('report-editor');
  await editor.getByLabel('Title', { exact: true }).fill('Workload review E2E');
  await editor.getByLabel('Audience', { exact: true }).fill('Management');
  const add = page.getByRole('group', { name: 'Add section' });
  await add.getByRole('button', { name: 'Text' }).click();
  await editor.getByLabel('Section 1 text').fill('Plain <b>text</b> written by the author.');
  await add.getByRole('button', { name: 'Result', exact: true }).click();
  const resultSelect = editor.getByLabel('Section 2 result');
  const value = await resultSelect.locator('option', { hasText: 'Descriptive statistics' }).first().getAttribute('value');
  expect(value).toMatch(/^RES-\d{8}-[0-9a-f]{12}$/);
  await resultSelect.selectOption(value!);
  await add.getByRole('button', { name: 'Methodology' }).click();
  await page.getByRole('button', { name: 'Save', exact: true }).click();

  // Preview of the saved report: the result with unit/basis metrics, class-grouped findings and the methodology.
  const preview = page.getByTestId('report-preview');
  await expect(preview.getByRole('table', { name: `Metrics of ${value}` })).toBeVisible({ timeout: 30_000 });
  await expect(preview).toContainText('Plain <b>text</b> written by the author.');
  await expect(preview.locator('[data-testid^="finding-group-"]').first()).toBeVisible();
  await expect(preview.getByRole('region', { name: 'Methodology' })).toContainText(value!);
  await expect(preview.getByTestId('missing-result')).toHaveCount(0);

  // Save as HTML through the native Save dialog (stubbed to a temp path).
  await app.evaluate(({ dialog }, file) => {
    dialog.showSaveDialog = (async () => ({ canceled: false, filePath: file })) as typeof dialog.showSaveDialog;
  }, out);
  await page.getByRole('button', { name: 'Save as HTML' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Saved' })).toBeVisible({ timeout: 30_000 });
  const html = readFileSync(out, 'utf8');
  expect(html.startsWith('<!DOCTYPE html>')).toBe(true);
  expect(html).toContain('Workload review E2E');
  expect(html).toContain('Plain &lt;b&gt;text&lt;/b&gt; written by the author.');
  expect(html).toContain('Methodology');
  expect(html).toMatch(/Findings: (Facts|Calculations|Assumptions|Inferences|Recommendations|Unverified statements|Limitations) \(\d+\)/);
  expect(html.toLowerCase()).not.toContain('<script');

  // The rendering is traceable in the results index (module "report").
  const rendered = await page.evaluate(async (pid) => {
    const req = (window as unknown as { workforge: { api: { request: Req } } }).workforge.api.request;
    return (await req('GET', `/api/v1/projects/${pid}/results?module=report`)).data as { quality: string }[];
  }, projectId);
  expect(rendered.map((r) => r.quality)).toEqual(['html']);

  await app.close();
});
