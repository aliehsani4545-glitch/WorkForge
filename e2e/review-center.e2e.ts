/**
 * Review Center acceptance: export a review package for an inspected synthetic CSV, import a
 * hand-written, structured WRP review response for that package (no AI service is involved: the
 * response is synthetic test data), then verify its findings with WorkForge's own deterministic
 * methods and see their statuses. One claim is true (duplicate records exist), one is false (a
 * column with no missing values is claimed to have some).
 */
import { expect, test } from '@playwright/test';
import { mkdtempSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { bridgeRequest, createProject, launchApp, stubOpenDialog } from './helpers';

test('review center: export a package, import a structured response, verify findings', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-review-'));
  const csv = path.join(work, 'staff.csv');
  // The row "4,Dana,Ops,35" appears twice; Name has no missing value.
  const rows = ['Id,Name,Dept,Hours', '1,Alice,Ops,40', '2,Bob,Sales,38', '4,Dana,Ops,35', '4,Dana,Ops,35', '5,Erik,Sales,30'];
  writeFileSync(csv, rows.join('\n') + '\n', 'utf8');

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const pid = await createProject(page, 'E2E Review');

  // Attach and inspect the CSV (only inspected files can be described in a package).
  await stubOpenDialog(app, [csv]);
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await page.getByRole('button', { name: 'Inspect staff.csv' }).click();
  await expect(page.getByRole('button', { name: 'Re-inspect staff.csv' })).toBeVisible({ timeout: 60_000 });

  // 1. Export a review package that includes the file.
  await nav.getByText('Review Center', { exact: true }).click();
  await expect(page.getByTestId('review-center-project')).toBeVisible({ timeout: 20_000 });
  await page.getByLabel('staff.csv', { exact: true }).check();
  await page.getByRole('button', { name: 'Preview contents' }).click();
  await expect(page.getByTestId('export-preview')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('privacy-notice')).not.toBeEmpty();
  await page.getByLabel('I have reviewed what will be included').check();
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  const success = page.getByTestId('export-success');
  await expect(success).toBeVisible({ timeout: 60_000 });

  const exportsList = await bridgeRequest<Array<{ review_id: string }>>(page, 'GET', `/api/v1/projects/${pid}/reviews/exports`);
  expect(exportsList.ok).toBe(true);
  expect(exportsList.data).toHaveLength(1);
  const reviewId = exportsList.data![0]!.review_id;
  await expect(success).toContainText(reviewId);

  // The ids a reviewer would copy from the package.
  const files = await bridgeRequest<Array<{ id: string; name: string }>>(page, 'GET', `/api/v1/projects/${pid}/files`);
  const fileId = files.data!.find((f) => f.name === 'staff.csv')!.id;
  const tables = await bridgeRequest<string[]>(page, 'GET', `/api/v1/projects/${pid}/files/${fileId}/tables`);
  const tableId = tables.data![0]!;

  // 2. A synthetic, hand-written structured response (WRP 1.0) for that package.
  const response = {
    protocol: 'WRP',
    protocol_version: '1.0',
    document_type: 'review_response',
    review_id: reviewId,
    project_id: pid,
    reviewer: { provider: 'Human', review_type: 'independent_review' },
    findings: [
      {
        finding_id: 'F001',
        category: 'data_quality',
        severity: 'medium',
        location: { file: 'staff.csv', table: tableId },
        claim: 'staff.csv contains duplicate records.',
        evidence: ['Two rows look identical.'],
        suggested_verification: { method: 'duplicate_records', parameters: { file_id: fileId, table_id: tableId } },
        confidence: 'high',
        requires_human_review: false,
      },
      {
        finding_id: 'F002',
        category: 'data_quality',
        severity: 'low',
        location: { file: 'staff.csv', table: tableId, column: 'Name' },
        claim: 'The Name column has missing values.',
        suggested_verification: { method: 'missing_values', parameters: { file_id: fileId, table_id: tableId, column: 'Name' } },
        confidence: 'low',
        requires_human_review: false,
      },
    ],
  };
  const responseFile = path.join(work, 'review_response.json');
  writeFileSync(responseFile, JSON.stringify(response, null, 1), 'utf8');

  // 3. Import it through the stubbed dialog.
  await stubOpenDialog(app, [responseFile]);
  const sections = page.getByRole('tablist', { name: 'Review Center sections' });
  await sections.getByRole('tab', { name: 'Import review' }).click();
  await page.getByRole('button', { name: 'Choose file…' }).click();
  const summary = page.getByTestId('import-summary');
  await expect(summary).toBeVisible({ timeout: 30_000 });
  await expect(summary).toContainText(reviewId);
  await expect(summary).toContainText(`Yes (${reviewId})`); // linked to our export
  await expect(summary).toContainText('Structured WRP review');
  await expect(summary).toContainText('None - every finding passed schema validation.');

  // 4. Findings start pending; verify F001 from its detail.
  await summary.getByRole('button', { name: 'Review findings' }).click();
  const external = page.getByRole('table', { name: 'External reviewer findings' });
  await expect(external.getByRole('row')).toHaveCount(3);
  const f1 = external.getByRole('row').filter({ hasText: 'F001' });
  await expect(f1).toContainText('Pending');
  await f1.click();
  const detail = page.getByTestId('finding-detail');
  await expect(detail.getByTestId('original-claim')).toContainText('staff.csv contains duplicate records.');
  await detail.getByRole('button', { name: 'Verify', exact: true }).click();
  const current = detail.getByTestId('current-verification');
  await expect(current).toBeVisible({ timeout: 60_000 });
  await expect(current).toContainText('duplicate_records');
  await expect(detail.getByRole('button', { name: 'Re-verify' })).toBeVisible();
  await expect(f1).toContainText('Confirmed', { timeout: 20_000 });

  // 5. Verify the remaining pending finding with "Verify all pending": the false claim is contradicted.
  await page.getByRole('button', { name: 'Verify all pending' }).click();
  const result = page.getByTestId('verify-all-result');
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toContainText('Verified 1 finding(s)');
  await expect(result).toContainText('Contradicted');
  await expect(external.getByRole('row').filter({ hasText: 'F002' })).toContainText('Contradicted', { timeout: 20_000 });
  await expect(f1).toContainText('Confirmed');

  await app.close();
});

