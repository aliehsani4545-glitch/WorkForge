/**
 * Electron main process: secure window, backend lifecycle and IPC proxy.
 */
import { app, BrowserWindow, dialog, ipcMain, session, shell, type IpcMainInvokeEvent } from 'electron';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

import { IPC, type ApiResult, type FileGrant } from '../../shared/contracts/bridge';
import { BackendManager, resolveLaunchCommand } from './backend';
import { FILE_FILTERS, isTrustedSenderUrl, validateApiRequest, validatePickOptions } from './ipc-validation';

// desktop/dist/main.cjs -> repo root is two levels up.
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const DEV_URL = process.env.WORKFORGE_DEV_URL;
const APP_URL = DEV_URL ?? pathToFileURL(path.join(REPO_ROOT, 'frontend', 'dist', 'index.html')).toString();
const DATA_DIR = process.env.WORKFORGE_DATA_DIR ?? path.join(app.getPath('userData'), 'data');

if (!app.requestSingleInstanceLock()) {
  app.quit();
}

const backend = new BackendManager(
  resolveLaunchCommand({ repoRoot: REPO_ROOT, resourcesPath: process.resourcesPath, packaged: app.isPackaged }),
  DATA_DIR,
);

let mainWindow: BrowserWindow | null = null;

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
    // Only allow opening https links in the user's browser; never new Electron windows.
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

function registerIpc(): void {
  ipcMain.handle(IPC.apiRequest, async (event, method: unknown, apiPath: unknown, body: unknown) => {
    if (!assertTrusted(event)) return forbidden('untrusted sender');
    const v = validateApiRequest(method, apiPath, body);
    if (!v.ok) return forbidden(v.reason);
    return backend.request(v.value.method, v.value.path, v.value.body);
  });

  ipcMain.handle(IPC.backendGetStatus, (event) => (assertTrusted(event) ? backend.getStatus() : null));
  ipcMain.handle(IPC.backendRestart, async (event) => (assertTrusted(event) ? backend.restart() : null));

  ipcMain.handle(IPC.filesPick, async (event, rawOptions: unknown): Promise<ApiResult<FileGrant[]>> => {
    if (!assertTrusted(event)) return forbidden('untrusted sender');
    const v = validatePickOptions(rawOptions);
    if (!v.ok) return forbidden(v.reason);
    const win = BrowserWindow.fromWebContents(event.sender);
    const res = await dialog.showOpenDialog(win ?? undefined as unknown as BrowserWindow, {
      properties: v.value.multiple ? ['openFile', 'multiSelections'] : ['openFile'],
      filters: FILE_FILTERS[v.value.kind],
    });
    if (res.canceled) return { ok: true, status: 200, data: [] };
    const grants: FileGrant[] = [];
    for (const filePath of res.filePaths) {
      const r = await backend.request<FileGrant>('POST', '/api/v1/files/grants', { path: filePath });
      if (!r.ok) return r;
      grants.push(r.data);
    }
    return { ok: true, status: 200, data: grants };
  });

  backend.on('status', (status) => {
    for (const w of BrowserWindow.getAllWindows()) w.webContents.send(IPC.backendStatusEvent, status);
  });
}

function hardenSession(): void {
  session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  // Block every network request that is not the app itself or the Vite dev server.
  session.defaultSession.webRequest.onBeforeRequest((details, cb) => {
    const u = details.url;
    const allowed = u.startsWith('file://') || u.startsWith('devtools://') || (DEV_URL !== undefined && u.startsWith(new URL(DEV_URL).origin))
      || u.startsWith('data:') || u.startsWith('blob:');
    cb({ cancel: !allowed });
  });
}

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

app.whenReady().then(() => {
  hardenSession();
  registerIpc();
  createWindow();
  void backend.start();
});

let quitting = false;
app.on('before-quit', (e) => {
  if (quitting) return;
  e.preventDefault();
  quitting = true;
  void backend.stop().finally(() => app.exit(0));
});

app.on('window-all-closed', () => {
  app.quit();
});
