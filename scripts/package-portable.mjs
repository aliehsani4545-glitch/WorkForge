// Builds a portable, unsigned Windows folder of WorkForge: out/WorkForge-<version>-win-x64-portable/
//
//   WorkForge.exe                 Electron runtime (renamed electron.exe; unsigned upstream)
//   resources/app/                package.json, desktop/dist (main, preload), frontend/dist (renderer)
//   resources/backend/app/        backend source (no tests, no caches)
//   resources/python/             CPython runtime copied from the venv's base interpreter + the venv's packages
//
// No MSI/NSIS installer (per-user PowerShell install scripts are included), no code signing (no certificate; see docs/PACKAGING.md), nothing downloaded.
// Usage: npm run package:portable [-- --skip-build] [-- --no-verify]
import { execSync, spawn, spawnSync } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '..');
const args = new Set(process.argv.slice(2));
const pkg = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8'));
const outDir = path.join(root, 'out', `WorkForge-${pkg.version}-win-x64-portable`);
const res = path.join(outDir, 'resources');
const log = (m) => console.log(`[package] ${m}`);

if (process.platform !== 'win32') throw new Error('The portable build is Windows-only.');

// ---------------------------------------------------------------- 1. build
if (!args.has('--skip-build')) {
  log('building frontend and desktop');
  execSync('npm run build', { cwd: root, stdio: 'inherit' });
}
for (const f of ['frontend/dist/index.html', 'desktop/dist/main.cjs', 'desktop/dist/preload.cjs']) {
  if (!existsSync(path.join(root, f))) throw new Error(`Missing build output ${f}; run npm run build first.`);
}
if (/ws:\/\/localhost|http:\/\/localhost/.test(readFileSync(path.join(root, 'frontend/dist/index.html'), 'utf8'))) {
  throw new Error('frontend/dist/index.html still allows the dev server in its CSP; rebuild with npm run build.');
}

// ---------------------------------------------------------------- 2. electron runtime
if (existsSync(outDir)) {
  if (!outDir.startsWith(path.join(root, 'out'))) throw new Error('refusing to clean outside out/');
  rmSync(outDir, { recursive: true, force: true });
}
log('copying the Electron runtime');
cpSync(path.join(root, 'node_modules', 'electron', 'dist'), outDir, { recursive: true });
renameSync(path.join(outDir, 'electron.exe'), path.join(outDir, 'WorkForge.exe'));
rmSync(path.join(res, 'default_app.asar'), { force: true });

// ---------------------------------------------------------------- 3. app
log('copying the app');
const appDir = path.join(res, 'app');
mkdirSync(appDir, { recursive: true });
writeFileSync(path.join(appDir, 'package.json'), JSON.stringify({
  name: pkg.name, version: pkg.version, description: pkg.description, main: 'desktop/dist/main.cjs', private: true,
}, null, 2));
const noMaps = (src) => !src.endsWith('.map');
cpSync(path.join(root, 'desktop', 'dist'), path.join(appDir, 'desktop', 'dist'), { recursive: true, filter: noMaps });
cpSync(path.join(root, 'frontend', 'dist'), path.join(appDir, 'frontend', 'dist'), { recursive: true, filter: noMaps });

// ---------------------------------------------------------------- 4. backend source
log('copying the backend source');
const skipPy = (src) => !/[\\/](__pycache__|\.pytest_cache|tests)([\\/]|$)/.test(src) && !src.endsWith('.pyc');
cpSync(path.join(root, 'backend', 'app'), path.join(res, 'backend', 'app'), { recursive: true, filter: skipPy });
// The Review Protocol (WRP) JSON Schemas and examples: the backend resolves them as <root>/shared/schemas/wrp,
// where <root> is four levels above app/engines/review_protocol/schemas.py (resources/ in the package).
cpSync(path.join(root, 'shared', 'schemas'), path.join(res, 'shared', 'schemas'), { recursive: true });
for (const f of ['review_package.schema.json', 'review_response.schema.json', 'verification_result.schema.json']) {
  if (!existsSync(path.join(res, 'shared', 'schemas', 'wrp', '1.0', f))) throw new Error(`WRP schema ${f} missing from the package`);
}

// ---------------------------------------------------------------- 5. python runtime
const venv = path.join(root, 'backend', '.venv');
const cfg = readFileSync(path.join(venv, 'pyvenv.cfg'), 'utf8');
const home = /^home\s*=\s*(.+)$/m.exec(cfg)?.[1].trim();
if (!home || !existsSync(path.join(home, 'python.exe'))) throw new Error('Cannot find the base Python of backend/.venv');
log(`copying the Python runtime from ${path.basename(home)} and the venv packages`);
const py = path.join(res, 'python');
const skipBase = new Set(['site-packages', 'test', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'lib2to3']);
const skipTop = new Set(['Doc', 'Scripts', 'include', 'libs', 'tcl', 'Tools']);
cpSync(home, py, {
  recursive: true,
  filter: (src) => {
    const rel = path.relative(home, src);
    if (!rel) return true;
    const parts = rel.split(path.sep);
    if (parts.length === 1 && skipTop.has(parts[0])) return false;
    if (parts[0] === 'Lib' && parts.length >= 2 && skipBase.has(parts[1])) return false;
    return !parts.includes('__pycache__');
  },
});
const skipPkgs = /^(pip|setuptools|_distutils_hack|pytest|_pytest|pluggy|iniconfig|hypothesis)([-_.]|$)/i;
cpSync(path.join(venv, 'Lib', 'site-packages'), path.join(py, 'Lib', 'site-packages'), {
  recursive: true,
  filter: (src) => {
    const rel = path.relative(path.join(venv, 'Lib', 'site-packages'), src);
    if (!rel) return true;
    const parts = rel.split(path.sep);
    if (skipPkgs.test(parts[0]) || parts[0] === 'distutils-precedence.pth') return false;
    return !parts.includes('__pycache__');
  },
});

