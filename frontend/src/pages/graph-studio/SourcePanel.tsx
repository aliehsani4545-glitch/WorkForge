import { Play, ScanSearch, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import { graphApi } from '@/api/graphApi';
import type { GraphSourceSpec } from '@/api/graphTypes';
import type { Project, ProjectFile, TableRef } from '@/api/types';
import { Button, Checkbox, ErrorState, Input, Panel, ProgressBar, Select, Spinner, Tabs } from '@/components/ui';
import { FileTablePicker } from '@/pages/data-studio/FileTablePicker';

import { useJobRun, type JobRun } from './useJobRun';

type SourceTab = 'workbook' | 'table' | 'process' | 'entities' | 'schedule';

const TABS = [
  { value: 'workbook' as const, label: 'Workbook dependencies' },
  { value: 'table' as const, label: 'Table edge list' },
  { value: 'process' as const, label: 'Process (event log)' },
  { value: 'entities' as const, label: 'Entity columns' },
  { value: 'schedule' as const, label: 'Scheduling model' },
];

const WORKBOOK_EXT = new Set(['xlsx', 'xlsm']);

type SpecSink = (key: string) => void;

/** Reports the current source spec (as a JSON key, empty when incomplete) to the parent. */
function useReportSpec(spec: GraphSourceSpec | null, onSpec: SpecSink) {
  const key = spec ? JSON.stringify(spec) : '';
  useEffect(() => {
    onSpec(key);
  }, [key, onSpec]);
  useEffect(() => () => onSpec(''), [onSpec]);
}

function JobLine({ job, label, testId }: { job: JobRun; label: string; testId: string }) {
  if (!job.running) return null;
  return (
    <div className="flex items-center gap-3" data-testid={testId}>
      <div className="w-48">
        <ProgressBar value={job.job?.progress ?? null} label={label} />
      </div>
      <span className="text-xs text-fg-muted">{job.job?.message ?? 'Starting…'}</span>
      <Button size="sm" variant="ghost" icon={<X size={13} aria-hidden="true" />} onClick={() => void job.cancel()}>
        Cancel
      </Button>
    </div>
  );
}

function WorkbookSource({ project, files, onSpec }: { project: Project; files: ProjectFile[]; onSpec: SpecSink }) {
  const ready = useBackendStatus().state === 'ready';
  const books = files.filter((f) => WORKBOOK_EXT.has(f.extension.replace(/^\./, '').toLowerCase()));
  const [fileId, setFileId] = useState(books[0]?.id ?? '');
  const [granularity, setGranularity] = useState<'sheet' | 'cell'>('sheet');
  const [limit, setLimit] = useState('50');
  const xray = useBackendApi(() => endpoints.getXRay(project.id, fileId), [project.id, fileId], { enabled: fileId !== '' });
  const xrayJob = useJobRun();
  const limitNum = Number(limit);
  const valid = Number.isInteger(limitNum) && limitNum >= 1 && limitNum <= 10000;
  const hasXray = !!xray.data && !xray.error;
  const spec: GraphSourceSpec | null =
    fileId && hasXray && valid ? { source: 'workbook', file_id: fileId, granularity, range_expansion_limit: limitNum } : null;

  useReportSpec(spec, onSpec);

  if (books.length === 0) {
    return <p className="text-xs text-fg-muted">No .xlsx or .xlsm files are attached to this project. Attach a workbook in File Explorer.</p>;
  }
  const runXray = async () => {
    const done = await xrayJob.run(() => endpoints.analyzeWorkbook(project.id, fileId));
    if (done) xray.refetch();
  };
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="w-64">
          <Select label="Workbook" value={fileId} onChange={setFileId} options={books.map((f) => ({ value: f.id, label: f.name }))} />
        </div>
        <div className="w-40">
          <Select
            label="Granularity"
            value={granularity}
            onChange={setGranularity}
            options={[
              { value: 'sheet', label: 'Sheets' },
              { value: 'cell', label: 'Formula cells' },
            ]}
          />
        </div>
        {granularity === 'cell' && (
          <div className="w-44">
            <Input
              label="Expand ranges up to (cells)"
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              error={valid ? null : 'Whole number 1–10000'}
            />
          </div>
        )}
      </div>
      <div className="text-xs" data-testid="xray-status">
        {xray.loading && !xray.data && <Spinner label="Checking Workbook X-Ray…" />}
        {hasXray && (
          <span className="text-fg-muted">
            Uses the Workbook X-Ray of {new Date(xray.data!.created_at).toLocaleString()} ({xray.data!.xray.formula_count} formulas,
            {' '}
            {xray.data!.xray.sheets.length} sheets).
          </span>
        )}
        {xray.error && xray.error.code === 'not_analyzed' && (
          <span className="flex items-center gap-2 text-fg-muted">
            This workbook has not been analysed with Workbook X-Ray yet. The graph is built from X-Ray's formula references.
            <Button size="sm" icon={<ScanSearch size={13} aria-hidden="true" />} onClick={() => void runXray()} disabled={!ready || xrayJob.running}>
              Run Workbook X-Ray
            </Button>
          </span>
        )}
        {xray.error && xray.error.code !== 'not_analyzed' && (
          <ErrorState compact title="Could not read the Workbook X-Ray" code={xray.error.code} message={xray.error.message} status={xray.errorStatus} onRetry={xray.refetch} />
        )}
      </div>
      <JobLine job={xrayJob} label="Workbook X-Ray" testId="xray-progress" />
      {xrayJob.error && <ErrorState compact title="Workbook X-Ray failed" code={xrayJob.error.code} message={xrayJob.error.message} status={xrayJob.error.status} />}
    </div>
  );
}

