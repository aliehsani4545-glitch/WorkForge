// Fails when frontend/src/api/schema.d.ts or contractCheck.generated.ts is stale relative to
// shared/contracts/openapi.json (run `npm run gen:api-types` to refresh them).
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const api = join('frontend', 'src', 'api');
const dir = mkdtempSync(join(tmpdir(), 'wf-api-types-'));
try {
  const out = join(dir, 'schema.d.ts');
  execFileSync(process.execPath, [join('node_modules', 'openapi-typescript', 'bin', 'cli.js'), join('shared', 'contracts', 'openapi.json'), '-o', out], { stdio: 'ignore' });
  const norm = (s) => s.replace(/\r\n/g, '\n');
  const stale = [];
  if (norm(readFileSync(out, 'utf8')) !== norm(readFileSync(join(api, 'schema.d.ts'), 'utf8'))) stale.push('schema.d.ts');
  const before = norm(readFileSync(join(api, 'contractCheck.generated.ts'), 'utf8'));
  execFileSync(process.execPath, [join('scripts', 'gen_contract_check.mjs')], { stdio: 'ignore' });
  if (norm(readFileSync(join(api, 'contractCheck.generated.ts'), 'utf8')) !== before) stale.push('contractCheck.generated.ts (now regenerated)');
  if (stale.length) {
    console.error(`Stale generated API types: ${stale.join(', ')}. Run: npm run gen:api-types`);
    process.exit(1);
  }
  console.log('Generated API types are up to date.');
} finally {
  rmSync(dir, { recursive: true, force: true });
}
