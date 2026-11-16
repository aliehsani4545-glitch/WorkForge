import { useState, type FormEvent } from 'react';

import { endpoints } from '@/api/endpoints';
import type { ErrorBody, Project, ProjectDeleteResult } from '@/api/types';
import { Button, Dialog, ErrorState, Input } from '@/components/ui';

export interface DeleteProjectDialogProps {
  project: Project;
  open: boolean;
  onClose: () => void;
  onDeleted: (result: ProjectDeleteResult) => void;
}

/** Destructive confirmation: the delete button stays disabled until the exact project name is typed. */
export function DeleteProjectDialog({ project, open, onClose, onDeleted }: DeleteProjectDialogProps) {
  const [typed, setTyped] = useState('');
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // Exact comparison: no trimming or case folding.
  const matches = typed === project.name;

  const close = () => {
    setTyped('');
    setError(null);
    onClose();
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!matches) return;
    setSubmitting(true);
    setError(null);
    const r = await endpoints.deleteProject(project.id, typed);
    setSubmitting(false);
    if (r.ok) {
      setTyped('');
      onDeleted(r.data);
    } else {
      setError({ ...r.error, status: r.status });
    }
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      alert
      dismissible={!submitting}
      size="sm"
      title="Delete project"
      description={
        <>
          The project folder, its files, analyses and history are moved to the WorkForge trash and removed from the project
          list.
        </>
      }
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={submitting}>
            Cancel
          </Button>
          <Button variant="danger" type="submit" form="delete-project-form" disabled={!matches} loading={submitting}>
            Delete project
          </Button>
        </>
      }
    >
      <form id="delete-project-form" onSubmit={(e) => void submit(e)} className="flex flex-col gap-3" noValidate>
        <p className="text-[13px] text-fg">
          To confirm, type the project name <strong className="font-mono break-all">{project.name}</strong> exactly.
        </p>
        <Input
          label="Project name"
          data-autofocus
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          autoComplete="off"
          spellCheck={false}
        />
        {error && <ErrorState compact title="Could not delete project" code={error.code} message={error.message} status={error.status} />}
      </form>
    </Dialog>
  );
}