function TableSource({ project, files, onSpec }: { project: Project; files: ProjectFile[]; onSpec: SpecSink }) {
  const [ref, setRef] = useState<TableRef>({ file_id: files[0]?.id ?? '', table_id: '' });
  const [src, setSrc] = useState('');
  const [tgt, setTgt] = useState('');
  const [weight, setWeight] = useState('');
  const [type, setType] = useState('');
  const [direction, setDirection] = useState('');
  const [directed, setDirected] = useState(true);
  const [meaning, setMeaning] = useState<'strength' | 'distance'>('strength');
  const onRef = useCallback((r: TableRef) => {
    setRef(r);
    setSrc('');
    setTgt('');
    setWeight('');
    setType('');
    setDirection('');
  }, []);
  const cols = useBackendApi(() => graphApi.columns(project.id, ref.file_id, ref.table_id), [project.id, ref.file_id, ref.table_id], {
    enabled: ref.file_id !== '' && ref.table_id !== '',
  });
  const names = cols.data?.map((c) => c.name) ?? [];
  const pick = (value: string) => (names.includes(value) ? value : '');
  const s = pick(src) || names[0] || '';
  const t = pick(tgt) || names.find((n) => n !== s) || '';
  const spec: GraphSourceSpec | null =
    ref.file_id && ref.table_id && s && t && s !== t && !cols.error
      ? {
          source: 'table',
          file_id: ref.file_id,
          table_id: ref.table_id,
          source_column: s,
          target_column: t,
          weight_column: pick(weight) || null,
          type_column: pick(type) || null,
          direction_column: directed ? pick(direction) || null : null,
          directed,
          weight_meaning: meaning,
        }
      : null;
  useReportSpec(spec, onSpec);
  if (files.length === 0) return <p className="text-xs text-fg-muted">No files are attached to this project.</p>;
  const opt = names.map((n) => ({ value: n, label: n }));
  const optional = [{ value: '', label: '(none)' }, ...opt];
  return (
    <div className="flex flex-col gap-3">
      <FileTablePicker projectId={project.id} files={files} value={ref} onChange={onRef} />
      {cols.loading && !cols.data && <Spinner label="Loading columns…" />}
      {cols.error && <ErrorState compact title="Could not read the table's columns" code={cols.error.code} message={cols.error.message} status={cols.errorStatus} onRetry={cols.refetch} />}
      {cols.data && (
        <div className="flex flex-wrap items-start gap-3">
          <div className="w-44">
            <Select label="Source column" value={s} onChange={setSrc} options={opt} />
          </div>
          <div className="w-44">
            <Select label="Target column" value={t} onChange={setTgt} options={opt} error={s === t ? 'Must differ from source' : null} />
          </div>
          <div className="w-40">
            <Select label="Weight column" value={pick(weight)} onChange={setWeight} options={optional} />
          </div>
          <div className="w-40">
            <Select label="Type column" value={pick(type)} onChange={setType} options={optional} />
          </div>
          {pick(weight) && (
            <div className="w-40">
              <Select
                label="Weight means"
                value={meaning}
                onChange={setMeaning}
                options={[
                  { value: 'strength', label: 'Strength (higher = closer)' },
                  { value: 'distance', label: 'Distance (lower = closer)' },
                ]}
              />
            </div>
          )}
          <div className="flex flex-col gap-2 pt-5">
            <Checkbox checked={directed} onChange={setDirected} label="Directed" />
          </div>
          {directed && (
            <div className="w-40">
              <Select label="Direction column" value={pick(direction)} onChange={setDirection} options={optional} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Shared table + column picking for the event-log and entity builders. */
function useTableColumns(projectId: string, files: ProjectFile[]) {
  const [ref, setRef] = useState<TableRef>({ file_id: files[0]?.id ?? '', table_id: '' });
  const cols = useBackendApi(() => graphApi.columns(projectId, ref.file_id, ref.table_id), [projectId, ref.file_id, ref.table_id], {
    enabled: ref.file_id !== '' && ref.table_id !== '',
  });
  return { ref, setRef, cols, names: cols.data?.map((c) => c.name) ?? [] };
}

function ProcessSource({ project, files, onSpec }: { project: Project; files: ProjectFile[]; onSpec: SpecSink }) {
  const { ref, setRef, cols, names } = useTableColumns(project.id, files);
  const [pickCase, setCase] = useState('');
  const [pickAct, setAct] = useState('');
  const [pickTs, setTs] = useState('');
  const [startEnd, setStartEnd] = useState(true);
  const pick = (v: string, i: number) => (names.includes(v) ? v : names[i] ?? '');
  const c = pick(pickCase, 0);
  const a = pick(pickAct, 1);
  const t = pick(pickTs, 2);
  const distinct = new Set([c, a, t]).size === 3;
  const spec: GraphSourceSpec | null = ref.file_id && ref.table_id && c && a && t && distinct && !cols.error
    ? { source: 'event_log', file_id: ref.file_id, table_id: ref.table_id, case_column: c, activity_column: a, timestamp_column: t, include_start_end: startEnd }
    : null;
  useReportSpec(spec, onSpec);
  if (files.length === 0) return <p className="text-xs text-fg-muted">No files are attached to this project.</p>;
  const opt = names.map((n) => ({ value: n, label: n }));
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">One row per event. Within each case, events are ordered by time; an edge a → b counts how often b directly followed a, with the time between them.</p>
      <FileTablePicker projectId={project.id} files={files} value={ref} onChange={setRef} />
      {cols.error && <ErrorState compact title="Could not read the table's columns" code={cols.error.code} message={cols.error.message} status={cols.errorStatus} onRetry={cols.refetch} />}
      {cols.data && (
        <div className="flex flex-wrap items-start gap-3">
          <div className="w-44"><Select label="Case column" value={c} onChange={setCase} options={opt} /></div>
          <div className="w-44"><Select label="Activity column" value={a} onChange={setAct} options={opt} /></div>
          <div className="w-44"><Select label="Time column" value={t} onChange={setTs} options={opt} error={distinct ? null : 'The three columns must differ'} /></div>
          <div className="pt-5"><Checkbox checked={startEnd} onChange={setStartEnd} label="Start and End nodes" /></div>
        </div>
      )}
    </div>
  );
}

function EntitySource({ project, files, onSpec }: { project: Project; files: ProjectFile[]; onSpec: SpecSink }) {
  const { ref, setRef, cols, names } = useTableColumns(project.id, files);
  const [chosen, setChosen] = useState<string[]>([]);
  const valid = chosen.filter((n) => names.includes(n));
  const spec: GraphSourceSpec | null = ref.file_id && ref.table_id && valid.length >= 2 && valid.length <= 6 && !cols.error
    ? { source: 'entities', file_id: ref.file_id, table_id: ref.table_id, columns: valid }
    : null;
  useReportSpec(spec, onSpec);
  if (files.length === 0) return <p className="text-xs text-fg-muted">No files are attached to this project.</p>;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">Values in the same row are linked (undirected). Choose 2–6 columns; equal text in different columns stays separate.</p>
      <FileTablePicker projectId={project.id} files={files} value={ref} onChange={setRef} />
      {cols.data && (
        <div className="flex flex-wrap gap-3" role="group" aria-label="Entity columns">
          {names.map((n) => (
            <Checkbox key={n} label={n} checked={valid.includes(n)}
              onChange={(on) => setChosen(on ? [...valid, n].slice(0, 6) : valid.filter((x) => x !== n))} />
          ))}
        </div>
      )}
    </div>
  );
}

function ScheduleSource({ project, onSpec }: { project: Project; onSpec: SpecSink }) {
  const models = useBackendApi(() => endpoints.listScheduleModels(project.id), [project.id]);
  const [modelId, setModelId] = useState('');
  const list = models.data ?? [];
  const id = list.some((m) => m.id === modelId) ? modelId : (list[0]?.id ?? '');
  useReportSpec(id ? { source: 'schedule', model_id: id } : null, onSpec);
  if (models.error) return <ErrorState compact title="Could not list scheduling models" code={models.error.code} message={models.error.message} status={models.errorStatus} onRetry={models.refetch} />;
  if (models.loading && !models.data) return <Spinner label="Loading scheduling models…" />;
  if (list.length === 0) return <p className="text-xs text-fg-muted">This project has no scheduling models. Create one in Scheduling Lab.</p>;
  return (
    <div className="w-72">
      <Select
        label="Scheduling model"
        value={id}
        onChange={setModelId}
        options={list.map((m) => ({ value: m.id, label: `${m.name} (${m.employees} employees, ${m.shifts} shifts)` }))}
      />
    </div>
  );
}

/** Source selection and the Build action. Calls onBuilt with the new graph_build result id. */
export function SourcePanel({ project, files, onBuilt }: { project: Project; files: ProjectFile[]; onBuilt: (resultId: string) => void }) {
  const ready = useBackendStatus().state === 'ready';
  const [tab, setTab] = useState<SourceTab>(() =>
    files.length === 0 ? 'schedule' : files.some((f) => WORKBOOK_EXT.has(f.extension.replace(/^\./, '').toLowerCase())) ? 'workbook' : 'table',
  );
  const [specKey, setSpecKey] = useState('');
  const job = useJobRun();
  const onSpec = useCallback((key: string) => setSpecKey(key), []);
  const build = async () => {
    if (!specKey) return;
    const spec = JSON.parse(specKey) as GraphSourceSpec;
    const done = await job.run(() => graphApi.build(project.id, { spec }));
    const rid = (done?.result as { result_id?: string } | null | undefined)?.result_id;
    if (rid) onBuilt(rid);
  };
  return (
    <Panel title="Build a graph" subtitle="Every node and edge links back to its source: a cell and formula, a data row, or a model element.">
      <div className="flex flex-col gap-3">
        <Tabs items={TABS} value={tab} onChange={setTab} label="Graph source">
          <div className="pt-3">
            {tab === 'workbook' && <WorkbookSource project={project} files={files} onSpec={onSpec} />}
            {tab === 'table' && <TableSource project={project} files={files} onSpec={onSpec} />}
            {tab === 'process' && <ProcessSource project={project} files={files} onSpec={onSpec} />}
            {tab === 'entities' && <EntitySource project={project} files={files} onSpec={onSpec} />}
            {tab === 'schedule' && <ScheduleSource project={project} onSpec={onSpec} />}
          </div>
        </Tabs>
        <div className="flex items-center gap-3">
          <Button variant="primary" icon={<Play size={14} aria-hidden="true" />} onClick={() => void build()} disabled={!ready || !specKey || job.running}>
            Build graph
          </Button>
          <JobLine job={job} label="Building graph" testId="build-progress" />
        </div>
        {job.error && <ErrorState compact title="Could not build the graph" code={job.error.code} message={job.error.message} status={job.error.status} />}
      </div>
    </Panel>
  );
}
