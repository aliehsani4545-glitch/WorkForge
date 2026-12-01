import { Files, FolderKanban, RefreshCw } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { GraphAnalysisPayload } from '@/api/graphTypes';
import { resultsApi } from '@/api/resultsApi';
import type { AnalysisResultSummary, AnalysisResultWithPayload } from '@/api/resultsTypes';
import type { Project } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, ErrorState, Panel } from '@/components/ui';
import { ProjectPicker, readLastProjectId, resolveInitialProject, writeLastProjectId } from '@/pages/file-explorer/ProjectPicker';

import { GraphHistory } from './GraphHistory';
import { GraphWorkspace } from './GraphWorkspace';
import { SourcePanel } from './SourcePanel';

interface Open {
  buildId: string;
  analysis: AnalysisResultWithPayload<GraphAnalysisPayload> | null;
  /** Bumped to remount the workspace when the same build is reopened with another analysis. */
  n: number;
}

function GraphStudioProject({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  const [open, setOpen] = useState<Open | null>(null);
  const [nonce, setNonce] = useState(0);
  const [openError, setOpenError] = useState<{ code: string; message: string } | null>(null);

  const openRow = async (r: AnalysisResultSummary) => {
    setOpenError(null);
    if (r.kind === 'graph_build') {
      setOpen((o) => ({ buildId: r.id, analysis: null, n: (o?.n ?? 0) + 1 }));
      return;
    }
    const got = await resultsApi.get<GraphAnalysisPayload>(project.id, r.id);
    if (!got.ok) {
      setOpenError(got.error);
      return;
    }
    setOpen((o) => ({ buildId: got.data.payload.graph_result_id, analysis: got.data, n: (o?.n ?? 0) + 1 }));
  };

  return (
    <>
      <div className="flex items-center justify-end">
        <Button size="sm" variant="ghost" icon={<RefreshCw size={13} aria-hidden="true" />} onClick={files.refetch} disabled={!ready}>
          Refresh files
        </Button>
      </div>
      <QueryView state={files} resource="files">
        {(list) => (
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <div className="flex min-w-0 flex-col gap-3">
              {list.length === 0 && (
                <Panel>
                  <EmptyState
                    compact
                    icon={Files}
                    title="No files attached"
                    description="Attach a workbook or a table file in File Explorer to build a graph from it. Scheduling models work without files."
                    action={
                      <Button size="sm" variant="primary" onClick={() => navigate('file-explorer')}>
                        Go to File Explorer
                      </Button>
                    }
                  />
                </Panel>
              )}
              <SourcePanel
                key={list.map((f) => f.id).join(',')}
                project={project}
                files={list}
                onBuilt={(rid) => {
                  setNonce((x) => x + 1);
                  setOpen((o) => ({ buildId: rid, analysis: null, n: (o?.n ?? 0) + 1 }));
                }}
              />
            </div>
            <GraphHistory projectId={project.id} nonce={nonce} activeId={open?.analysis?.result.id ?? open?.buildId ?? null} onOpen={(r) => void openRow(r)} />
          </div>
        )}
      </QueryView>
      {openError && <ErrorState compact title="Could not open the result" code={openError.code} message={openError.message} />}
      {open && (
        <GraphWorkspace
          key={`${open.buildId}:${open.n}`}
          projectId={project.id}
          resultId={open.buildId}
          initialAnalysis={open.analysis}
          onAnalysed={() => setNonce((x) => x + 1)}
        />
      )}
    </>
  );
}

export function GraphStudioPage() {
  const { navigate } = useNavigation();
  const projects = useBackendApi(() => endpoints.listProjects(false), []);
  const [chosen, setChosen] = useState<string | null>(() => readLastProjectId());
  return (
    <div className="flex min-h-full flex-col gap-3 p-4" data-testid="graph-studio-page">
      <QueryView
        state={projects}
        resource="projects"
        isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState
              icon={FolderKanban}
              title="No active projects"
              description="Graphs are built within a project from its workbooks, tables and scheduling models. Create a project first."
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
              <GraphStudioProject key={project.id} project={project} />
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