// ---------------------------------------------------------------- 5b. per-user installer scripts
for (const f of ['Install-WorkForge.ps1', 'Uninstall-WorkForge.ps1', 'Install WorkForge.cmd']) {
  cpSync(path.join(root, 'scripts', 'installer', f), path.join(outDir, f));
}

// ---------------------------------------------------------------- 6. manifest
log('writing the manifest');
let files = 0;
let bytes = 0;
const sums = [];
const walk = (dir) => {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p);
    else {
      files += 1;
      bytes += statSync(p).size;
      if (/\.(exe|dll|pyd|cjs|js|html)$/i.test(e.name)) {
        sums.push(`${createHash('sha256').update(readFileSync(p)).digest('hex')}  ${path.relative(outDir, p).replaceAll('\\', '/')}`);
      }
    }
  }
};
walk(outDir);
writeFileSync(path.join(outDir, 'SHA256SUMS.txt'), `${sums.sort((a, b) => a.slice(66).localeCompare(b.slice(66))).join('\n')}\n`);
writeFileSync(path.join(outDir, 'BUILD-INFO.json'), JSON.stringify({
  product: 'WorkForge', version: pkg.version, built_at: new Date().toISOString(), electron: pkg.devDependencies.electron,
  python: /^version\s*=\s*(.+)$/m.exec(cfg)?.[1].trim(), signed: false, installer: 'per-user PowerShell script with Settings > Apps entry (unsigned)', files, bytes,
}, null, 2));
writeFileSync(path.join(outDir, 'README-PORTABLE.txt'), [
  `WorkForge ${pkg.version} - portable build (Windows x64)`,
  '',
  'Start: WorkForge.exe. No installation and no network connection are needed.',
  'Install for this user (Start Menu and desktop shortcuts, Settings > Apps entry, no admin rights):',
  '  double-click "Install WorkForge.cmd"  (uninstall: Settings > Apps > WorkForge, or Uninstall-WorkForge.ps1)',
  'Data folder: %APPDATA%\\ultimate-workforge\\data (or set WORKFORGE_DATA_DIR before starting).',
  '',
  'This build is NOT code-signed. Windows SmartScreen or Smart App Control may warn or block it.',
  'Verify the files against SHA256SUMS.txt if the folder was copied from elsewhere.',
  '',
].join('\r\n'));
log(`${files} files, ${(bytes / 1024 / 1024).toFixed(0)} MB -> ${path.relative(root, outDir)}`);

// ---------------------------------------------------------------- 7. verify the bundled backend starts
if (!args.has('--no-verify')) {
  log('verifying that the bundled backend starts (offline, temporary data folder)');
  const data = mkdtempSync(path.join(tmpdir(), 'wf-portable-verify-'));
  let child = null;
  const ok = await new Promise((resolve) => {
    const proc = spawn(path.join(py, 'python.exe'), ['-E', '-s', '-m', 'app', '--data-dir', data], {
      cwd: path.join(res, 'backend'),
      env: { SYSTEMROOT: process.env.SYSTEMROOT, WORKFORGE_TOKEN: randomBytes(16).toString('hex'), PYTHONUTF8: '1' },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    child = proc;
    let out = '';
    let err = '';
    const timer = setTimeout(() => { proc.kill(); resolve({ ok: false, why: 'timeout', err }); }, 90_000);
    proc.stdout.on('data', (d) => {
      out += d;
      if (out.includes('\n')) {
        clearTimeout(timer);
        proc.stdin.end(); // stdin EOF makes the backend shut down
        try {
          const line = JSON.parse(out.split('\n')[0]);
          resolve({ ok: Boolean(line.port), line });
        } catch {
          resolve({ ok: false, why: 'bad ready line', out });
        }
      }
    });
    proc.stderr.on('data', (d) => { err = (err + d).slice(-4000); });
    proc.on('exit', (code) => { clearTimeout(timer); resolve({ ok: false, why: `exited ${code}`, err }); });
  });
  if (child && child.exitCode === null) {
    await new Promise((r) => { const t = setTimeout(r, 10_000); child.once('exit', () => { clearTimeout(t); r(); }); });
    if (child.exitCode === null) spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
  }
  rmSync(data, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 });
  if (!ok.ok) {
    console.error('[package] bundled backend failed to start:', ok);
    process.exit(1);
  }
  log(`bundled backend started and reported port ${ok.line.port}`);
}
