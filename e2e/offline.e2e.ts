/**
 * Milestone P6: the whole desktop application works offline.
 *
 * Everything goes through the real app: the sandboxed renderer's bridge -> Electron main (validated IPC,
 * native dialogs stubbed to "select" files as a user would) -> the real backend process -> SQLite.
 * Covers: desktop start, backend start, file attach + inspection + X-Ray, schedule import from the
 * synthetic ward roster, solve, impact analysis, Excel export saved through the desktop, Data
 * Intelligence + Rule Engine on that export, review package export, reviewer response import,
 * verification, adding a proposed scenario and solving it, the Scheduling Lab and Review Center UI,
 * graceful shutdown.
 *
 * Run it with outbound networking unavailable (see docs/OFFLINE_VERIFICATION.md). Inside the app,
 * every renderer request is recorded; any request that is not to the app itself fails the test.
 * Set WF_OFFLINE_REPORT=<path> to write the measured results as JSON.
 */
import { expect, test, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtempSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { isProcessAlive, launchApp, REPO_ROOT, waitFor } from './helpers';

type Result<T = any> = { ok: true; status: number; data: T } | { ok: false; status: number; error: { code: string; message: string } };
const P = '/api/v1/projects';
const SOLVER = { time_limit_seconds: 3, random_seed: 0, workers: 1 };
const SHIFTS = [
  { id: 'D', name: 'Dag', start: '07:00', end: '15:30' },
  { id: 'K', name: 'Kväll', start: '13:30', end: '22:00', tags: ['evening'] },
  { id: 'N', name: 'Natt', start: '21:30', end: '07:30', workload_weight: 1.4, tags: ['night'] },
];
const KIND: Record<string, [string, string | null]> = {
  '07-15:30': ['shift', 'D'], '13:30-22': ['shift', 'K'], '21:30-07:30': ['shift', 'N'],
  Semester: ['absence', null], Ledig: ['off', null],
};
const PYTHON = path.join(REPO_ROOT, 'backend', '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const sha = (p: string) => createHash('sha256').update(readFileSync(p)).digest('hex');

async function api<T = any>(page: Page, method: string, apiPath: string, body?: unknown): Promise<Result<T>> {
  return page.evaluate(([m, p, b]) => {
    const w = window as unknown as { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<unknown> } } };
    return w.workforge.api.request(m as string, p as string, b);
  }, [method, apiPath, body] as const) as Promise<Result<T>>;
}

async function ok<T = any>(page: Page, method: string, apiPath: string, body?: unknown): Promise<T> {
  const r = await api<T>(page, method, apiPath, body);
  if (!r.ok) throw new Error(`${method} ${apiPath} -> ${r.status} ${JSON.stringify(r.error)}`);
  return r.data;
}

async function job(page: Page, method: string, apiPath: string, body?: unknown, timeoutMs = 300_000): Promise<any> {
  const started = await ok<{ id: string }>(page, method, apiPath, body);
  const end = Date.now() + timeoutMs;
  for (;;) {
    const j = await ok<any>(page, 'GET', `/api/v1/jobs/${started.id}`);
    if (['succeeded', 'failed', 'cancelled'].includes(j.status)) {
      if (j.status !== 'succeeded') throw new Error(`job ${apiPath} ${j.status}: ${JSON.stringify(j.error)}`);
      return j;
    }
    if (Date.now() > end) throw new Error(`job ${apiPath} timed out`);
    await page.waitForTimeout(100);
  }
}

