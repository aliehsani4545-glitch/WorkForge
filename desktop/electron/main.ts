/**
 * Electron main process: secure window, backend lifecycle and IPC proxy.
 */
import { app, BrowserWindow, dialog, ipcMain, protocol, session, shell, type IpcMainInvokeEvent } from 'electron';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';


import { IPC, type ApiResult, type FileGrant, type SaveExportResult } from '../../shared/contracts/bridge';
import { BackendManager, resolveLaunchCommand } from './backend';
import { APP_HOST, APP_SCHEME, contentTypeFor, resolveAppAsset } from './app-protocol';
import { FILE_FILTERS, isTrustedSenderUrl, safeDefaultFileName, validateApiRequest, validatePickOptions, validateSaveExportArgs } from './ipc-validation';

// desktop/dist/main.cjs -> repo root is two levels up.
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const RENDERER_DIR = path.join(REPO_ROOT, 'frontend', 'dist');
const DEV_URL = process.env.WORKFORGE_DEV_URL;
const APP_URL = DEV_URL ?? `${APP_SCHEME}://${APP_HOST}/index.html`;
const DATA_DIR = process.env.WORKFORGE_DATA_DIR ?? path.join(app.getPath('userData'), 'data');

// Must run before 'ready'. A standard + secure scheme gets a real origin,
// so CSP 'self' and relative asset URLs work, without exposing file://.
protocol.registerSchemesAsPrivileged([
  { scheme: APP_SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

let mainWindow: BrowserWindow | null = null;
let backend: BackendManager | null = null;

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    show: false,
    backgroundColor: '#0f1115',
    title: 'Ultimate WorkForge',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      spellcheck: false,
      devTools: !app.isPackaged,
    },
  });
  mainWindow.once('ready-to-show', () => mainWindow?.show());
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    // Only https links, opened in the user's browser; never new Electron windows.
    if (url.startsWith('https://')) void shell.openExternal(url);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (e, url) => {
    if (url !== APP_URL) e.preventDefault();
  });
  mainWindow.webContents.on('will-attach-webview', (e) => e.preventDefault());
  mainWindow.on('closed', () => { mainWindow = null; });
  void mainWindow.loadURL(APP_URL);
}

function assertTrusted(event: IpcMainInvokeEvent): boolean {
  return event.senderFrame !== null && event.senderFrame === event.sender.mainFrame
    && isTrustedSenderUrl(event.senderFrame.url, APP_URL);
}

const forbidden = (reason: string): ApiResult<never> =>
  ({ ok: false, status: 400, error: { code: 'ipc_rejected', message: reason } });

