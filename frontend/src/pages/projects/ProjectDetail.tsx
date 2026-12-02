import { Archive, ArchiveRestore, Trash2, X } from 'lucide-react';
import { useState } from 'react';

import { endpoints } from '@/api/endpoints';
import type { ErrorBody, Project, ProjectDeleteResult } from '@/api/types';
import { Badge, Button, ErrorState, KeyValueList, Panel, Tabs } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import { ActivityLog } from './ActivityLog';
import { BackupsList } from './BackupsList';
import { CasesPanel } from './CasesPanel';
import { DeleteProjectDialog } from './DeleteProjectDialog';
import { ProjectEditForm } from './ProjectEditForm';
import { RiskRegisterPanel } from './RiskRegisterPanel';

type DetailTab = 'details' | 'risks' | 'cases' | 'activity' | 'backups';

export interface ProjectDetailProps {
  project: Project;
  onChanged: (p: Project) => void;
  onDeleted: (p: Project, result: ProjectDeleteResult) => void;
  onClose: () => void;
}

export function ProjectDetail({ project, onChanged, onDeleted, onClose }: ProjectDetailProps) {
  const [tab, setTab] = useState<DetailTab>('details');
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [archiveError, setArchiveError] = useState<(ErrorBody & { status: number }) | null>(null);
  // Bumped after mutations so the activity log reloads.
  const [activityKey, setActivityKey] = useState(0);

  const changed = (p: Project) => {
    setActivityKey((k) => k + 1);
    onChanged(p);
  };

  const toggleArchived = async () => {
    setArchiving(true);
    setArchiveError(null);
    const r = await endpoints.updateProject(project.id, { archived: !project.archived });
    setArchiving(false);
    if (r.ok) changed(r.data);
    else setArchiveError({ ...r.error, status: r.status });
  };

  return (
    <Panel
      className="h-full"
      title={
        <span className="flex items-center gap-2 normal-case tracking-normal">
          <span className="truncate text-[13px]">{project.name}</span>
          {project.archived && <Badge tone="warning">archived</Badge>}
        </span>
      }
      subtitle={<span className="font-mono">{project.id}</span>}
      actions={
        <>
          <Button
            size="sm"
            variant="secondary"
            loading={archiving}
            icon={project.archived ? <ArchiveRestore size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
            onClick={() => void toggleArchived()}
          >
            {project.archived ? 'Unarchive' : 'Archive'}
          </Button>
          <Button size="sm" variant="danger" icon={<Trash2 size={14} aria-hidden="true" />} onClick={() => setDeleteOpen(true)}>
            Delete
          </Button>
          <Button size="icon" variant="ghost" aria-label="Close project details" onClick={onClose}>
            <X size={16} aria-hidden="true" />
          </Button>
        </>
      }
    >
      {archiveError && (
        <div className="mb-3">
          <ErrorState compact title="Could not change archive state" code={archiveError.code} message={archiveError.message} status={archiveError.status} />
        </div>
      )}
      <Tabs<DetailTab>
        label="Project details"
        value={tab}
        onChange={setTab}
        items={[
          { value: 'details', label: 'Details' },
          { value: 'risks', label: 'Risks' },
          { value: 'cases', label: 'Cases' },
          { value: 'activity', label: 'Activity' },
          { value: 'backups', label: 'Backups' },
        ]}
      >
        {tab === 'details' && (
          <div className="flex flex-col gap-4">
            <KeyValueList
              items={[
                { label: 'Created', value: formatDateTime(project.created_at), mono: true },
                { label: 'Updated', value: formatDateTime(project.updated_at), mono: true },
                { label: 'Files', value: project.file_count, mono: true },
                { label: 'Status', value: project.archived ? 'Archived' : 'Active' },
              ]}
            />
            <ProjectEditForm project={project} onSaved={changed} />
          </div>
        )}
        {tab === 'risks' && <RiskRegisterPanel projectId={project.id} />}
        {tab === 'cases' && <CasesPanel projectId={project.id} />}
        {tab === 'activity' && <ActivityLog projectId={project.id} refreshKey={activityKey} />}
        {tab === 'backups' && <BackupsList projectId={project.id} onCreated={() => setActivityKey((k) => k + 1)} />}
      </Tabs>
      <DeleteProjectDialog
        project={project}
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onDeleted={(result) => {
          setDeleteOpen(false);
          onDeleted(project, result);
        }}
      />
    </Panel>
  );
}
