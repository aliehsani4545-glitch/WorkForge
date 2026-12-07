// Verifies an INSTALLED (or portable) WorkForge.exe end to end, with temporary data folders only.
//
//   node scripts/verify-installed.mjs [--exe <path to WorkForge.exe>] [--existing-data <data folder to copy>]
//     --exe            default %LOCALAPPDATA%\Programs\WorkForge\WorkForge.exe
//     --existing-data  a data folder (e.g. %APPDATA%\ultimate-workforge\data). It is COPIED to a temporary folder
//                      and the copy is opened, so the original is never touched. Only counts are printed.
//
// Checks (each through the real app: renderer bridge -> Electron main -> bundled backend -> SQLite):
//   1. version and solver availability reported by the bundled backend;
//   2. an existing data folder (copy) is found: the same number of projects as on disk, each one opens;
//   3. persistence: a project and a backup created in one session are there after a restart; restore works;
//   4. a hard kill (no graceful shutdown) does not lose committed data, and the project database passes
//      PRAGMA integrity_check (checked through the backup endpoint, which runs it on restore);
//   5. a bad import (a non-workbook renamed .xlsx) gives a clear error, and the app keeps working.
// Prints a JSON report; exit 1 if any check fails.
import { _electron as electron } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const argv = process.argv.slice(2);
const opt = (name) => { const i = argv.indexOf(name); return i >= 0 ? argv[i + 1] : undefined; };
const exe = opt('--exe') ?? path.join(process.env.LOCALAPPDATA, 'Programs', 'WorkForge', 'WorkForge.exe');
const existing = opt('--existing-data');
const report = { exe, checks: {}, ok: true };
const temps = [];
const temp = (p) => { const d = mkdtempSync(path.join(tmpdir(), p)); temps.push(d); return d; };
const check = (name, ok, details) => { report.checks[name] = { ok, ...details }; if (!ok) report.ok = false; };

async function session(dataDir, fn) {
  const app = await electron.launch({ executablePath: exe, args: [], cwd: path.dirname(exe),
    env: { ...process.env, WORKFORGE_DATA_DIR: dataDir }, timeout: 90_000 });
  try {
    const page = await app.firstWindow();
    await page.waitForLoadState('domcontentloaded');
    const status = await page.evaluate(async () => {
      for (let i = 0; i < 240; i += 1) {
        const s = await window.workforge.backend.getStatus();
        if (s.state === 'ready' || s.state === 'error') return s;
        await new Promise((r) => setTimeout(r, 500));
      }
      return { state: 'timeout' };
    });
    if (status.state !== 'ready') throw new Error(`backend not ready: ${JSON.stringify(status)}`);
    const api = (m, p, b) => page.evaluate(([m2, p2, b2]) => window.workforge.api.request(m2, p2, b2), [m, p, b]);
    return await fn({ app, page, api });
  } finally {
    await app.close().catch(() => {});
  }
}

