import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { BackendStatusProvider } from '@/api/backendStatus';
import type { BackupInfo, Project } from '@/api/types';
import { fail, installMockBridge, ok } from '@/test/mockBridge';

import { BackupsList } from './BackupsList';

const BACKUP: BackupInfo = {
  backup_id: 'prj_0123456789abcdef-20261201T100000000000Z',
  project_id: 'prj_0123456789abcdef',
  created_at: '2026-12-01T10:00:00Z',
  size_bytes: 2048,
  sha256: 'a'.repeat(64),
};
const RESTORED: Project = {
  id: 'prj_fedcba9876543210', name: 'Plan (restored 2026-12-01 10:00)', description: '', archived: false,
  created_at: '2026-12-01T11:00:00Z', updated_at: '2026-12-01T11:00:00Z', file_count: 0,
};

function renderList(props: Parameters<typeof BackupsList>[0]) {
  return render(<BackendStatusProvider><BackupsList {...props} /></BackendStatusProvider>);
}

describe('BackupsList', () => {
  it('lists all backups (also of deleted projects) and restores one as a project', async () => {
    const mock = installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/backups') return ok([BACKUP]);
      if (method === 'POST' && path === `/api/v1/backups/${BACKUP.backup_id}/restore`) return ok(RESTORED, 201);
      return fail(404, 'not_found', path);
    });
    const onRestored = vi.fn();
    renderList({ onRestored });
    expect(await screen.findByText('prj_0123456789abcdef')).toBeTruthy(); // project column in "all" mode
    expect(screen.queryByRole('button', { name: /Create backup/ })).toBeNull();
    const restore = screen.getByRole('button', { name: `Restore ${BACKUP.backup_id}` }) as HTMLButtonElement;
    await waitFor(() => expect(restore.disabled).toBe(false));
    fireEvent.click(restore);
    await waitFor(() => expect(onRestored).toHaveBeenCalledWith(RESTORED));
    expect(screen.getByRole('status').textContent).toContain('Plan (restored 2026-12-01 10:00)');
    expect(mock.request.mock.calls.some(([m, p]) => m === 'POST' && String(p).endsWith('/restore'))).toBe(true);
  });

  it('shows why a restore was refused', async () => {
    installMockBridge((method, path) => {
      if (method === 'GET' && path === '/api/v1/projects/prj_0123456789abcdef/backups') return ok([BACKUP]);
      if (method === 'POST') return fail(422, 'backup_corrupt', 'The backup archive does not match its recorded SHA-256');
      return fail(404, 'not_found', path);
    });
    renderList({ projectId: 'prj_0123456789abcdef' });
    const restore = (await screen.findByRole('button', { name: `Restore ${BACKUP.backup_id}` })) as HTMLButtonElement;
    expect(screen.getByRole('button', { name: /Create backup/ })).toBeTruthy();
    await waitFor(() => expect(restore.disabled).toBe(false));
    fireEvent.click(restore);
    expect(await screen.findByText('backup_corrupt')).toBeTruthy();
    expect(screen.getByText(/does not match its recorded SHA-256/)).toBeTruthy();
  });
});
