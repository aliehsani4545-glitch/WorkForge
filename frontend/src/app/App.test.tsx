import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { App } from './App';
import { SECTIONS } from './sections';
import { THEME_STORAGE_KEY } from './theme';

function healthyBackend() {
  return installMockBridge((method, path, body) => {
    if (method === 'GET' && path === '/api/v1/system/health') return ok({ status: 'ok', version: '0.1.0', pid: 4242, uptime_seconds: 3 });
    if (method === 'GET' && path === '/api/v1/settings') return ok({ theme: 'dark', default_preview_rows: 200, max_import_mb: 500, random_seed_default: 42 });
    if (method === 'PATCH' && path === '/api/v1/settings') return ok({ theme: (body as { theme: string }).theme, default_preview_rows: 200, max_import_mb: 500, random_seed_default: 42 });
    return fail(404, 'not_found', 'Not found');
  });
}

describe('App shell', () => {
  it('shows the e2e status elements exactly once on startup', async () => {
    healthyBackend();
    render(<App />);
    const health = await screen.findByTestId('backend-health');
    expect(health.textContent).toMatch(/^Health: ok \(v0\.1\.0, pid 4242\)$/);
    expect(screen.getAllByTestId('backend-state')).toHaveLength(1);
    expect(screen.getAllByTestId('backend-health')).toHaveLength(1);
    expect(screen.getByTestId('backend-state').textContent).toContain('Backend: ready');
  });

  it('reports an error state without a bridge', () => {
    render(<App />);
    expect(screen.getByTestId('backend-state').textContent).toContain('Backend: error');
    expect(screen.queryByTestId('backend-health')).toBeNull();
  });

  it('navigates between sections; an implemented section renders its page, not the Planned page', async () => {
    healthyBackend();
    render(<App />);
    await screen.findByTestId('backend-health');
    fireEvent.click(screen.getByTestId('nav-model-studio'));
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Model Studio');
    expect(screen.getByTestId('model-studio-page')).toBeTruthy();
    expect(screen.queryByTestId('planned-page')).toBeNull();
    // Sections that are still planned (if any) show the honest Planned page; it is covered in sections.test.tsx.
    const planned = SECTIONS.find((s) => !s.implemented);
    if (planned) {
      fireEvent.click(screen.getByTestId(`nav-${planned.id}`));
      expect(screen.getByText(`Planned — Phase ${planned.phase}`)).toBeTruthy();
    }
    fireEvent.click(screen.getByTestId('nav-dashboard'));
    expect(screen.queryByTestId('planned-page')).toBeNull();
  });

  it('applies the theme from settings and caches it', async () => {
    healthyBackend();
    render(<App />);
    await screen.findByTestId('backend-health');
    await screen.findByRole('button', { name: /Theme: Dark/ });
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
  });
});
