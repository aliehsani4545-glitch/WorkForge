import path from 'node:path';
import { describe, expect, it } from 'vitest';

import { resolveLaunchCommand } from '../electron/backend';

const RES = path.join('C:', 'WorkForge', 'resources');

describe('resolveLaunchCommand', () => {
  it('uses the dev venv when not packaged', () => {
    const c = resolveLaunchCommand({ repoRoot: path.join('C:', 'repo'), packaged: false });
    expect(c.args).toEqual(['-m', 'app']);
    expect(c.cwd).toBe(path.join('C:', 'repo', 'backend'));
  });

  it('prefers a frozen backend executable when one is packaged', () => {
    const c = resolveLaunchCommand({ repoRoot: 'x', resourcesPath: RES, packaged: true, exists: () => true });
    expect(c.command).toBe(path.join(RES, 'backend', 'workforge-backend.exe'));
    expect(c.args).toEqual([]);
  });

  it('falls back to the bundled Python runtime of the portable build', () => {
    const c = resolveLaunchCommand({ repoRoot: 'x', resourcesPath: RES, packaged: true, exists: () => false });
    expect(c.command).toBe(path.join(RES, 'python', 'python.exe'));
    expect(c.args).toEqual(['-E', '-s', '-m', 'app']);
    expect(c.cwd).toBe(path.join(RES, 'backend'));
  });
});
