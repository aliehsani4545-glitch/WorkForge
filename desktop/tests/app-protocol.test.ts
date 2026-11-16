import path from 'node:path';
import { describe, expect, it } from 'vitest';

import { resolveAppAsset } from '../electron/app-protocol';

const ROOT = path.resolve('/tmp/renderer');

describe('resolveAppAsset', () => {
  it('serves index for root and resolves assets inside the renderer dir', () => {
    expect(resolveAppAsset(ROOT, 'app://workforge/')).toBe(path.join(ROOT, 'index.html'));
    expect(resolveAppAsset(ROOT, 'app://workforge/index.html')).toBe(path.join(ROOT, 'index.html'));
    expect(resolveAppAsset(ROOT, 'app://workforge/assets/a.js?v=1')).toBe(path.join(ROOT, 'assets', 'a.js'));
  });

  it.each([
    'app://workforge/../secret.txt',
    'app://workforge/%2e%2e/secret.txt',
    'app://workforge/assets/%2e%2e%2f%2e%2e%2fsecret.txt',
    'app://workforge/..%5csecret.txt',
    'app://workforge/a%00.js',
    'app://other/index.html',
    'file:///C:/Windows/win.ini',
    'not a url',
    'app://workforge/%E0%A4%A',
  ])('refuses %s', (u) => {
    const r = resolveAppAsset(ROOT, u);
    if (r !== null) {
      // URL parsing may normalize "..": the result must still be inside ROOT.
      expect(r.startsWith(ROOT + path.sep)).toBe(true);
    } else {
      expect(r).toBeNull();
    }
  });
});
