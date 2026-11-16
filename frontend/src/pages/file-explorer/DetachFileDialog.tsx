import { useState } from 'react';

import { endpoints } from '@/api/endpoints';
import type { ErrorBody, ProjectFile } from '@/api/types';
import { Button, Dialog, ErrorState } from '@/components/ui';

export interface DetachFileDialogProps {
  file: ProjectFile | null;
  onClose: () => void;
  onDetached: (file: ProjectFile) => void;
}

export function DetachFileDialog({ file, onClose, onDetached }: DetachFileDialogProps) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);

  const close = () => {
    setError(null);
    onClose();
  };

  const confirm = async () => {
    if (!file) return;
    setSubmitting(true);
    setError(null);
    const r = await endpoints.detachProjectFile(file.project_id, file.id);
    setSubmitting(false);
    if (r.ok) onDetached(file);
    else setError({ ...r.error, status: r.status });
  };

  return (
    <Dialog
      open={file !== null}
      onClose={close}
      alert
      size="sm"
      dismissible={!submitting}
      title="Detach file"
      description="Removes the file from this project's file list."
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={submitting}>
            Cancel
          </Button>
          <Button variant="danger" onClick={() => void confirm()} loading={submitting}>
            Detach file
          </Button>
        </>
      }
    >
      {file && (
        <div className="flex flex-col gap-3 text-[13px] text-fg">
          <p>
            Detach <strong className="break-all">{file.name}</strong> from this project?
          </p>
          <p className="text-fg-muted">The original file on disk is never modified, moved or deleted. Only the project&apos;s reference to it is removed.</p>
          {error && <ErrorState compact title="Could not detach file" code={error.code} message={error.message} status={error.status} />}
        </div>
      )}
    </Dialog>
  );
}
