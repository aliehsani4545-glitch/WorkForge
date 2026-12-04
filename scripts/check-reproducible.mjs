// Reproducible-build check: builds the portable package twice from the same checkout and compares a SHA-256 of
// EVERY file in the package (not only the SHA256SUMS.txt subset). BUILD-INFO.json is excluded because it records
// the build time; everything else must be byte-identical.
//
// Usage: node scripts/check-reproducible.mjs
//   Writes out/reproducible-check/{build-1,build-2}.sha256 and diff.txt. Exit 1 if any file differs.
//   Each build runs `npm run build` and `npm run package:portable -- --skip-build --no-verify`, so it takes several
//   minutes and needs about 1 GB of free space (the package folder is replaced by the second build).
//
// What this proves: the same machine and the same installed toolchain give the same bytes. It does NOT prove that
// another machine reproduces them (different Python or Node installs would be copied); that needs a second machine.
import { execSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '..');
const pkg = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8'));
const outDir = path.join(root, 'out', `WorkForge-${pkg.version}-win-x64-portable`);
const reportDir = path.join(root, 'out', 'reproducible-check');
const EXCLUDE = new Set(['BUILD-INFO.json']);
mkdirSync(reportDir, { recursive: true });

function treeHashes(dir) {
  const lines = [];
  const walk = (d) => {
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      const rel = path.relative(dir, p).replaceAll('\\', '/');
      if (e.isDirectory()) walk(p);
      else if (!EXCLUDE.has(rel)) lines.push(`${createHash('sha256').update(readFileSync(p)).digest('hex')}  ${rel}`);
    }
  };
  walk(dir);
  return lines.sort((a, b) => a.slice(66).localeCompare(b.slice(66)));
}

function build(n) {
  console.log(`[reproducible] build ${n}: npm run build`);
  execSync('npm run build', { cwd: root, stdio: 'inherit' });
  console.log(`[reproducible] build ${n}: package (no verify, so no backend start writes into the folder)`);
  execSync('npm run package:portable -- --skip-build --no-verify', { cwd: root, stdio: 'inherit' });
  const lines = treeHashes(outDir);
  writeFileSync(path.join(reportDir, `build-${n}.sha256`), `${lines.join('\n')}\n`);
  return lines;
}

const a = build(1);
const b = build(2);
const ma = new Map(a.map((l) => [l.slice(66), l.slice(0, 64)]));
const mb = new Map(b.map((l) => [l.slice(66), l.slice(0, 64)]));
const diff = [];
for (const [f, h] of ma) {
  if (!mb.has(f)) diff.push(`only in build 1: ${f}`);
  else if (mb.get(f) !== h) diff.push(`differs: ${f}`);
}
for (const f of mb.keys()) if (!ma.has(f)) diff.push(`only in build 2: ${f}`);
writeFileSync(path.join(reportDir, 'diff.txt'), diff.length ? `${diff.join('\n')}\n` : 'identical\n');
console.log(`[reproducible] ${a.length} files compared (BUILD-INFO.json excluded): ${diff.length ? `${diff.length} differ` : 'identical'}`);
for (const d of diff.slice(0, 40)) console.log(`  ${d}`);
process.exit(diff.length ? 1 : 0);
