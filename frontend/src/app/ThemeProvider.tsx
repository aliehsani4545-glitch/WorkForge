import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ErrorBody, Theme } from '@/api/types';

import { applyTheme, onSystemThemeChange, readCachedTheme, writeCachedTheme, type ResolvedTheme } from './theme';

interface ThemeContextValue {
  theme: Theme;
  resolved: ResolvedTheme;
  /** Applies immediately, caches locally and persists via the settings API. */
  setTheme: (theme: Theme) => Promise<ErrorBody | null>;
  /** Applies and caches without calling the API (used after a settings save). */
  adoptTheme: (theme: Theme) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(() => readCachedTheme());
  const [resolved, setResolved] = useState<ResolvedTheme>(() => applyTheme(readCachedTheme()));
  const ready = useBackendStatus().state === 'ready';

  const adoptTheme = useCallback((next: Theme) => {
    setThemeState(next);
    setResolved(applyTheme(next));
    writeCachedTheme(next);
  }, []);

  const setTheme = useCallback(
    async (next: Theme) => {
      adoptTheme(next);
      const r = await endpoints.updateSettings({ theme: next });
      return r.ok ? null : r.error;
    },
    [adoptTheme],
  );

  // Follow OS changes while in "system" mode.
  useEffect(() => {
    if (theme !== 'system') return;
    return onSystemThemeChange(() => setResolved(applyTheme('system')));
  }, [theme]);

  // The settings API is the source of truth once the backend is ready.
  useEffect(() => {
    if (!ready) return;
    let active = true;
    void endpoints.getSettings().then((r) => {
      if (active && r.ok) adoptTheme(r.data.theme);
    });
    return () => {
      active = false;
    };
  }, [ready, adoptTheme]);

  const value = useMemo(() => ({ theme, resolved, setTheme, adoptTheme }), [theme, resolved, setTheme, adoptTheme]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error('useTheme must be used inside ThemeProvider');
  return ctx;
}