function registerIpc(be: BackendManager): void {
  ipcMain.handle(IPC.apiRequest, async (event, method: unknown, apiPath: unknown, body: unknown) => {
    if (!assertTrusted(event)) return forbidden('untrusted sender');
    const v = validateApiRequest(method, apiPath, body);
    if (!v.ok) return forbidden(v.reason);
    return be.request(v.value.method, v.value.path, v.value.body);
  });

  ipcMain.handle(IPC.backendGetStatus, (event) => (assertTrusted(event) ? be.getStatus() : null));
  ipcMain.handle(IPC.backendRestart, async (event) => (assertTrusted(event) ? be.restart() : null));

  ipcMain.handle(IPC.filesPick, async (event, rawOptions: unknown): Promise<ApiResult<FileGrant[]>> => {
    if (!assertTrusted(event)) return forbidden('untrusted sender');
    const v = validatePickOptions(rawOptions);
    if (!v.ok) return forbidden(v.reason);
    const win = BrowserWindow.fromWebContents(event.sender);
    const dialogOptions: Electron.OpenDialogOptions = {
      properties: v.value.multiple ? ['openFile', 'multiSelections'] : ['openFile'],
      filters: FILE_FILTERS[v.value.kind],
    };
    const res = win ? await dialog.showOpenDialog(win, dialogOptions) : await dialog.showOpenDialog(dialogOptions);
    if (res.canceled) return { ok: true, status: 200, data: [] };
    const grants: FileGrant[] = [];
    for (const filePath of res.filePaths) {
      const r = await be.request<FileGrant>('POST', '/api/v1/files/grants', { path: filePath });
      if (!r.ok) return r;
      grants.push(r.data);
    }
    return { ok: true, status: 200, data: grants };
  });

  ipcMain.handle(IPC.filesSaveExport, async (event, rawProject: unknown, rawExport: unknown): Promise<ApiResult<SaveExportResult>> => {
    if (!assertTrusted(event)) return forbidden('untrusted sender');
    const v = validateSaveExportArgs(rawProject, rawExport);
    if (!v.ok) return forbidden(v.reason);
    const { projectId, exportId } = v.value;
    const dl = await be.download(`/api/v1/projects/${projectId}/reviews/exports/${exportId}/content`);
    if (!dl.ok) return { ok: false, status: dl.status, error: dl.error };
    const defaultName = safeDefaultFileName(dl.fileName, `${exportId}.zip`);
    const win = BrowserWindow.fromWebContents(event.sender);
    const ext = path.extname(defaultName).slice(1) || 'zip';
    const saveOptions: Electron.SaveDialogOptions = { defaultPath: defaultName, filters: [{ name: ext.toUpperCase(), extensions: [ext] }] };
    const res = win ? await dialog.showSaveDialog(win, saveOptions) : await dialog.showSaveDialog(saveOptions);
    if (res.canceled || !res.filePath) return { ok: true, status: 200, data: { saved: false } };
    try {
      await writeFile(res.filePath, dl.bytes);
    } catch (e) {
      return { ok: false, status: 500, error: { code: 'write_failed', message: (e as Error).message } };
    }
    return { ok: true, status: 200, data: { saved: true, file_name: path.basename(res.filePath), size_bytes: dl.bytes.byteLength } };
  });

  be.on('status', (status) => {
    for (const w of BrowserWindow.getAllWindows()) w.webContents.send(IPC.backendStatusEvent, status);
  });
}

function registerAppProtocol(): void {
  // Read assets with fs rather than net.fetch(file://): the session filter
  // deliberately blocks file://, which would block our own asset reads too.
  protocol.handle(APP_SCHEME, async (request) => {
    const file = resolveAppAsset(RENDERER_DIR, request.url);
    if (!file) return new Response('Not found', { status: 404 });
    try {
      const body = await readFile(file);
      return new Response(body, {
        status: 200,
        headers: { 'Content-Type': contentTypeFor(file), 'X-Content-Type-Options': 'nosniff' },
      });
    } catch {
      return new Response('Not found', { status: 404 });
    }
  });
}

function hardenSession(): void {
  session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  // Block every renderer request that is not our app protocol (or the Vite dev
  // server in development). Note: file:// is deliberately NOT allowed.
  const devOrigin = DEV_URL ? new URL(DEV_URL).origin : null;
  session.defaultSession.webRequest.onBeforeRequest((details, cb) => {
    const u = details.url;
    const allowed = u.startsWith(`${APP_SCHEME}://${APP_HOST}/`) || u.startsWith('devtools://')
      || u.startsWith('data:') || u.startsWith('blob:')
      || (devOrigin !== null && (u.startsWith(devOrigin) || u.startsWith(devOrigin.replace('http', 'ws'))));
    cb({ cancel: !allowed });
  });
}

function main(): void {
  backend = new BackendManager(
    resolveLaunchCommand({ repoRoot: REPO_ROOT, resourcesPath: process.resourcesPath, packaged: app.isPackaged }),
    DATA_DIR,
  );
  const be = backend;

  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    registerAppProtocol();
    hardenSession();
    registerIpc(be);
    createWindow();
    void be.start();
  });

  let quitting = false;
  app.on('before-quit', (e) => {
    if (quitting) return;
    e.preventDefault();
    quitting = true;
    void be.stop().finally(() => app.exit(0));
  });

  app.on('window-all-closed', () => {
    app.quit();
  });
}

// A second instance must not create a window or spawn a second backend.
if (app.requestSingleInstanceLock()) {
  main();
} else {
  app.exit(0);
}
