import { Files, Play, RefreshCw } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { DataQualityRecord, Job, Project, ProjectFile, TableRef } from '@/api/types';
import { useNavigation } from '@/app/navigation';
import { QueryView } from '@/components/QueryView';
import { Button, EmptyState, ErrorState, Panel } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

import { CompareDatasets } from './CompareDatasets';
import { FileTablePicker } from './FileTablePicker';
import { QualityOptions } from './QualityOptions';
import { QualityViewer } from './QualityViewer';
import { DEFAULT_QUALITY_DRAFT, parseQualityOptions, splitTableKey, tableKey, type QualityOptionsDraft } from './qualityModel';

const TITLES: JobTitles = {
  lost: 'Lost track of the analysis job',
  failed: 'Analysis failed',
  startFailed: 'Could not start the analysis',
  cancelFailed: 'Cancel request failed',
};

function DataStudioFiles({ project, files }: { project: Project; files: readonly ProjectFile[] }) {
  const ready = useBackendStatus().state === 'ready';
  const [selection, setSelection] = useState<TableRef>({ file_id: files[0]?.id ?? '', table_id: '' });
  const [nonce, setNonce] = useState<Record<string, number>>({});
  const [record, setRecord] = useState<DataQualityRecord | null>(null);
  const [draft, setDraft] = useState<QualityOptionsDraft>(DEFAULT_QUALITY_DRAFT);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const options = parseQualityOptions(draft);

  const onFinished = useCallback((key: string, _job: Job) => setNonce((n) => ({ ...n, [key]: (n[key] ?? 0) + 1 })), []);
  const startJob = useCallback(
    (key: string) => {
      const { fileId, tableId } = splitTableKey(key);
      const parsed = parseQualityOptions(draftRef.current);
      return endpoints.analyzeQuality(project.id, fileId, { table_id: tableId, ...(parsed.ok ? parsed.request : {}) });
    },
    [project.id],
  );
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);

  const onSelection = useCallback((ref: TableRef) => {
    setSelection(ref);
    setRecord(null);
    // Key columns belong to one table; never send the previous table's names.
    setDraft((d) => (d.duplicateKeyColumns.length ? { ...d, duplicateKeyColumns: [] } : d));
  }, []);
  const onRecord = useCallback((r: DataQualityRecord | null) => setRecord(r), []);

  const file = files.find((f) => f.id === selection.file_id);
  const key = file && selection.table_id ? tableKey(file.id, selection.table_id) : null;
  const s = key ? jobs.get(key) : undefined;
  const active = isKeyedJobActive(s);
  const analyzeDisabled = !ready || !options.ok || !key;
  const analyze = () => {
    if (key && options.ok) void jobs.start(key);
  };
  const columns = record && key && tableKey(record.file_id, record.table_id) === key ? record.report.columns.map((c) => c.name) : null;

  return (
    <>
      <Panel title="Analyse a table" subtitle={`${files.length} files in ${project.name}`}>
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-start gap-3">
            <FileTablePicker projectId={project.id} files={files} value={selection} onChange={onSelection} />
            <div className="pt-5">
              {active ? (
                <AnalyzeProgress name={selection.table_id} state={s!} onCancel={() => key && void jobs.cancel(key)} testId="quality-progress" />
              ) : (
                <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={analyze} disabled={analyzeDisabled}>
                  Analyze table
                </Button>
              )}
            </div>
          </div>
          <QualityOptions draft={draft} onChange={setDraft} columns={columns} />
          {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
          {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Analysis cancelled.</p>}
        </div>
      </Panel>

      {file && selection.table_id && key && (
        <QualityViewer
          key={`${key}:${nonce[key] ?? 0}`}
          projectId={project.id}
          fileId={file.id}
          tableId={selection.table_id}
          fileName={file.name}
          analyzing={active}
          analyzeDisabled={analyzeDisabled}
          onAnalyze={analyze}
          onRecord={onRecord}
        />
      )}

      <CompareDatasets key={files.map((f) => f.id).join(',')} projectId={project.id} files={files} />
    </>
  );
}

/** Data Studio for one project. Keyed by project id. */
export function DataStudioProjectView({ project }: { project: Project }) {
  const ready = useBackendStatus().state === 'ready';
  const { navigate } = useNavigation();
  const files = useBackendApi(() => endpoints.listProjectFiles(project.id), [project.id]);
  return (
    <>
      <div className="flex items-center justify-end">
        <Button size="sm" variant="ghost" icon={<RefreshCw size={13} aria-hidden="true" />} onClick={files.refetch} disabled={!ready}>
          Refresh files
        </Button>
      </div>
      <QueryView
        state={files}
        resource="files"
        isEmpty={(d) => d.length === 0}
        empty={
          <Panel>
            <EmptyState
              icon={Files}
              title="No files attached"
              description="Attach CSV, Excel, JSON or Parquet files to this project in File Explorer, then analyse their tables here."
              action={
                <Button size="sm" variant="primary" onClick={() => navigate('file-explorer')}>
                  Go to File Explorer
                </Button>
              }
            />
          </Panel>
        }
      >
        {(list) => <DataStudioFiles key={list.map((f) => f.id).join(',')} project={project} files={list} />}
      </QueryView>
    </>
  );
}
