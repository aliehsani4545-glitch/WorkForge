import { FolderKanban } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel } from '@/components/ui';
import { formatRelative } from '@/lib/format';

const LIMIT = 6;

export function RecentProjectsPanel() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);

  return (
    <Panel
      title="Recent projects"
      flush
      actions={
        <Button size="sm" variant="ghost" onClick={() => navigate('projects')}>
          All projects
        </Button>
      }
    >
      <div className="p-3">
        <QueryView
          state={projects}
          resource="projects"
          compact
          isEmpty={(d) => d.length === 0}
          empty={
            <EmptyState
              compact
              icon={FolderKanban}
              title="No projects yet"
              description="Create a project to start organising files and analyses."
              action={
                <Button size="sm" variant="primary" onClick={() => navigate('projects')}>
                  Go to Projects
                </Button>
              }
            />
          }
        >
          {(list) => (
            <ul className="-mx-3 -my-3 divide-y divide-line">
              {[...list]
                .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
                .slice(0, LIMIT)
                .map((p) => (
                  <li key={p.id}>
                    <button
                      type="button"
                      onClick={() => navigate('projects', { projectId: p.id })}
                      className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-surface-2"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-[13px] font-medium text-fg">{p.name}</span>
                        <span className="block truncate text-xs text-fg-subtle">{p.description || 'No description'}</span>
                      </span>
                      <span className="shrink-0 text-right text-[11px] text-fg-subtle">
                        <span className="block">{formatRelative(p.updated_at)}</span>
                        <span className="block font-mono">{p.file_count} files</span>
                      </span>
                    </button>
                  </li>
                ))}
            </ul>
          )}
        </QueryView>
      </div>
    </Panel>
  );
}
