import { ShieldCheck } from 'lucide-react';

import { useBackendApi } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Project } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, EmptyState, Panel } from '@/components/ui';
import { formatRelative } from '@/lib/format';
import { readLastProjectId, resolveInitialProject } from '@/pages/file-explorer/ProjectPicker';
import { historySummaryText, historyTypeLabel } from '@/pages/review-center/reviewModel';

const LIMIT = 5;

function ProjectReviewActivity({ project }: { project: Project }) {
  const history = useBackendApi(() => endpoints.reviewHistory(project.id), [project.id]);
  return (
    <QueryView state={history} resource="review activity" compact isEmpty={(d) => d.length === 0} empty={<EmptyState compact icon={ShieldCheck} title="No review activity yet" description={`No review exports or imports in ${project.name}.`} />}>
      {(events) => (
        <ul className="flex flex-col gap-1.5" aria-label="Recent review activity">
          {[...events]
            .sort((a, b) => b.created_at.localeCompare(a.created_at))
            .slice(0, LIMIT)
            .map((e) => (
              <li key={`${e.type}:${e.id}`} className="text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge>{historyTypeLabel(e.type)}</Badge>
                  <span className="text-fg-subtle">{e.round !== null ? `Round ${e.round} · ` : ''}{formatRelative(e.created_at)}</span>
                </div>
                <p className="mt-0.5 truncate text-fg">{historySummaryText(e)}</p>
              </li>
            ))}
        </ul>
      )}
    </QueryView>
  );
}

/** Recent review exports/imports of the last-used project (from the Review Center history endpoint). */
export function ReviewActivityPanel() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const id = projects.data ? resolveInitialProject(projects.data, readLastProjectId()) : null;
  const project = projects.data?.find((p) => p.id === id);
  return (
    <Panel
      title="Review activity"
      subtitle={project ? project.name : undefined}
      actions={
        <Button size="sm" variant="ghost" onClick={() => navigate('review-center')}>
          Review Center
        </Button>
      }
    >
      <QueryView state={projects} resource="projects" compact isEmpty={(d) => d.length === 0} empty={<EmptyState compact icon={ShieldCheck} title="No projects yet" />}>
        {() => (project ? <ProjectReviewActivity key={project.id} project={project} /> : null)}
      </QueryView>
    </Panel>
  );
}
