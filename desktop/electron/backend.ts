/**
 * Manages the lifecycle of the local Python backend process.
 *
 * Handshake: the backend binds 127.0.0.1:0 and prints one JSON "ready" line
 * with its port. The session token travels via environment variable only.
 * Shutdown layers: authenticated API call -> stdin EOF watchdog -> taskkill /T /F.
 */
import { spawn, spawnSync, type ChildProcess } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { EventEmitter } from 'node:events';
import { existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';

import type { ApiResult, BackendStatus, HttpMethod } from '../../shared/contracts/bridge';

export interface LaunchCommand {
  command: string;
  args: string[];
  cwd: string;
}

/**
 * Resolve how to start the backend. This is the only place that knows about
 * the dev venv vs. a packaged executable.
 */
export function resolveLaunchCommand(opts: {
  repoRoot: string;
  resourcesPath?: string;
  packaged: boolean;
  exists?: (p: string) => boolean;
}): LaunchCommand {
  if (opts.packaged && opts.resourcesPath) {
    const exists = opts.exists ?? existsSync;
    const backendDir = path.join(opts.resourcesPath, 'backend');
    const exe = path.join(backendDir, 'workforge-backend.exe');
    if (exists(exe)) return { command: exe, args: [], cwd: backendDir };
    // Portable build (scripts/package-portable.mjs): a bundled Python runtime runs the backend source. -E and -s
    // ignore PYTHON* variables and the user's site-packages so only the bundled packages are used.
    const python = path.join(opts.resourcesPath, 'python', 'python.exe');
    return { command: python, args: ['-E', '-s', '-m', 'app'], cwd: backendDir };
  }
  const backendDir = path.join(opts.repoRoot, 'backend');
  const python = process.env.WORKFORGE_PYTHON
    ?? path.join(backendDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  return { command: python, args: ['-m', 'app'], cwd: backendDir };
}

const READY_TIMEOUT_MS = 45_000;
const GRACEFUL_STOP_MS = 6_000;
const REQUEST_TIMEOUT_MS = 120_000;

export class BackendManager extends EventEmitter {
  private proc: ChildProcess | null = null;
  private port: number | null = null;
  private backendPid: number | null = null;
  private token = '';
  private status: BackendStatus = { state: 'stopped' };
  private startPromise: Promise<BackendStatus> | null = null;
  private stopping = false;
  private logLines: string[] = [];

  constructor(private readonly launch: LaunchCommand, private readonly dataDir: string) {
    super();
  }

  getStatus(): BackendStatus {
    return { ...this.status };
  }

  /** Last stderr lines, for diagnostics. */
  recentLog(): string[] {
    return [...this.logLines];
  }

  private setStatus(s: BackendStatus): void {
    this.status = s;
    this.emit('status', this.getStatus());
  }

  start(): Promise<BackendStatus> {
    if (this.startPromise) return this.startPromise;
    this.startPromise = this.doStart().finally(() => { this.startPromise = null; });
    return this.startPromise;
  }

  private doStart(): Promise<BackendStatus> {
    if (this.proc) return Promise.resolve(this.getStatus());
    this.stopping = false;
    this.token = randomBytes(32).toString('base64url');
    mkdirSync(this.dataDir, { recursive: true });
    if (!existsSync(this.launch.command)) {
      this.setStatus({ state: 'error', message: `Backend executable not found: ${this.launch.command}` });
      return Promise.resolve(this.getStatus());
    }
    this.setStatus({ state: 'starting' });

    const env: NodeJS.ProcessEnv = { ...process.env, WORKFORGE_TOKEN: this.token, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' };
    const proc = spawn(this.launch.command, [...this.launch.args, '--data-dir', this.dataDir], {
      cwd: this.launch.cwd,
      env,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    this.proc = proc;

    return new Promise<BackendStatus>((resolve) => {
      let settled = false;
      const settle = (s: BackendStatus) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.setStatus(s);
        resolve(this.getStatus());
      };
      const timer = setTimeout(() => {
        settle({ state: 'error', message: 'Backend did not become ready in time' });
        void this.stop();
      }, READY_TIMEOUT_MS);

      readline.createInterface({ input: proc.stdout! }).on('line', (line) => {
        try {
          const msg = JSON.parse(line) as { event?: string; port?: number; pid?: number; version?: string };
          if (msg.event === 'ready' && typeof msg.port === 'number') {
            this.port = msg.port;
            this.backendPid = typeof msg.pid === 'number' ? msg.pid : null;
            void this.verifyHealth().then((ok) =>
              settle(ok ? { state: 'ready', version: msg.version } : { state: 'error', message: 'Backend health check failed' }));
          }
        } catch {
          /* non-JSON stdout is ignored */
        }
      });
      readline.createInterface({ input: proc.stderr! }).on('line', (line) => {
        this.logLines.push(line);
        if (this.logLines.length > 200) this.logLines.shift();
      });
      proc.on('error', (err) => settle({ state: 'error', message: `Failed to start backend: ${err.message}` }));
      proc.on('exit', (code, signal) => {
        this.proc = null;
        this.port = null;
        if (this.stopping) {
          this.setStatus({ state: 'stopped' });
        } else {
          const tail = this.logLines.slice(-5).join('\n');
          const s: BackendStatus = { state: 'error', message: `Backend exited unexpectedly (code ${code ?? signal})${tail ? `\n${tail}` : ''}` };
          if (settled) this.setStatus(s); else settle(s);
        }
      });
    });
  }

  private async verifyHealth(): Promise<boolean> {
    const r = await this.request('GET', '/api/v1/system/health');
    return r.ok;
  }

  /** Perform an authenticated request. Callers must validate paths first. */
  async request<T = unknown>(method: HttpMethod, apiPath: string, body?: unknown): Promise<ApiResult<T>> {
    if (this.port === null) {
      return { ok: false, status: 503, error: { code: 'backend_unavailable', message: `Backend is ${this.status.state}` } };
    }
    try {
      const res = await fetch(`http://127.0.0.1:${this.port}${apiPath}`, {
        method,
        headers: {
          Authorization: `Bearer ${this.token}`,
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      const text = await res.text();
      let parsed: unknown = null;
      if (text) {
        try { parsed = JSON.parse(text); } catch { parsed = text; }
      }
      if (res.ok) return { ok: true, status: res.status, data: parsed as T };
      const err = (parsed as { error?: { code: string; message: string; details?: unknown } } | null)?.error;
      return { ok: false, status: res.status, error: err ?? { code: 'http_error', message: `HTTP ${res.status}` } };
    } catch (e) {
      return { ok: false, status: 0, error: { code: 'network_error', message: (e as Error).message } };
    }
  }

  /** Authenticated binary GET (main process only), capped at maxBytes. */
  async download(apiPath: string, maxBytes = 512 * 1024 * 1024): Promise<{ ok: true; bytes: Buffer; fileName: string | null; contentType: string | null } | { ok: false; status: number; error: { code: string; message: string } }> {
    if (this.port === null) {
      return { ok: false, status: 503, error: { code: 'backend_unavailable', message: `Backend is ${this.status.state}` } };
    }
    try {
      const res = await fetch(`http://127.0.0.1:${this.port}${apiPath}`, {
        headers: { Authorization: `Bearer ${this.token}` },
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      const buf = Buffer.from(await res.arrayBuffer());
      if (!res.ok) {
        let err = { code: 'http_error', message: `HTTP ${res.status}` };
        try { err = (JSON.parse(buf.toString('utf8')) as { error: typeof err }).error ?? err; } catch { /* not JSON */ }
        return { ok: false, status: res.status, error: err };
      }
      if (buf.byteLength > maxBytes) return { ok: false, status: 413, error: { code: 'download_too_large', message: 'Download exceeds limit' } };
      const cd = res.headers.get('content-disposition') ?? '';
      const m = /filename="?([^";]+)"?/i.exec(cd);
      return { ok: true, bytes: buf, fileName: m ? m[1] : null, contentType: res.headers.get('content-type') };
    } catch (e) {
      return { ok: false, status: 0, error: { code: 'network_error', message: (e as Error).message } };
    }
  }

  async stop(): Promise<void> {
    const proc = this.proc;
    if (!proc) return;
    this.stopping = true;
    this.setStatus({ state: 'stopping' });
    const exited = new Promise<void>((resolve) => proc.once('exit', () => resolve()));
    const waitFor = (ms: number) => Promise.race([exited.then(() => true), new Promise<boolean>((r) => setTimeout(() => r(false), ms))]);

    // Layer 1: authenticated graceful shutdown.
    await this.request('POST', '/api/v1/system/shutdown').catch(() => undefined);
    if (await waitFor(GRACEFUL_STOP_MS)) return;
    // Layer 2: close stdin; the backend watchdog exits on EOF.
    proc.stdin?.end();
    if (await waitFor(2_000)) return;
    // Layer 3: force-kill the whole process tree (venv launcher + interpreter).
    this.forceKill(proc.pid);
    if (this.backendPid && this.backendPid !== proc.pid) this.forceKill(this.backendPid);
    await waitFor(3_000);
  }

  private forceKill(pid: number | undefined): void {
    if (!pid) return;
    if (process.platform === 'win32') {
      spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true });
    } else {
      try { process.kill(pid, 'SIGKILL'); } catch { /* already gone */ }
    }
  }

  async restart(): Promise<BackendStatus> {
    await this.stop();
    return this.start();
  }
}
