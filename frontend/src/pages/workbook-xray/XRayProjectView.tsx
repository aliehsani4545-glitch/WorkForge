import { Files, MousePointerClick, RefreshCw } from 'lucide-react';
import { useCallback, useMemo, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { Job, Project, ProjectFile } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, Panel } from '@/components/ui';
import { useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';

import { AnalysisOptions } from './AnalysisOptions';
import { CompareWorkbooks } from './CompareWorkbooks';
import { StructureView } from './StructureView';
import { WorkbookFileList } from './WorkbookFileList';
import { XRayViewer } from './XRayViewer';
import { DEFAULT_OPTIONS_DRAFT, analyzeDisabledReason, isAnalyzable, parseXRayOptions, sortFilesForXRay, type XRayOptionsDraft } from './xrayModel';

const STRUCTURE_TITLES: JobTitles = {
  lost: 'Lost track of the structure analysis job',
  failed: 'Structure analysis failed',
  startFailed: 'Could not start the structure analysis',
  cancelFailed: 'Cancel request failed',
};

const ANALYZE_TITLES: JobTitles = {
  lost: 'Lost track of the analysis job',
  failed: 'Analysis failed',
  startFailed: 'Could not start the analysis',
  cancelFailed: 'Cancel request failed',
};

/** Workbooks of one project: list, analysis jobs, the X-Ray viewer and comparison. Keyed by project id. */
export function XRayProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [nonce, setNonce] = useState<Record<string, number>>({});
  const [analyzed, setAnalyzed] = useState<ReadonlySet<string>>(new Set());
  const [draft, setDraft] = useState<XRayOptionsDraft>(DEFAULT_OPTIONS_DRAFT);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const options = parseXRayOptions(draft);

  const markAnalyzed = useCallback((fileId: string, exists: boolean) => {
    setAnalyzed((prev) => {
      if (prev.has(fileId) === exists) return prev;
      const next = new Set(prev);
      if (exists) next.add(fileId);
      else next.delete(fileId);
      return next;
    });
  }, []);

  const onFinished = useCallback(
    (fileId: string, job: Job) => {
      if (job.status === 'succeeded') markAnalyzed(fileId, true);
      setNonce((n) => ({ ...n, [fileId]: (n[fileId] ?? 0) + 1 }));
    },
    [markAnalyzed],
  );
  const startJob = useCallback(
    (fileId: string) => {
      const parsed = parseXRayOptions(draftRef.current);
      return endpoints.analyzeWorkbook(project.id, fileId, parsed.ok ? parsed.request : {});
    },
    [project.id],
  );
  const jobs = useKeyedJobs(startJob, onFinished, ANALYZE_TITLES);
  const [structureNonce, setStructureNonce] = useState<Record<string, number>>({});
  const startStructure = useCallback((fileId: string) => endpoints.analyzeStructure(project.id, fileId), [project.id]);
  const onStructureFinished = useCallback((fileId: string) => {
    setStructureNonce((n) => ({ ...n, [fileId]: (n[fileId] ?? 0) + 1 }));
  }, []);
  const structureJobs = useKeyedJobs(startStructure, onStructureFinished, STRUCTURE_TITLES);

  const sorted = useMemo(() => (files.data ? sortFilesForXRay(files.data) : []), [files.data]);
  const selected = files.data?.find((f) => f.id === selectedId) ?? null;
  const analyzableCount = sorted.filter(isAnalyzable).length;

  const analyze = (f: ProjectFile) => {
    if (!options.ok || analyzeDisabledReason(f) !== null) return;
    setSelectedId(f.id);
    void jobs.start(f.id);
  };

  return (
    <>
      <Panel
        flush
        title="Workbooks"
        subtitle={files.data ? `${analyzableCount} of ${files.data.length} files in ${project.name} can be analysed` : undefined}
        actions={
          <Button size="icon" variant="ghost" aria-label="Refresh files" onClick={files.refetch} disabled={!ready}>
            <RefreshCw size={14} aria-hidden="true" />
          </Button>
        }
      >
        <div className="border-b border-line px-3 py-2">
          <AnalysisOptions draft={draft} onChange={setDraft} />
        </div>
        <div className="max-h-[360px] overflow-auto p-3">
          <QueryView
            state={files}
            resource="files"
            isEmpty={(d) => d.length === 0}
            empty={
              <EmptyState
                icon={Files}
                title="No files attached"
                description="Attach .xlsx or .xlsm workbooks to this project in File Explorer, then analyse them here."
                action={
                  <Button size="sm" variant="primary" onClick={() => navigate('file-explorer')}>
                    Go to File Explorer
                  </Button>
                }
              />
            }
          >
            {() => (
              <div className="-m-3">
                <WorkbookFileList
                  files={sorted}
                  selectedId={selectedId}
                  onSelect={(f) => setSelectedId(f.id)}
                  jobState={jobs.get}
                  analyzed={analyzed}
                  onAnalyze={analyze}
                  onCancel={(f) => void jobs.cancel(f.id)}
                  disabled={!ready || !options.ok}
                />
              </div>
            )}
          </QueryView>
        </div>
      </Panel>

      {selected ? (
        <XRayViewer
          key={selected.id}
          reloadToken={nonce[selected.id] ?? 0}
          projectId={project.id}
          file={selected}
          analyzing={jobs.isActive(selected.id)}
          analyzeDisabled={!ready || !options.ok || analyzeDisabledReason(selected) !== null}
          onAnalyze={() => analyze(selected)}
          onRecordKnown={markAnalyzed}
        />
      ) : (
        analyzableCount > 0 && (
          <Panel>
            <EmptyState compact icon={MousePointerClick} title="No workbook selected" description="Select a workbook to view its latest X-Ray analysis." />
          </Panel>
        )
      )}

      {selected && isAnalyzable(selected) && (
        <>
          {structureJobs.get(selected.id)?.error && (
            <p role="alert" className="text-xs text-danger">{structureJobs.get(selected.id)?.error?.title}: {structureJobs.get(selected.id)?.error?.message}</p>
          )}
          <StructureView
            key={`${selected.id}:s${structureNonce[selected.id] ?? 0}`}
            projectId={project.id}
            file={selected}
            analyzing={structureJobs.isActive(selected.id)}
            analyzeDisabled={!ready || structureJobs.isActive(selected.id)}
            onAnalyze={() => void structureJobs.start(selected.id)}
          />
        </>
      )}

      {files.data && <CompareWorkbooks key={files.data.map((f) => f.id).join(',')} projectId={project.id} files={sorted} />}
    </>
  );
}
