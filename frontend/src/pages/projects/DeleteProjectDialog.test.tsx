import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { Project } from '@/api/types';
import { installMockBridge, ok } from '@/test/mockBridge';

import { DeleteProjectDialog } from './DeleteProjectDialog';

const PROJECT: Project = {
  id: 'prj_0123456789abcdef',
  name: "Q3 Budget (draft)!",
  description: '',
  archived: false,
  created_at: '2026-11-01T10:00:00Z',
  updated_at: '2026-11-02T10:00:00Z',
  file_count: 0,
};

function deleteButton() {
  return screen.getByRole('button', { name: 'Delete project' }) as HTMLButtonElement;
}

describe('DeleteProjectDialog', () => {
  it('keeps the delete button disabled until the exact name is typed', async () => {
    const mock = installMockBridge(() => ok({ status: 'deleted', trash_path_name: 'trash_1' }));
    const onDeleted = vi.fn();
    render(<DeleteProjectDialog project={PROJECT} open onClose={() => {}} onDeleted={onDeleted} />);
    const input = screen.getByLabelText('Project name');

    expect(deleteButton().disabled).toBe(true);
    for (const wrong of ['Q3 Budget', 'q3 budget (draft)!', ' Q3 Budget (draft)!', 'Q3 Budget (draft)! ']) {
      fireEvent.change(input, { target: { value: wrong } });
      expect(deleteButton().disabled).toBe(true);
    }
    fireEvent.change(input, { target: { value: PROJECT.name } });
    expect(deleteButton().disabled).toBe(false);

    fireEvent.click(deleteButton());
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith({ status: 'deleted', trash_path_name: 'trash_1' }));
    // Query is strictly encoded so it passes the IPC query allowlist (no raw !, (, ) or spaces).
    const [method, path] = mock.request.mock.calls[0]!;
    expect(method).toBe('DELETE');
    expect(path).toBe('/api/v1/projects/prj_0123456789abcdef?confirm=Q3%20Budget%20%28draft%29%21');
    expect(/^[A-Za-z0-9_\-.~%=&+,:]*$/.test(String(path).split('?')[1])).toBe(true);
  });

  it('shows the backend error when deletion is refused', async () => {
    installMockBridge(() => ({ ok: false, status: 422, error: { code: 'confirmation_required', message: 'Confirmation does not match' } }));
    render(<DeleteProjectDialog project={PROJECT} open onClose={() => {}} onDeleted={() => {}} />);
    fireEvent.change(screen.getByLabelText('Project name'), { target: { value: PROJECT.name } });
    fireEvent.click(deleteButton());
    expect(await screen.findByText('confirmation_required')).toBeTruthy();
    expect(screen.getByText('Confirmation does not match')).toBeTruthy();
  });
});
