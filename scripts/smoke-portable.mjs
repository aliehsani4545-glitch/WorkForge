// Launches the portable build (out/WorkForge-<version>-win-x64-portable/WorkForge.exe) with a temporary data folder
// and checks that the window loads, the bundled backend becomes ready and a project can be created and listed.
// Usage: npm run smoke:portable
import { _electron as electron } from '@playwright/test';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '..');
const pkg = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8'));
const exe = path.join(root, 'out', `WorkForge-${pkg.version}-win-x64-portable`, 'WorkForge.exe');
const data = mkdtempSync(path.join(tmpdir(), 'wf-portable-smoke-'));
let app;
try {
  app = await electron.launch({ executablePath: exe, args: [], env: { ...process.env, WORKFORGE_DATA_DIR: data }, timeout: 60_000 });
  const page = await app.firstWindow();
  await page.waitForLoadState('domcontentloaded');
  const status = await page.evaluate(async () => {
    for (let i = 0; i < 120; i += 1) {
      const s = await window.workforge.backend.getStatus();
      if (s.state === 'ready' || s.state === 'error') return s;
      await new Promise((r) => setTimeout(r, 500));
    }
    return { state: 'timeout' };
  });
  if (status.state !== 'ready') throw new Error(`backend not ready: ${JSON.stringify(status)}`);
  const created = await page.evaluate(() => window.workforge.api.request('POST', '/api/v1/projects', { name: 'Portable smoke' }));
  const listed = await page.evaluate(() => window.workforge.api.request('GET', '/api/v1/projects'));
  if (!created.ok || !listed.ok || listed.data.length !== 1) throw new Error(`API check failed: ${JSON.stringify({ created, listed })}`);
  const title = await page.title();
  console.log(`[smoke] portable app OK: window "${title}", backend ready, project created and listed`);
} finally {
  await app?.close().catch(() => {});
  rmSync(data, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 });
}
