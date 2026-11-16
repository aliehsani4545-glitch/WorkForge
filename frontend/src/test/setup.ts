// Vitest setup (jsdom). Globals are off, so RTL's auto-cleanup must be registered explicitly.
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(() => {
  cleanup();
  delete window.workforge;
  try {
    window.localStorage.clear();
  } catch {
    /* ignore */
  }
  delete document.documentElement.dataset.theme;
});
