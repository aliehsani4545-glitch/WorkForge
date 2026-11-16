import { useState, type FormEvent } from 'react';

import { endpoints } from '@/api/endpoints';
import { PROJECT_DESCRIPTION_MAX, PROJECT_NAME_MAX, type ErrorBody, type Project } from '@/api/types';
import { Button, Dialog, ErrorState, Input, Textarea } from '@/components/ui';

import { validateProjectDescription, validateProjectName } from './projectFilters';

export function CreateProjectDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (p: Project) => void }) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [touched, setTouched] = useState(false);
  const [nameConflict, setNameConflict] = useState<string | null>(null);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const nameError = nameConflict ?? (touched ? validateProjectName(name) : null);
  const descError = validateProjectDescription(description);

  const reset = () => {
    setName('');
    setDescription('');
    setTouched(false);
    setNameConflict(null);
    setError(null);
  };

  const close = () => {
    reset();
    onClose();
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (validateProjectName(name) || descError) return;
    setSubmitting(true);
    setError(null);
    const r = await endpoints.createProject({ name: name.trim(), description });
    setSubmitting(false);
    if (r.ok) {
      reset();
      onCreated(r.data);
      return;
    }
    if (r.status === 409) setNameConflict(`A project named "${name.trim()}" already exists. Choose another name.`);
    else setError({ ...r.error, status: r.status });
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      dismissible={!submitting}
      title="New project"
      description="A project is a self-contained folder holding its files, analyses and history."
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={submitting}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="create-project-form" loading={submitting}>
            Create project
          </Button>
        </>
      }
    >
      <form id="create-project-form" onSubmit={(e) => void submit(e)} className="flex flex-col gap-3" noValidate>
        <Input
          label="Name"
          data-autofocus
          value={name}
          maxLength={PROJECT_NAME_MAX}
          onChange={(e) => {
            setName(e.target.value);
            setNameConflict(null);
          }}
          onBlur={() => setTouched(true)}
          error={nameError}
          hint={`Required, unique, up to ${PROJECT_NAME_MAX} characters.`}
          autoComplete="off"
          required
        />
        <Textarea
          label="Description"
          value={description}
          maxLength={PROJECT_DESCRIPTION_MAX}
          onChange={(e) => setDescription(e.target.value)}
          error={descError}
          hint={`Optional. ${description.length}/${PROJECT_DESCRIPTION_MAX}`}
        />
        {error && <ErrorState compact title="Could not create project" code={error.code} message={error.message} status={error.status} />}
      </form>
    </Dialog>
  );
}
