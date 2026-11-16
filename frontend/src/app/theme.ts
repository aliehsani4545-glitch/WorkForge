/**
 * Theme resolution and caching. The cached preference is applied in main.tsx
 * before React renders (no inline scripts: the CSP forbids them).
 */
import type { Theme } from '@/api/types';

export const THEME_STORAGE_KEY = 'workforge.theme';
export type ResolvedTheme = 'dark' | 'light';

export function isTheme(value: unknown): value is Theme {
  return value === 'system' || value === 'dark' || value === 'light';
}

export function readCachedTheme(): Theme {
  try {
    const v = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isTheme(v) ? v : 'system';
  } catch {
    return 'system';
  }
}

export function writeCachedTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    /* storage unavailable: theme still applies for this session */
  }
}

const DARK_QUERY = '(prefers-color-scheme: dark)';

export function systemPrefersDark(): boolean {
  try {
    return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches;
  } catch {
    return false;
  }
}

export function resolveTheme(theme: Theme): ResolvedTheme {
  if (theme === 'system') return systemPrefersDark() ? 'dark' : 'light';
  return theme;
}

export function applyTheme(theme: Theme): ResolvedTheme {
  const resolved = resolveTheme(theme);
  document.documentElement.dataset.theme = resolved;
  return resolved;
}

/** Subscribes to OS theme changes; returns an unsubscribe function. */
export function onSystemThemeChange(listener: () => void): () => void {
  try {
    if (typeof window.matchMedia !== 'function') return () => {};
    const mql = window.matchMedia(DARK_QUERY);
    mql.addEventListener('change', listener);
    return () => mql.removeEventListener('change', listener);
  } catch {
    return () => {};
  }
}