test('review center: an optimization proposal is verified and saved as a new model only on request', async () => {
  test.setTimeout(180_000);
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-e2e-review-opt-'));
  const csv = path.join(work, 'plan.csv');
  writeFileSync(csv, ['Id,Hours', '1,4', '2,6'].join('\n') + '\n', 'utf8');

  const { app, page } = await launchApp();
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  const pid = await createProject(page, 'E2E Review Optimization');
  const model = {
    name: 'Mix',
    variables: [{ name: 'x', kind: 'integer', lower: 0, upper: 10 }, { name: 'y', kind: 'integer', lower: 0, upper: 10 }],
    constraints: [{ name: 'cap', terms: [{ var: 'x', coef: 1 }, { var: 'y', coef: 1 }], sense: 'le', rhs: 4 }],
    objectives: [{ name: 'profit', sense: 'maximize', terms: [{ var: 'x', coef: 3 }, { var: 'y', coef: 2 }] }],
  };
  const saved = await bridgeRequest<{ id: string }>(page, 'POST', `/api/v1/projects/${pid}/optimization/models`, { name: 'Mix', model });
  expect(saved.ok).toBe(true);
  const modelId = saved.data!.id;

  await stubOpenDialog(app, [csv]);
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await page.getByRole('button', { name: 'Inspect plan.csv' }).click();
  await expect(page.getByRole('button', { name: 'Re-inspect plan.csv' })).toBeVisible({ timeout: 60_000 });

  // Export with the optimization model included (metadata_only mode allows models).
  await nav.getByText('Review Center', { exact: true }).click();
  await expect(page.getByTestId('review-center-project')).toBeVisible({ timeout: 20_000 });
  await page.getByLabel('plan.csv', { exact: true }).check();
  await page.getByTestId('export-optimization-models').getByLabel('Mix (v1)').check();
  await page.getByRole('button', { name: 'Preview contents' }).click();
  await expect(page.getByTestId('export-preview')).toContainText('saved optimization model', { timeout: 30_000 });
  await page.getByLabel('I have reviewed what will be included').check();
  await page.getByRole('button', { name: 'Export', exact: true }).click();
  await expect(page.getByTestId('export-success')).toBeVisible({ timeout: 60_000 });
  const exportsList = await bridgeRequest<Array<{ review_id: string }>>(page, 'GET', `/api/v1/projects/${pid}/reviews/exports`);
  const reviewId = exportsList.data![0]!.review_id;

  // A hand-written proposal: raise the capacity to 6 and claim a better objective (11 -> 17).
  const response = {
    protocol: 'WRP', protocol_version: '1.0', document_type: 'review_response', review_id: reviewId, project_id: pid,
    reviewer: { provider: 'Human', review_type: 'independent_review' },
    findings: [{
      finding_id: 'O001', category: 'optimization_recommendation', finding_type: 'recommendation', severity: 'medium',
      confidence: 'medium', claim: 'Raising the capacity to 6 increases profit.',
      suggested_verification: { method: 'optimization_scenario', parameters: {
        model_id: modelId, claim: 'better', time_limit_seconds: 5, changes: [{ kind: 'set_rhs', constraint: 'cap', value: 6 }] } },
    }],
  };
  const responseFile = path.join(work, 'review_response.json');
  writeFileSync(responseFile, JSON.stringify(response, null, 1), 'utf8');
  await stubOpenDialog(app, [responseFile]);
  const sections = page.getByRole('tablist', { name: 'Review Center sections' });
  await sections.getByRole('tab', { name: 'Import review' }).click();
  await page.getByRole('button', { name: 'Choose file…' }).click();
  const summary = page.getByTestId('import-summary');
  await expect(summary).toContainText('None - every finding passed schema validation.', { timeout: 30_000 });

  await summary.getByRole('button', { name: 'Review findings' }).click();
  const row = page.getByRole('table', { name: 'External reviewer findings' }).getByRole('row').filter({ hasText: 'O001' });
  await row.click();
  const detail = page.getByTestId('finding-detail');
  await detail.getByRole('button', { name: 'Verify', exact: true }).click();
  await expect(detail.getByTestId('current-verification')).toContainText('optimization_scenario', { timeout: 60_000 });
  await expect(row).toContainText('Confirmed', { timeout: 20_000 });

  // Verification saved nothing; the user saves the proposal as a new model.
  let models = await bridgeRequest<Array<{ id: string }>>(page, 'GET', `/api/v1/projects/${pid}/optimization/models`);
  expect(models.data!.map((m) => m.id)).toEqual([modelId]);
  const proposal = detail.getByTestId('optimization-proposal');
  await proposal.getByRole('button', { name: 'Save as new model' }).click();
  await expect(proposal.getByRole('status')).toContainText('Saved as Mix · review', { timeout: 20_000 });
  models = await bridgeRequest<Array<{ id: string }>>(page, 'GET', `/api/v1/projects/${pid}/optimization/models`);
  expect(models.data!).toHaveLength(2);
  const original = await bridgeRequest<{ model: { constraints: Array<{ rhs: number }> } }>(page, 'GET', `/api/v1/projects/${pid}/optimization/models/${modelId}`);
  expect(original.data!.model.constraints[0]!.rhs).toBe(4);

  await app.close();
});
