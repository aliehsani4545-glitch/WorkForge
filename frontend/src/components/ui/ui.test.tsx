import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { Button } from './Button';
import { Dialog } from './Dialog';
import { ErrorState } from './States';

describe('Dialog', () => {
  it('closes on Escape', () => {
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="Test dialog">
        <button type="button">inside</button>
      </Dialog>,
    );
    const dialog = screen.getByRole('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(dialog.getAttribute('aria-labelledby')).toBeTruthy();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('does not close on Escape when not dismissible', () => {
    const onClose = vi.fn();
    render(<Dialog open onClose={onClose} title="Busy" dismissible={false} />);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
  });

  it('traps focus and restores it to the opener', () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <Button onClick={() => setOpen(true)}>open</Button>
          <Dialog open={open} onClose={() => setOpen(false)} title="Trap" footer={<button type="button">last</button>}>
            <button type="button">first</button>
          </Dialog>
        </>
      );
    }
    render(<Harness />);
    const opener = screen.getByText('open');
    opener.focus();
    fireEvent.click(opener);
    // The close button is the first focusable element in the panel.
    const close = screen.getByLabelText('Close dialog');
    expect(document.activeElement).toBe(close);
    const last = screen.getByText('last');
    last.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});

describe('ErrorState', () => {
  it('renders the error code and message', () => {
    render(<ErrorState code="project_conflict" message="A project with this name exists" status={409} />);
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByTestId('error-code').textContent).toBe('project_conflict');
    expect(screen.getByText('A project with this name exists')).toBeTruthy();
    expect(screen.getByText(/HTTP 409/)).toBeTruthy();
  });

  it('offers retry when a handler is given', () => {
    const onRetry = vi.fn();
    render(<ErrorState code="x" message="y" onRetry={onRetry} />);
    fireEvent.click(screen.getByText('Retry'));
    expect(onRetry).toHaveBeenCalled();
  });
});
