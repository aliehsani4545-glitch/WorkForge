/**
 * Import an existing schedule from an attached workbook. WorkForge proposes grids (read-only);
 * the user decides what every value means and confirms every uncertain item before a model is
 * created. The workbook is never changed.
 */
import { FileSpreadsheet, X } from 'lucide-react';
import { useCallback, useMemo, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { GridCandidate, ScheduleImportRecord, ScheduleImportResult } from '@/api/scheduleImportTypes';
import type { ErrorBody, Job } from '@/api/types';
import { QueryView } from '@/components/QueryView';
import { Badge, Button, Checkbox, EmptyState, ErrorState, Input, Panel, Select, cn } from '@/components/ui';
import { useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

import { type ImportDraft, includedEmptyCells, initialDraft, shiftIdFor, toRequest, unresolved } from './scheduleImportModel';

const TITLES: JobTitles = {
  lost: 'Lost track of the schedule analysis',
  failed: 'Schedule analysis failed',
  startFailed: 'Could not start the schedule analysis',
  cancelFailed: 'Cancel request failed',
};
const LAYOUT: Record<string, string> = { days_rows: 'days as rows', people_rows: 'people as rows', long_list: 'one row per day and person' };
const KIND_OPTIONS = [
  { value: '', label: 'Choose…' },
  { value: 'shift', label: 'Shift' },
  { value: 'absence', label: 'Absence' },
  { value: 'off', label: 'Day off' },
  { value: 'ignore', label: 'Ignore' },
] as const;
type ApiError = ErrorBody & { status: number };

function isWorkbook(ext: string) {
  return ['xlsx', 'xlsm'].includes(ext.replace(/^\./, '').toLowerCase());
}

function MappingEditor({ projectId, record, candidate, onCreated }: {
  projectId: string;
  record: ScheduleImportRecord;
  candidate: GridCandidate;
  onCreated: (r: ScheduleImportResult) => void;
}) {
  const ready = useBackendStatus().state === 'ready';
  const [d, setD] = useState<ImportDraft>(() => initialDraft(candidate, record.proposal.file_name));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const blockers = unresolved(candidate, d);
  const empties = includedEmptyCells(candidate, d);
  const set = (patch: Partial<ImportDraft>) => setD((x) => ({ ...x, ...patch }));
  const setValue = (value: string, patch: Partial<ImportDraft['values'][string]>) =>
    setD((x) => ({ ...x, values: { ...x.values, [value]: { ...x.values[value], ...patch } } }));
  const shiftOptions = [{ value: '', label: 'Shift…' }, ...d.shifts.map((s) => ({ value: s.id, label: s.name }))];

  const addShift = () => {
    const taken = new Set(d.shifts.map((s) => s.id));
    const id = shiftIdFor('shift', taken);
    set({ shifts: [...d.shifts, { id, name: `Shift ${d.shifts.length + 1}`, start: '', end: '', workload_weight: 1, required_qualifications: [], tags: [] }], shiftTimesConfirmed: false });
  };
  const create = async () => {
    setBusy(true);
    setError(null);
    const r = await endpoints.applyScheduleImport(projectId, record.import_id, toRequest(candidate, record.proposal.sha256, d));
    setBusy(false);
    if (!r.ok) return setError({ ...r.error, status: r.status });
    onCreated(r.data);
  };
  const confirmable = candidate.values.filter((v) => v.needs_confirmation && d.values[v.value]?.kind && !d.values[v.value]?.confirmed);

  return (
    <div className="flex flex-col gap-4">
      <section aria-label="Values">
        <div className="mb-1 flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg">What each value means</h3>
          <Button size="sm" variant="ghost" disabled={confirmable.length === 0}
            onClick={() => setD((x) => ({ ...x, values: Object.fromEntries(Object.entries(x.values).map(([k, v]) => [k, v.kind ? { ...v, confirmed: true } : v])) }))}>
            Confirm {confirmable.length} suggested meaning(s)
          </Button>
        </div>
        <table className="w-full text-xs">
          <thead className="text-left text-fg-muted"><tr><th className="py-1">Value</th><th>Cells</th><th>Suggestion</th><th>Meaning</th><th>Shift</th><th>Confirmed</th></tr></thead>
          <tbody>
            {candidate.values.map((v) => {
              const ch = d.values[v.value];
              return (
                <tr key={v.value} className="border-t border-line" data-testid="import-value-row">
                  <td className="py-1 font-mono">{v.value}</td>
                  <td className="tabular">{v.count}</td>
                  <td className="max-w-[16rem] text-fg-muted">
                    {v.kind === 'unknown' ? <Badge tone="warning">unknown</Badge> : <span>{v.kind} · {Math.round(v.confidence * 100)}%</span>}
                    <span className="block text-[11px]">{v.reason}</span>
                  </td>
                  <td className="w-32">
                    <Select hideLabel label={`Meaning of ${v.value}`} value={ch.kind ?? ''} options={KIND_OPTIONS}
                      onChange={(k) => setValue(v.value, { kind: k === '' ? null : k, confirmed: k !== '', shiftId: k === 'shift' ? ch.shiftId ?? d.shifts[0]?.id ?? null : null })} />
                  </td>
                  <td className="w-36">
                    {ch.kind === 'shift' && (
                      <Select hideLabel label={`Shift for ${v.value}`} value={ch.shiftId ?? ''} options={shiftOptions}
                        onChange={(id) => setValue(v.value, { shiftId: id || null })} />
                    )}
                  </td>
                  <td>
                    {v.needs_confirmation
                      ? <Checkbox label={<span className="sr-only">Confirm {v.value}</span>} checked={ch.confirmed} disabled={!ch.kind} onChange={(c) => setValue(v.value, { confirmed: c })} />
                      : <span className="text-fg-subtle">not needed</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <section aria-label="Shifts">
        <div className="mb-1 flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg">Shifts</h3>
          <Button size="sm" variant="ghost" onClick={addShift} disabled={d.shifts.length >= 24}>Add shift</Button>
        </div>
        <div className="flex flex-col gap-1">
          {d.shifts.map((s, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <div className="w-40"><Input label="Name" value={s.name} onChange={(e) => set({ shifts: d.shifts.map((x, j) => j === i ? { ...x, name: e.target.value } : x) })} /></div>
              <div className="w-32"><Input label="Id" value={s.id} onChange={(e) => {
                const old = s.id;
                const id = e.target.value;
                setD((x) => ({
                  ...x,
                  shifts: x.shifts.map((y, j) => j === i ? { ...y, id } : y),
                  values: Object.fromEntries(Object.entries(x.values).map(([k, v]) => [k, v.shiftId === old ? { ...v, shiftId: id } : v])),
                }));
              }} /></div>
              <div className="w-24"><Input label="Start" placeholder="HH:MM" value={s.start} onChange={(e) => set({ shifts: d.shifts.map((x, j) => j === i ? { ...x, start: e.target.value } : x), shiftTimesConfirmed: false })} /></div>
              <div className="w-24"><Input label="End" placeholder="HH:MM" value={s.end} onChange={(e) => set({ shifts: d.shifts.map((x, j) => j === i ? { ...x, end: e.target.value } : x), shiftTimesConfirmed: false })} /></div>
              <Button size="icon" variant="ghost" aria-label={`Remove shift ${s.name}`} onClick={() => set({ shifts: d.shifts.filter((_, j) => j !== i) })}><X size={13} aria-hidden="true" /></Button>
            </div>
          ))}
          {d.shifts.length === 0 && <p className="text-xs text-fg-muted">No shifts yet. Add one, then map values to it.</p>}
          <Checkbox label="I have checked the shift start and end times" checked={d.shiftTimesConfirmed} onChange={(c) => set({ shiftTimesConfirmed: c })} />
        </div>
      </section>

      <section aria-label="Assumptions" className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold text-fg">Assumptions</h3>
        {empties > 0 && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-56">
              <Select label={`${empties} empty cells mean`} value={d.emptyMeans}
                options={[{ value: 'off', label: 'Day off' }, { value: 'unknown', label: 'Unknown (no data)' }]}
                onChange={(v) => set({ emptyMeans: v, emptyConfirmed: false })} />
            </div>
            <div className="pb-1.5"><Checkbox label="Confirm" checked={d.emptyConfirmed} onChange={(c) => set({ emptyConfirmed: c })} /></div>
          </div>
        )}
        {candidate.axis.kind === 'day_numbers' && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-44"><Input label="Date of day 1" type="date" value={d.startDate} onChange={(e) => set({ startDate: e.target.value, startDateConfirmed: false })}
              hint={candidate.axis.suggested_start ? `Hint from the sheet: ${candidate.axis.suggested_start}` : 'The sheet has day numbers only'} /></div>
            <div className="pb-6"><Checkbox label="Confirm start date" checked={d.startDateConfirmed} onChange={(c) => set({ startDateConfirmed: c })} /></div>
          </div>
        )}
        {candidate.unknown_cells > 0 && (
          <p className="text-xs text-warning">{candidate.unknown_cells} formula cells have no saved result. They are imported as unknown: no shift, no absence, never a day off. Open and save the workbook in Excel to store their results.</p>
        )}
        <Checkbox label="Derive minimum/maximum staffing per shift and weekday from this schedule (labelled as derived)" checked={d.deriveDemand} onChange={(c) => set({ deriveDemand: c })} />
      </section>

      <section aria-label="Absence register" className="flex flex-col gap-2">
        <Checkbox label="Also import absences from a separate register sheet (one row per absence: person, from, to)" checked={d.register.enabled}
          onChange={(c) => set({ register: { ...d.register, enabled: c, confirmed: false } })} />
        {d.register.enabled && (
          <div className="flex flex-col gap-2 pl-5">
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-48"><Input label="Register sheet" value={d.register.sheet} onChange={(e) => set({ register: { ...d.register, sheet: e.target.value, confirmed: false } })} /></div>
              <div className="w-28"><Input label="Heading row" value={d.register.headerRow} onChange={(e) => set({ register: { ...d.register, headerRow: e.target.value, confirmed: false } })} /></div>
              <div className="w-40"><Input label="Person column" value={d.register.person} onChange={(e) => set({ register: { ...d.register, person: e.target.value, confirmed: false } })} /></div>
              <div className="w-36"><Input label="From column" value={d.register.from} onChange={(e) => set({ register: { ...d.register, from: e.target.value, confirmed: false } })} /></div>
              <div className="w-36"><Input label="To column (optional)" value={d.register.to} onChange={(e) => set({ register: { ...d.register, to: e.target.value, confirmed: false } })} /></div>
              <div className="w-36"><Input label="Kind column (optional)" value={d.register.kind} onChange={(e) => set({ register: { ...d.register, kind: e.target.value, confirmed: false } })} /></div>
              <div className="w-56"><Input label="Only these kinds (comma separated)" value={d.register.kinds} onChange={(e) => set({ register: { ...d.register, kinds: e.target.value, confirmed: false } })} /></div>
            </div>
            <p className="text-xs text-fg-muted">A row is used only when its person matches exactly one imported person and both dates are real dates. Unknown people, invalid or uncalculated dates and absences outside the period are skipped and reported, never guessed.</p>
            <Checkbox label="Confirm the absence register mapping" checked={d.register.confirmed} onChange={(c) => set({ register: { ...d.register, confirmed: c } })} />
          </div>
        )}
      </section>

      <section aria-label="People">
        <h3 className="mb-1 text-sm font-semibold text-fg">People ({Object.values(d.include).filter(Boolean).length} of {candidate.people.length} included)</h3>
        <div className="grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
          {candidate.people.map((p) => (
            <div key={p.index} className="flex items-center gap-2 text-xs">
              <Checkbox label={<span>{p.label} <span className="text-fg-subtle">· {p.filled_cells} cells{p.unknown_cells ? `, ${p.unknown_cells} unknown` : ''}{p.note ? ` · ${p.note}` : ''}</span></span>}
                checked={!!d.include[p.index]} onChange={(c) => set({ include: { ...d.include, [p.index]: c } })} />
            </div>
          ))}
        </div>
      </section>

      <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3">
        <div className="w-72"><Input label="Model name" value={d.modelName} maxLength={200} onChange={(e) => set({ modelName: e.target.value })} /></div>
        <Button variant="primary" onClick={() => void create()} loading={busy} disabled={!ready || blockers.length > 0}>Create model</Button>
      </div>
      {blockers.length > 0 && (
        <ul aria-label="Still to resolve" className="list-disc pl-5 text-xs text-fg-muted">
          {blockers.map((b) => <li key={b}>{b}</li>)}
        </ul>
      )}
      {error && <ErrorState compact title="The import was refused" code={error.code} message={error.message} status={error.status} />}
    </div>
  );
}

export function ImportPanel({ projectId, onClose, onImported }: {
  projectId: string;
  onClose: () => void;
  onImported: (modelId: string) => void;
}) {
  const ready = useBackendStatus().state === 'ready';
  const files = useBackendApi(() => endpoints.listProjectFiles(projectId), [projectId]);
  const [fileId, setFileId] = useState<string>('');
  const [nonce, setNonce] = useState(0);
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [result, setResult] = useState<ScheduleImportResult | null>(null);
  const record = useBackendApi(() => endpoints.getScheduleImport(projectId, fileId), [projectId, fileId, nonce], { enabled: fileId !== '' });
  const startJob = useCallback((id: string) => endpoints.startScheduleImport(projectId, id), [projectId]);
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status === 'succeeded') {
      setCandidateId(null);
      setNonce((n) => n + 1);
    }
  }, []);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const workbooks = useMemo(() => (files.data ?? []).filter((f) => isWorkbook(f.extension)), [files.data]);
  const jobState = fileId ? jobs.get(fileId) : undefined;
  const rec = record.data && record.data.file_id === fileId ? record.data : null;
  const candidate = rec?.proposal.candidates.find((c) => c.candidate_id === (candidateId ?? rec.proposal.candidates[0]?.candidate_id)) ?? null;

  return (
    <Panel title="Import a schedule from Excel" subtitle="Read-only: the workbook is never changed and macros are never run"
      actions={<Button size="icon" variant="ghost" aria-label="Close import" onClick={onClose}><X size={14} aria-hidden="true" /></Button>}>
      <div className="flex flex-col gap-3">
        <QueryView state={files} resource="files" compact isEmpty={() => workbooks.length === 0}
          empty={<EmptyState icon={FileSpreadsheet} title="No workbooks attached" description="Attach an .xlsx or .xlsm file to this project in File Explorer first." />}>
          {() => (
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-80">
                <Select label="Workbook" value={fileId} onChange={(v) => { setFileId(v); setCandidateId(null); setResult(null); }}
                  options={[{ value: '', label: 'Choose a workbook…' }, ...workbooks.map((f) => ({ value: f.id, label: f.name }))]} />
              </div>
              {jobState && jobs.isActive(fileId) ? (
                <AnalyzeProgress name="workbook" state={jobState} onCancel={() => void jobs.cancel(fileId)} testId="import-progress" />
              ) : (
                <Button variant="secondary" disabled={!ready || !fileId} onClick={() => void jobs.start(fileId)}>
                  {rec ? 'Analyse again' : 'Find schedules'}
                </Button>
              )}
            </div>
          )}
        </QueryView>
        {jobState?.error && <ErrorState compact title={jobState.error.title} code={jobState.error.code} message={jobState.error.message} status={jobState.error.status} />}

        {result ? (
          <div className="flex flex-col gap-2 rounded-md border border-line p-3 text-xs" data-testid="import-result">
            <p className="text-sm font-semibold text-fg">Model created</p>
            <p>{result.report.employees} people · {result.report.days} days ({result.report.source_days} in the source) · {result.report.assignments} shifts · {result.report.absence_days} absence days · {result.report.unknown_cells} unknown cells · {result.report.demand_rows} derived demand rows</p>
            <p className={result.report.original_unchanged ? 'text-success' : 'text-danger'}>
              {result.report.original_unchanged ? 'The workbook is unchanged (SHA-256 verified).' : 'The workbook hash changed during the import.'}
            </p>
            <ul className="list-disc pl-5 text-fg-muted">{result.report.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            <div><Button size="sm" variant="primary" onClick={() => onImported(result.model_id)}>Open the model</Button></div>
          </div>
        ) : rec && (
          rec.proposal.candidates.length === 0 ? (
            <p className="text-xs text-fg-muted">{rec.proposal.warnings.join(' ')}</p>
          ) : (
            <>
              <section aria-label="Candidates">
                <h3 className="mb-1 text-sm font-semibold text-fg">Schedules found ({rec.proposal.candidates.length})</h3>
                <ul className="flex flex-col gap-1">
                  {rec.proposal.candidates.map((c) => (
                    <li key={c.candidate_id}>
                      <button type="button" onClick={() => setCandidateId(c.candidate_id)} aria-current={c === candidate ? 'true' : undefined}
                        className={cn('w-full rounded-md border px-2 py-1.5 text-left text-xs', c === candidate ? 'border-accent bg-accent-soft' : 'border-line hover:bg-surface-2')}>
                        <span className="font-medium text-fg">{c.sheet}</span> <span className="font-mono">{c.range}</span>
                        {c.sheet_state !== 'visible' && <Badge tone="neutral" className="ml-1">{c.sheet_state}</Badge>}
                        <span className="block text-fg-muted">{LAYOUT[c.layout]} · {c.people.length} people · {c.axis.source_days} days · {c.values.length} values · confidence {Math.round(c.confidence * 100)}%</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
              {candidate && (
                <>
                  <div className="text-xs">
                    <ul className="list-disc pl-5 text-fg">{candidate.evidence.map((e) => <li key={e}>{e}</li>)}</ul>
                    {candidate.uncertainties.length > 0 && <ul className="mt-1 list-disc pl-5 text-warning">{candidate.uncertainties.map((u) => <li key={u}>{u}</li>)}</ul>}
                  </div>
                  <MappingEditor key={`${rec.import_id}:${candidate.candidate_id}`} projectId={projectId} record={rec} candidate={candidate}
                    onCreated={(r) => { setResult(r); setNonce((n) => n + 1); }} />
                </>
              )}
            </>
          )
        )}
        {fileId && record.error && record.errorStatus !== 404 && <ErrorState compact title="Could not load the proposal" code={record.error.code} message={record.error.message} status={record.errorStatus} />}
      </div>
    </Panel>
  );
}