test('offline: the whole desktop workflow runs with no network access', async () => {
  test.setTimeout(600_000);
  const t0 = Date.now();
  const report: Record<string, unknown> = { started: new Date().toISOString() };
  const work = mkdtempSync(path.join(os.tmpdir(), 'wf-offline-'));
  const roster = path.join(work, 'ward_roster.xlsx');
  execFileSync(PYTHON, ['-I', '-B', '-c', 'import importlib.util,sys;s=importlib.util.spec_from_file_location("w",sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);m.build(sys.argv[2])',
    path.join(REPO_ROOT, 'sample_data', 'ward_roster.py'), roster]);
  const rosterSha = sha(roster);

  // --- desktop + backend start
  const { app, page } = await launchApp();
  const requests: string[] = [];
  page.on('request', (r) => requests.push(r.url()));
  await expect(page.getByTestId('backend-health')).toBeVisible({ timeout: 60_000 });
  report.startup_seconds = (Date.now() - t0) / 1000;
  const backendPid = Number(/pid (\d+)/.exec((await page.getByTestId('backend-health').textContent()) ?? '')?.[1]);
  expect(backendPid).toBeGreaterThan(0);
  const status = await page.evaluate(() => (window as any).workforge.backend.getStatus());
  expect(status.state).toBe('ready');
  const health = await ok(page, 'GET', '/api/v1/system/health');
  report.health = health;

  const pickFile = async (file: string, kind: 'data' | 'review') => {
    await app.evaluate(({ dialog }, f) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [f] })) as typeof dialog.showOpenDialog;
    }, file);
    const r = await page.evaluate((k) => (window as any).workforge.files.pick({ kind: k }), kind);
    expect(r.ok, JSON.stringify(r)).toBe(true);
    return r.data[0].grant_id as string;
  };
  const saveAs = async (file: string) => {
    await app.evaluate(({ dialog }, f) => {
      dialog.showSaveDialog = (async () => ({ canceled: false, filePath: f })) as typeof dialog.showSaveDialog;
    }, file);
  };

  // --- case, SQLite project, attach the roster through the native dialog
  const project = await ok(page, 'POST', P, { name: 'Avdelning 7 (offline)', description: '' });
  const pid = project.id as string;
  const file = await ok(page, 'POST', `${P}/${pid}/files`, { grant_id: await pickFile(roster, 'data') });
  await job(page, 'POST', `${P}/${pid}/files/${file.id}/inspect`, {});
  const inspection = (await ok(page, 'GET', `${P}/${pid}/files/${file.id}/inspection`)).inspection;
  const xray = await job(page, 'POST', `${P}/${pid}/files/${file.id}/xray`, {});
  report.file_intelligence = { sheets: inspection.sheets?.length, tables: inspection.tables?.length, xray_id: xray.result.xray_id };

  // --- schedule import
  await job(page, 'POST', `${P}/${pid}/files/${file.id}/schedule-import`);
  const rec = await ok(page, 'GET', `${P}/${pid}/files/${file.id}/schedule-import`);
  const c = rec.proposal.candidates[0];
  expect(c.sheet).toBe('Schema');
  expect(c.people).toHaveLength(14);
  const applied = await ok(page, 'POST', `${P}/${pid}/schedule-imports/${rec.import_id}/apply`, {
    sha256: rec.proposal.sha256, candidate_id: c.candidate_id, model_name: 'Avdelning 7', empty_means: 'off',
    empty_confirmed: true, derive_demand: true,
    people: c.people.map((p: any) => ({ index: p.index, include: true })),
    values: c.values.map((v: any) => ({ value: v.value, kind: KIND[v.value][0], shift_id: KIND[v.value][1], confirmed: true })),
    shifts: SHIFTS, shift_times_confirmed: true,
  });
  const model = await ok(page, 'GET', `${P}/${pid}/scheduling/models/${applied.model_id}`);

  // --- scheduling: solve, impact analysis
  const runJob = await job(page, 'POST', `${P}/${pid}/scheduling/runs`, { problem: model.problem, solver: SOLVER });
  const run = await ok(page, 'GET', `${P}/${pid}/scheduling/runs/${runJob.result.run_id}`);
  const base = run.baseline;
  expect(['feasible', 'optimal']).toContain(base.status);
  expect(base.hard_violations).toHaveLength(0);
  expect(base.coverage_shortfalls).toHaveLength(0);
  report.solve = { status: base.status, quality: base.optimisation.quality, max_abs_deviation: base.fairness.max_abs_deviation,
    wall_time_seconds: base.wall_time_seconds, assignments: base.assignments?.length };
  const impJob = await job(page, 'POST', `${P}/${pid}/scheduling/models/${model.id}/impact`, {
    changes: [{ kind: 'add_employee', employee: { id: 'new01', name: 'Ny sjuksköterska', team: 'Avd 1' } }], run_id: run.id,
  });
  const impact = (await ok(page, 'GET', `${P}/${pid}/scheduling/impacts/${impJob.result.impact_id}`)).report;
  expect(impact.workbook.status).toBe('analysed');
  report.impact = { risks: impact.risks.map((r: any) => r.id).sort(), dependents: impact.workbook.dependents.length };

  // --- Excel export, saved through the desktop; Data Intelligence + Rule Engine on it
  const expJob = await job(page, 'POST', `${P}/${pid}/scheduling/exports`, { run_id: run.id, mode: 'new_workbook' });
  const savedXlsx = path.join(work, 'schema-export.xlsx');
  await saveAs(savedXlsx);
  const savedX = await page.evaluate(([p, e]) => (window as any).workforge.files.saveScheduleExport(p, e), [pid, expJob.result.export_id]);
  expect(savedX.ok && savedX.data.saved, JSON.stringify(savedX)).toBe(true);
  const exportFile = await ok(page, 'POST', `${P}/${pid}/files`, { grant_id: await pickFile(savedXlsx, 'data') });
  await job(page, 'POST', `${P}/${pid}/files/${exportFile.id}/inspect`, {});
  const exIns = (await ok(page, 'GET', `${P}/${pid}/files/${exportFile.id}/inspection`)).inspection;
  const table = exIns.tables.find((t: any) => t.sheet === 'Assignments');
  expect(table.row_count).toBe(base.assignments.length);
  await job(page, 'POST', `${P}/${pid}/files/${exportFile.id}/quality`, { table_id: table.table_id });
  const quality = await ok(page, 'GET', `${P}/${pid}/files/${exportFile.id}/quality?table_id=${encodeURIComponent(table.table_id)}`);
  expect(quality.report.row_count).toBe(table.row_count);
  await ok(page, 'POST', `${P}/${pid}/rules`, {
    name: 'Shift at most 8 hours', binding: { file_id: exportFile.id, table_id: table.table_id },
    body: { kind: 'row', condition: { type: 'compare', op: 'le', left: { type: 'column', name: 'Hours' }, right: { type: 'literal', value: 8 } } },
  });
  const ruleJob = await job(page, 'POST', `${P}/${pid}/rules/runs`, {});
  const ruleResult = (await ok(page, 'GET', `${P}/${pid}/rules/runs/${ruleJob.result.run_id}`)).results[0];
  expect(ruleResult.status).toBe('violated');
  report.export_analysis = { export_bytes: statSync(savedXlsx).size, assignments_rows: table.row_count,
    quality_rows: quality.report.row_count, rule_status: ruleResult.status, rule_violations: ruleResult.violation_count };

  // --- review package export, saved through the desktop
  const revJob = await job(page, 'POST', `${P}/${pid}/reviews/exports`, {
    mode: 'metadata_only', format: 'json', project_file_ids: [file.id], schedule_model_ids: [model.id], user_confirmed_contents: true,
  });
  const pkgPath = path.join(work, 'review_package.json');
  await saveAs(pkgPath);
  const savedP = await page.evaluate(([p, e]) => (window as any).workforge.files.saveExport(p, e), [pid, revJob.result.review_id]);
  expect(savedP.ok && savedP.data.saved, JSON.stringify(savedP)).toBe(true);
  const pkgText = readFileSync(pkgPath, 'utf8');
  const pkg = JSON.parse(pkgText);
  const names = readFileSync(path.join(REPO_ROOT, 'sample_data', 'ward_roster.py'), 'utf8').match(/NAMES = \[([^\]]*)\]/)![1]
    .match(/"([^"]+)"/g)!.map((s) => s.slice(1, -1));
  expect(names).toHaveLength(14);
  expect(names.filter((n) => pkgText.includes(n))).toEqual([]);
  report.review_package = { review_id: pkg.review_id, findings: pkg.findings.length, bytes: pkgText.length };

  // --- reviewer response (hand-written, ids copied from the package), imported through the dialog
  const m = pkg.scheduling.models[0];
  const emp = m.employees.map((e: any) => e.id);
  const proposal = (id: string, claim: string, changes: unknown[]) => ({
    finding_id: id, category: 'scheduling_recommendation', finding_type: 'recommendation', severity: 'medium',
    confidence: 'medium', claim, independently_verifiable: true, location: { description: `Scheduling model ${m.model_id}` },
    suggested_verification: { method: 'schedule_scenario', parameters: {
      model_id: m.model_id, problem_fingerprint: m.problem_fingerprint, changes, claim: 'feasible', time_limit_seconds: 3 } },
  });
  const response = {
    protocol: 'WRP', protocol_version: '1.0', document_type: 'review_response', review_id: pkg.review_id,
    project_id: pkg.project_id, round: pkg.round + 1, reviewer: { provider: 'Claude', review_type: 'independent_review' },
    summary: 'Representative response (hand-written for the offline test).',
    findings: [
      proposal('C002', `Reducing ${emp[0]} to 80 % still allows a schedule that meets every minimum.`,
        [{ kind: 'set_fte', employee_id: emp[0], fte: 0.8 }]),
      proposal('C004', 'Granting the same leave week to seven people is still workable.',
        emp.slice(0, 7).map((e: string) => ({ kind: 'absence', employee_id: e, from_day: 14, to_day: 20 }))),
      proposal('C005', 'Moving e099 to part time is harmless.', [{ kind: 'set_fte', employee_id: 'e099', fte: 0.5 }]),
    ],
  };
  const respPath = path.join(work, 'claude_response.json');
  writeFileSync(respPath, JSON.stringify(response, null, 1), 'utf8');
  const imp = await ok(page, 'POST', `${P}/${pid}/reviews/imports`, { grant_id: await pickFile(respPath, 'review') });
  expect(imp.linked_export).toBeTruthy();
  expect(imp.warnings.some((w: string) => w.includes('e099') && w.includes('C005'))).toBe(true);
  await job(page, 'POST', `${P}/${pid}/reviews/imports/${imp.import_id}/verify-all`, {}, 900_000);
  const findings = await ok<any[]>(page, 'GET', `${P}/${pid}/reviews/findings?import_id=${encodeURIComponent(imp.import_id)}`);
  const byId = Object.fromEntries(findings.map((f) => [f.finding_id, f]));
  const statuses = Object.fromEntries(findings.map((f) => [f.finding_id, f.current_status]));
  expect(statuses).toEqual({ C002: 'CONFIRMED', C004: 'CONTRADICTED', C005: 'NOT_VERIFIABLE' });
  report.review_import = { warnings: imp.warnings.length, statuses };

  // --- add the confirmed proposal as a scenario and solve it
  const withScenario = await ok(page, 'POST', `${P}/${pid}/reviews/findings/${byId.C002.id}/schedule-scenario`, {});
  const scenario = withScenario.scenarios.at(-1);
  const labJob = await job(page, 'POST', `${P}/${pid}/scheduling/runs`, { problem: withScenario.problem, scenarios: [scenario], solver: SOLVER });
  const lab = await ok(page, 'GET', `${P}/${pid}/scheduling/runs/${labJob.result.run_id}`);
  const sc = lab.scenarios[0].result;
  expect(['feasible', 'optimal']).toContain(sc.status);
  expect(sc.hard_violations).toHaveLength(0);
  report.scenario = { id: scenario.id, status: sc.status, max_abs_deviation: sc.fairness.max_abs_deviation };

  // --- the UI shows the same data (renderer, offline)
  const nav = page.getByRole('navigation', { name: 'Sections' });
  await nav.getByText('Scheduling Lab', { exact: true }).click();
  await expect(page.getByText('Avdelning 7', { exact: true }).first()).toBeVisible({ timeout: 30_000 });
  await nav.getByText('Review Center', { exact: true }).click();
  await expect(page.getByRole('cell', { name: revJob.result.review_id }).first()).toBeVisible({ timeout: 30_000 });
  await page.getByRole('tab', { name: 'Findings & verification' }).click();
  await expect(page.getByText(/C002/).first()).toBeVisible({ timeout: 30_000 });

  // --- no request left the app: only the app protocol, devtools, data/blob URLs
  const outside = requests.filter((u) => !/^(app:\/\/workforge\/|devtools:|data:|blob:|about:)/i.test(u));
  report.renderer_requests = { total: requests.length, outside_app: outside };
  expect(outside).toEqual([]);

  // --- graceful shutdown; the original roster is unchanged
  await app.close();
  expect(await waitFor(() => !isProcessAlive(backendPid), 15_000)).toBe(true);
  expect(sha(roster)).toBe(rosterSha);
  report.backend_pid = backendPid;
  report.total_seconds = (Date.now() - t0) / 1000;
  if (process.env.WF_OFFLINE_REPORT) writeFileSync(process.env.WF_OFFLINE_REPORT, JSON.stringify(report, null, 2), 'utf8');
});
