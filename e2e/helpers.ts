import { _electron as electron, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export interface LaunchedApp {
  app: ElectronApplication;
  page: Page;
  dataDir: string;
}

export async function launchApp(dataDir?: string): Promise<LaunchedApp> {
  const dir = dataDir ?? mkdtempSync(path.join(os.tmpdir(), 'workforge-e2e-'));
  const app = await electron.launch({
    args: [REPO_ROOT],
    cwd: REPO_ROOT,
    env: { ...process.env, WORKFORGE_DATA_DIR: dir } as Record<string, string>,
  });
  const page = await app.firstWindow();
  return { app, page, dataDir: dir };
}

export function isProcessAlive(pid: number): boolean {
  if (process.platform === 'win32') {
    const out = execFileSync('tasklist', ['/FI', `PID eq ${pid}`, '/NH', '/FO', 'CSV'], { encoding: 'utf8' });
    return out.includes(`"${pid}"`);
  }
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

export async function waitFor(cond: () => boolean, timeoutMs: number): Promise<boolean> {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    if (cond()) return true;
    await new Promise((r) => setTimeout(r, 250));
  }
  return cond();
}
