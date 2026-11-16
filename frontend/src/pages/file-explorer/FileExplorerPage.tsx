import { FolderKanban } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel } from '@/components/ui';

import { ProjectFilesView } from './ProjectFilesView';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from './ProjectPicker';

export function FileExplorerPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());

  return (
    <div className="flex min-h-full flex-col gap-3 p-4">
      <QueryView
        state={projects}
        resource="projects"
        isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState
              icon={FolderKanban}
              title="No active projects"
              description="Files are always attached to a project. Create a project first, then add files to it here."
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
              <div className="flex flex-wrap items-end justify-between gap-3">
                <ProjectPicker
                  projects={list}
                  value={project.id}
                  onChange={(id) => {
                    setChosen(id);
                    writeLastProjectId(id);
                  }}
                />
              </div>
              <ProjectFilesView key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
