/**
 * Preload bridge. Runs sandboxed; bundled to a single CJS file by esbuild.
 * Exposes only the narrow `WorkForgeBridge` API - never ipcRenderer itself.
 */
import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';

import { IPC, type BackendStatus, type WorkForgeBridge } from '../../shared/contracts/bridge';

const bridge: WorkForgeBridge = {
  api: {
    request: (method, path, body) => ipcRenderer.invoke(IPC.apiRequest, method, path, body),
  },
  backend: {
    getStatus: () => ipcRenderer.invoke(IPC.backendGetStatus),
    restart: () => ipcRenderer.invoke(IPC.backendRestart),
    onStatus: (listener) => {
      const handler = (_e: IpcRendererEvent, status: BackendStatus) => listener(status);
      ipcRenderer.on(IPC.backendStatusEvent, handler);
      return () => { ipcRenderer.removeListener(IPC.backendStatusEvent, handler); };
    },
  },
  files: {
    pick: (options) => ipcRenderer.invoke(IPC.filesPick, options),
    saveExport: (projectId, exportId) => ipcRenderer.invoke(IPC.filesSaveExport, projectId, exportId),
    saveScheduleExport: (projectId, exportId) => ipcRenderer.invoke(IPC.filesSaveScheduleExport, projectId, exportId),
    saveReport: (projectId, reportId, format) => ipcRenderer.invoke(IPC.filesSaveReport, projectId, reportId, format),
    saveAnalysisExport: (projectId, exportId) => ipcRenderer.invoke(IPC.filesSaveAnalysisExport, projectId, exportId),
  },
  app: {
    version: process.env.npm_package_version ?? '0.1.0',
    platform: process.platform,
  },
};

contextBridge.exposeInMainWorld('workforge', bridge);
