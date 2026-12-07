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

/**
 * Launch the app with a temporary (or given) data folder. By default this is the development build from this
 * checkout. Set WF_APP_EXE to a packaged or installed WorkForge.exe to run the same specs against that build
 * (its bundled Python backend and frontend are used; nothing from the checkout is loaded).
 */
export async function launchApp(dataDir?: string): Promise<LaunchedApp> {
  const dir = dataDir ?? mkdtempSync(path.join(os.tmpdir(), 'workforge-e2e-'));
  const exe = process.env.WF_APP_EXE;
  const app = await electron.launch({
    ...(exe ? { executablePath: exe, args: [], cwd: path.dirname(exe) } : { args: [REPO_ROOT], cwd: REPO_ROOT }),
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

type BridgeWindow = { workforge: { api: { request: (m: string, p: string, b?: unknown) => Promise<{ ok: boolean; data?: unknown }> } } };

/** Call the backend through the renderer's IPC bridge (the same path the UI uses). */
export async function bridgeRequest<T = unknown>(page: Page, method: string, apiPath: string, body?: unknown): Promise<{ ok: boolean; data?: T }> {
  return page.evaluate(
    async ([m, p, b]) => (window as unknown as BridgeWindow).workforge.api.request(m as string, p as string, b),
    [method, apiPath, body] as const,
  ) as Promise<{ ok: boolean; data?: T }>;
}

/** Create a project through the IPC bridge (as the existing specs do); returns its id. */
export async function createProject(page: Page, name: string): Promise<string> {
  const created = await bridgeRequest<{ id: string }>(page, 'POST', '/api/v1/projects', { name, description: '' });
  if (!created.ok || !created.data) throw new Error(`could not create project ${name}`);
  return created.data.id;
}

/** Make the native "open file" dialog in the main process return `files`. */
export async function stubOpenDialog(app: ElectronApplication, files: string[]): Promise<void> {
  await app.evaluate(({ dialog }, paths) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
  }, files);
}

/** Attach one synthetic file to the current project through File Explorer and the stubbed dialog. */
export async function attachFile(app: ElectronApplication, page: Page, file: string): Promise<void> {
  await stubOpenDialog(app, [file]);
  await page.getByRole('navigation', { name: 'Sections' }).getByText('File Explorer', { exact: true }).click();
  await page.getByRole('button', { name: 'Add files' }).first().click();
  await page.getByRole('button', { name: `Inspect ${path.basename(file)}` }).waitFor({ timeout: 20_000 });
}

/** Run a Python script with the backend venv (used to write synthetic .xlsx files with openpyxl). */
export function runBackendPython(script: string, args: string[] = []): string {
  const py =
    process.platform === 'win32'
      ? path.join(REPO_ROOT, 'backend', '.venv', 'Scripts', 'python.exe')
      : path.join(REPO_ROOT, 'backend', '.venv', 'bin', 'python');
  return execFileSync(py, ['-I', script, ...args], { encoding: 'utf8' });
}

export async function waitFor(cond: () => boolean, timeoutMs: number): Promise<boolean> {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    if (cond()) return true;
    await new Promise((r) => setTimeout(r, 250));
  }
  return cond();
}
