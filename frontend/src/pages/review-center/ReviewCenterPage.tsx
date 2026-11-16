import { FolderKanban } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel } from '@/components/ui';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from '@/pages/file-explorer/ProjectPicker';

import { ReviewCenterProjectView } from './ReviewCenterProjectView';

export function ReviewCenterPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());

  return (
    <div className="flex min-h-full flex-col gap-3 p-4" data-testid="review-center-page">
      <p className="max-w-4xl text-xs text-fg-muted">
        Export for external review (Claude, other AI, or human) as a file, give it to the reviewer yourself, then import the
        reviewer&apos;s WorkForge Review Protocol (WRP) response here. WorkForge never contacts an AI service. Imported content
        is treated as untrusted data: it is shown as plain text, verified with WorkForge&apos;s own deterministic methods, and
        never applied automatically.
      </p>
      <QueryView
        state={projects}
        resource="projects"
        isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState
              icon={FolderKanban}
              title="No active projects"
              description="Reviews belong to a project. Create a project and attach and inspect data files first."
              action={
                <Button size="sm" variant="primary" onClick={() => navigate('projects')}>
                  Go to Projects
                </Button>
              }
            />
          </Panel>
        }
      >
        {(list) => {
          const projectId = resolveInitialProject(list, chosen);
          const project = list.find((p) => p.id === projectId);
          if (!project) return null;
          return (
            <>
              <ProjectPicker
                projects={list}
                value={project.id}
                onChange={(id) => {
                  setChosen(id);
                  writeLastProjectId(id);
                }}
              />
              <ReviewCenterProjectView key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