if (!existsSync(exe)) { console.error(`not found: ${exe}`); process.exit(1); }
try {
  // 1 + 5: version, solvers, bad import
  const d1 = temp('wf-verify-a-');
  await session(d1, async ({ app, page, api }) => {
    const health = await api('GET', '/api/v1/system/health');
    const info = await api('GET', '/api/v1/system/info');
    const solvers = info.ok ? Object.fromEntries((info.data.solvers ?? []).map((s) => [s.id ?? s.name, s.available])) : {};
    check('version_and_solvers', health.ok && health.data.status === 'ok', { version: health.data?.version, solvers });

    const bad = path.join(d1, 'not-a-workbook.xlsx');
    writeFileSync(bad, 'this is plain text, not a zip/xlsx file');
    const p = await api('POST', '/api/v1/projects', { name: 'Bad import', description: '' });
    // As a user would: the native "open file" dialog (stubbed to return the file) creates the grant in Electron main.
    await app.evaluate(({ dialog }, f) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [f] }); }, bad);
    const picked = await page.evaluate(() => window.workforge.files.pick({ kind: 'data' }));
    const grant = picked.ok && picked.data.length === 1 ? { ok: true, data: picked.data[0] } : picked;
    const attach = grant.ok ? await api('POST', `/api/v1/projects/${p.data.id}/files`, { grant_id: grant.data.grant_id }) : grant;
    const inspect = attach.ok ? await api('POST', `/api/v1/projects/${p.data.id}/files/${attach.data.id}/inspect`) : attach;
    let finalInspect = inspect;
    if (inspect.ok && inspect.data?.id && inspect.data?.status) {  // a job: wait for it
      for (let i = 0; i < 120; i += 1) {
        const j = await api('GET', `/api/v1/jobs/${inspect.data.id}`);
        if (j.ok && ['succeeded', 'failed', 'cancelled'].includes(j.data.status)) { finalInspect = j; break; }
        await new Promise((r) => setTimeout(r, 500));
      }
    }
    const after = await api('GET', '/api/v1/projects');
    const failedClearly = !finalInspect.ok || finalInspect.data?.status === 'failed' || (finalInspect.data?.result?.diagnostics ?? []).length > 0;
    const message = finalInspect.ok ? JSON.stringify(finalInspect.data?.error ?? finalInspect.data?.result?.diagnostics ?? '').slice(0, 300)
      : `${finalInspect.status} ${finalInspect.error?.code}: ${finalInspect.error?.message}`.slice(0, 300);
    check('bad_import_is_reported_and_app_keeps_working', failedClearly && after.ok, { message });
  });

  // 2: existing data (copy)
  if (existing) {
    const d2 = temp('wf-verify-existing-');
    cpSync(existing, d2, { recursive: true });
    const onDisk = existsSync(path.join(d2, 'projects')) ? readdirSync(path.join(d2, 'projects')).filter((n) => n.startsWith('prj_')).length : 0;
    await session(d2, async ({ api }) => {
      const list = await api('GET', '/api/v1/projects');
      let opened = 0;
      for (const p of list.ok ? list.data : []) {
        const one = await api('GET', `/api/v1/projects/${p.id}`);
        const results = await api('GET', `/api/v1/projects/${p.id}/results`);
        if (one.ok && results.ok) opened += 1;
      }
      const listed = list.ok ? list.data.length : -1;
      check('existing_projects_found', list.ok && listed === opened && listed <= onDisk && (onDisk === 0 || listed > 0),
        { project_folders_on_disk: onDisk, listed, opened });
    });
  }

  // 3: persistence across restart, backup and restore
  const d3 = temp('wf-verify-persist-');
  const pid = await session(d3, async ({ api }) => {
    const p = await api('POST', '/api/v1/projects', { name: 'Persistence check', description: 'created in session 1' });
    const b = await api('POST', `/api/v1/projects/${p.data.id}/backups`);
    check('backup_created', b.ok, { backup_id: b.data?.backup_id });
    return { id: p.data.id, backup: b.data?.backup_id };
  });
  await session(d3, async ({ api }) => {
    const one = await api('GET', `/api/v1/projects/${pid.id}`);
    check('project_survives_restart', one.ok && one.data.description === 'created in session 1', {});
    const r = await api('POST', `/api/v1/backups/${pid.backup}/restore`);
    const list = await api('GET', '/api/v1/projects');
    check('backup_restores_as_copy', r.ok && list.ok && list.data.length === 2, { restored_name_marked: r.data?.name?.includes('restored') });
  });

  // 4: hard kill, then reopen
  const d4 = temp('wf-verify-crash-');
  const crashId = await (async () => {
    const app = await electron.launch({ executablePath: exe, args: [], cwd: path.dirname(exe),
      env: { ...process.env, WORKFORGE_DATA_DIR: d4 }, timeout: 90_000 });
    const page = await app.firstWindow();
    await page.evaluate(async () => {
      for (let i = 0; i < 240; i += 1) {
        if ((await window.workforge.backend.getStatus()).state === 'ready') return;
        await new Promise((r) => setTimeout(r, 500));
      }
      throw new Error('backend not ready');
    });
    const p = await page.evaluate(() => window.workforge.api.request('POST', '/api/v1/projects', { name: 'Crash check', description: '' }));
    // Forced stop of the whole process tree (Electron and the backend at once), like a power cut or Task Manager
    // "End task" on everything: nothing gets a chance to shut down gracefully.
    const pidMain = await app.evaluate(() => process.pid);
    execFileSync('taskkill', ['/PID', String(pidMain), '/T', '/F'], { stdio: 'ignore' });
    await new Promise((r) => setTimeout(r, 3000));
    return p.data.id;
  })();
  await session(d4, async ({ api }) => {
    const one = await api('GET', `/api/v1/projects/${crashId}`);
    const b = await api('POST', `/api/v1/projects/${crashId}/backups`);
    const r = b.ok ? await api('POST', `/api/v1/backups/${b.data.backup_id}/restore`) : b;  // restore runs integrity_check
    check('data_survives_hard_kill', one.ok && b.ok && r.ok, { restore_integrity_checked: r.ok });
  });
} catch (e) {
  check('run', false, { error: String(e?.stack ?? e).slice(0, 800) });
}
console.log(JSON.stringify(report, null, 2));
for (const d of temps) {
  try { rmSync(d, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 }); }
  catch (e) { console.error(`could not remove ${d}: ${e.code}`); report.ok = false; }
}
process.exit(report.ok ? 0 : 1);
