// Bundles the Electron main process and the sandboxed preload into CJS files.
import { build } from 'esbuild';
import { readFileSync } from 'node:fs';

const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
const common = {
  bundle: true,
  platform: 'node',
  format: 'cjs',
  target: 'node22',
  external: ['electron'],
  sourcemap: 'linked',
  logLevel: 'info',
  define: { 'process.env.npm_package_version': JSON.stringify(pkg.version) },
};

await build({ ...common, entryPoints: ['desktop/electron/main.ts'], outfile: 'desktop/dist/main.cjs' });
await build({ ...common, entryPoints: ['desktop/preload/preload.ts'], outfile: 'desktop/dist/preload.cjs' });
