import { useEffect, useState, type FormEvent } from 'react';

import { endpoints } from '@/api/endpoints';
import { PROJECT_DESCRIPTION_MAX, PROJECT_NAME_MAX, type ErrorBody, type Project, type ProjectUpdate } from '@/api/types';
import { Button, ErrorState, Input, Textarea } from '@/components/ui';

import { validateProjectDescription, validateProjectName } from './projectFilters';

export function ProjectEditForm({ project, onSaved }: { project: Project; onSaved: (p: Project) => void }) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description);
  const [conflict, setConflict] = useState<string | null>(null);
  const [error, setError] = useState<(ErrorBody & { status: number }) | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setName(project.name);
    setDescription(project.description);
    setConflict(null);
    setError(null);
    setSaved(false);
  }, [project.id, project.name, project.description]);

  const trimmed = name.trim();
  const nameError = conflict ?? validateProjectName(name);
  const descError = validateProjectDescription(description);
  const changes: ProjectUpdate = {};
  if (trimmed !== project.name) changes.name = trimmed;
  if (description !== project.description) changes.description = description;
  const dirty = Object.keys(changes).length > 0;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!dirty || nameError || descError) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    const r = await endpoints.updateProject(project.id, changes);
    setSaving(false);
    if (r.ok) {
      setSaved(true);
      onSaved(r.data);
    } else if (r.status === 409) {
      setConflict(`A project named "${trimmed}" already exists.`);
    } else {
      setError({ ...r.error, status: r.status });
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3" noValidate>
      <Input
        label="Name"
        value={name}
        maxLength={PROJECT_NAME_MAX}
        onChange={(e) => {
          setName(e.target.value);
          setConflict(null);
          setSaved(false);
        }}
        error={nameError}
        autoComplete="off"
      />
      <Textarea
        label="Description"
        value={description}
        maxLength={PROJECT_DESCRIPTION_MAX}
        rows={3}
        onChange={(e) => {
          setDescription(e.target.value);
          setSaved(false);
        }}
        error={descError}
      />
      {error && <ErrorState compact title="Could not save changes" code={error.code} message={error.message} status={error.status} />}
      <div className="flex items-center gap-2">
        <Button type="submit" variant="primary" size="sm" disabled={!dirty || !!nameError || !!descError} loading={saving}>
          Save changes
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={!dirty || saving}
          onClick={() => {
            setName(project.name);
            setDescription(project.description);
            setConflict(null);
          }}
        >
          Revert
        </Button>
        {saved && !dirty && (
          <span role="status" className="text-xs text-success">
            Saved
          </span>
        )}
      </div>
    </form>
  );
}
