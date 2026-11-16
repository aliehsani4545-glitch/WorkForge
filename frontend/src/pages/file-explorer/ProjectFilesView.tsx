import { FilePlus2, Files, MousePointerClick, RefreshCw } from 'lucide-react';
import { useCallback, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Project, ProjectFile } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel } from '@/components/ui';

import { AttachResults, useAttachFiles } from './AttachResults';
import { DetachFileDialog } from './DetachFileDialog';
import { FileList } from './FileList';
import { InspectionViewer } from './InspectionViewer';
import { SUPPORTED_FORMATS_NOTE } from './inspectionModel';
import { useInspectJobs } from './useInspectJobs';

/** Files of one project: list, attach, inspect jobs and the inspection viewer. Keyed by project id. */
export function ProjectFilesView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detaching, setDetaching] = useState<ProjectFile | null>(null);
  const [inspectionNonce, setInspectionNonce] = useState<Record<string, number>>({});

  const refetchFiles = files.refetch;
  const onJobFinished = useCallback(
    (fileId: string) => {
      refetchFiles();
      setInspectionNonce((n) => ({ ...n, [fileId]: (n[fileId] ?? 0) + 1 }));
    },
    [refetchFiles],
  );
  const jobs = useInspectJobs(project.id, onJobFinished);
  const attach = useAttachFiles(project.id, refetchFiles);

  const selected = files.data?.find((f) => f.id === selectedId) ?? null;

  return (
    <>
      <Panel
        flush
        title="Files"
        subtitle={files.data ? `${files.data.length} attached to ${project.name}` : undefined}
        actions={
          <>
            <Button size="icon" variant="ghost" aria-label="Refresh files" onClick={files.refetch} disabled={!ready}>
              <RefreshCw size={14} aria-hidden="true" />
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<FilePlus2 size={14} aria-hidden="true" />}
              onClick={() => void attach.addFiles()}
              loading={attach.busy}
              disabled={!ready}
            >
              Add files
            </Button>
          </>
        }
      >
        <p className="border-b border-line px-3 py-1.5 text-xs text-fg-subtle">{SUPPORTED_FORMATS_NOTE}</p>
        <AttachResults state={attach} />
        <div className="max-h-[360px] overflow-auto p-3">
          <QueryView
            state={files}
            resource="files"
            isEmpty={(d) => d.length === 0}
            empty={
              <EmptyState
                icon={Files}
                title="No files attached"
                description="Add files through the native file dialog. WorkForge reads them; originals are never modified."
                action={
                  <Button size="sm" variant="primary" onClick={() => void attach.addFiles()} loading={attach.busy} disabled={!ready}>
                    Add files
                  </Button>
                }
              />
            }
          >
            {(list) => (
              <div className="-m-3">
                <FileList
                  files={list}
                  selectedId={selectedId}
                  onSelect={(f) => setSelectedId(f.id)}
                  jobState={jobs.get}
                  onInspect={(f) => void jobs.start(f.id)}
                  onCancel={(f) => void jobs.cancel(f.id)}
                  onDetach={setDetaching}
                  disabled={!ready}
                />
              </div>
            )}
          </QueryView>
        </div>
      </Panel>

      {selected ? (
        <InspectionViewer
          key={`${selected.id}:${selected.latest_inspection_id ?? ''}:${inspectionNonce[selected.id] ?? 0}`}
          projectId={project.id}
          file={selected}
          inspecting={jobs.isActive(selected.id)}
          onInspect={() => void jobs.start(selected.id)}
        />
      ) : (
        files.data &&
        files.data.length > 0 && (
          <Panel>
            <EmptyState compact icon={MousePointerClick} title="No file selected" description="Select a file to view its latest inspection." />
          </Panel>
        )
      )}

      <DetachFileDialog
        file={detaching}
        onClose={() => setDetaching(null)}
        onDetached={(f) => {
          setDetaching(null);
          jobs.clear(f.id);
          if (selectedId === f.id) setSelectedId(null);
          files.refetch();
        }}
      />
    </>
  );
}
