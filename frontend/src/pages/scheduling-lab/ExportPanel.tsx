/**
 * Export a schedule result to Excel. Always a new file: either a standalone workbook, or a copy of
 * the workbook the model was imported from with the schedule written into its grid. Losses that a
 * save would cause are shown first and must be accepted explicitly.
 */
import { Download, FileSpreadsheet } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { saveScheduleExport } from '@/api/bridge';
import { endpoints } from '@/api/endpoints';
import type { ScheduleExportRecord, ScheduleExportRequest } from '@/api/scheduleExportTypes';
import type { ImportProvenance } from '@/api/scheduleImportTypes';
import type { ScheduleRun } from '@/api/schedulingTypes';
import type { Job } from '@/api/types';
import { Badge, Button, ErrorState, Select } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { formatDateTime } from '@/lib/format';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

const KEY = 'export';
const TITLES: JobTitles = {
  lost: 'Lost track of the export',
  failed: 'Export failed',
  startFailed: 'Could not start the export',
  cancelFailed: 'Cancel request failed',
};

export function exportIdFromJob(job: Job): string | null {
  const r = job.result as { export_id?: unknown } | null | undefined;
  return r && typeof r.export_id === 'string' ? r.export_id : null;
}

function RecordView({ projectId, rec, onAccept }: { projectId: string; rec: ScheduleExportRecord; onAccept?: () => void }) {
  const [saved, setSaved] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const losses = (rec.preservation?.checks ?? []).filter((c) => (c.status === 'lost' || c.status === 'changed') && c.feature !== 'Calculation chain' && c.feature !== 'Recalculate on open');
  const save = async () => {
    setSaveError(null);
    const r = await saveScheduleExport(projectId, rec.export_id);
    if (!r.ok) return setSaveError(r.error.message);
    setSaved(r.data.saved ? `Saved as ${r.data.file_name}` : 'Not saved (cancelled)');
  };
  const p = rec.plan;
  return (
    <div className="flex flex-col gap-2 rounded-md border border-line p-3 text-xs" data-testid="export-record">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={rec.status === 'written' ? 'success' : 'warning'}>{rec.status === 'written' ? 'written' : 'blocked: not written'}</Badge>
        <span className="font-mono">{rec.export_id}</span>
        <span className="text-fg-muted">{rec.mode === 'new_workbook' ? 'new workbook' : 'copy of the imported workbook'} · {rec.result} · {formatDateTime(rec.created_at)}</span>
      </div>
      <p className="text-fg">{rec.summary}</p>
      {p && (
        <ul className="list-disc pl-5 text-fg-muted" aria-label="Write-back plan">
          <li>Sheet {p.sheet} ({p.sheet_state}) {p.range}: {p.cells_to_change} cell(s) to change of {p.target_cells}; {p.formula_cells_skipped} formula cell(s) never overwritten; {p.absence_cells_kept} absence and {p.ignored_cells_kept} ignored cell(s) kept.</li>
          <li>Codes written: {Object.entries(p.shift_codes).map(([s, c]) => `${s} → ${c}`).join(', ') || 'none'}; removed shifts become {p.off_code ? `“${p.off_code}”` : 'empty cells'}.</li>
          {p.unwritable_cells > 0 && <li className="text-warning">{p.unwritable_cells} assignment(s) cannot be written: {p.unwritable_reasons.join('; ')}</li>}
          {p.employees_without_result.length > 0 && <li>{p.employees_without_result.length} workbook person(s) are not in this result; their cells are unchanged.</li>}
          {p.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {losses.length > 0 && (
        <div aria-label="Measured losses">
          <p className="font-semibold text-danger">A save with the Excel library loses or changes:</p>
          <ul className="list-disc pl-5 text-danger">{losses.map((c) => <li key={c.feature}>{c.feature}: {c.before} → {c.after}</li>)}</ul>
        </div>
      )}
      {rec.preservation && (rec.preservation.formulas_changed > 0 || rec.preservation.values_changed > 0 || rec.preservation.empty_text_cells_dropped > 0 || rec.preservation.dropped_part_count > 0) && (
        <p className="text-danger">{rec.preservation.formulas_changed} formula(s) and {rec.preservation.values_changed} value(s) change, {rec.preservation.empty_text_cells_dropped} empty-text cell(s) are dropped, {rec.preservation.dropped_part_count} package part kind(s) are reduced.</p>
      )}
      {rec.validation && <p className={rec.validation.ok ? 'text-success' : 'text-danger'}>Reopened and checked {rec.validation.cells_checked} cell(s): {rec.validation.mismatches} mismatch(es). Read back independently by the importer: {rec.validation.independent_cells_checked} cell(s), {rec.validation.independent_mismatches} mismatch(es).{rec.original_unchanged ? ' The original workbook is unchanged.' : ''}</p>}
      {rec.warnings.length > 0 && <ul className="list-disc pl-5 text-warning">{rec.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      <div className="flex flex-wrap gap-2">
        {rec.status === 'written' && <Button size="sm" variant="primary" icon={<Download size={13} aria-hidden="true" />} onClick={() => void save()}>Save as…</Button>}
        {rec.status === 'blocked' && onAccept && <Button size="sm" variant="danger" onClick={onAccept}>Write the copy anyway (accept the losses above)</Button>}
      </div>
      {saved && <p className="text-fg-muted">{saved}</p>}
      {saveError && <p role="alert" className="text-danger">{saveError}</p>}
    </div>
  );
}

export function ExportPanel({ projectId, run, model }: {
  projectId: string;
  run: ScheduleRun;
  model: { id: string; source: ImportProvenance | null | undefined } | null;
}) {
  const ready = useBackendStatus().state === 'ready';
  const [resultKey, setResultKey] = useState('baseline');
  const [shownId, setShownId] = useState<string | null>(null);
  const request = useRef<ScheduleExportRequest | null>(null);
  const exports = useBackendApi(() => endpoints.listScheduleExports(projectId, run.id), [projectId, run.id]);
  const refetch = exports.refetch;
  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    setShownId(exportIdFromJob(job));
    refetch();
  }, [refetch]);
  const startJob = useCallback(() => endpoints.startScheduleExport(projectId, request.current!), [projectId]);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const state = jobs.get(KEY);
  const busy = isKeyedJobActive(state);
  const start = (body: Omit<ScheduleExportRequest, 'run_id' | 'result'>) => {
    request.current = { run_id: run.id, result: resultKey, ...body };
    void jobs.start(KEY);
  };
  const canWriteBack = !!model?.source?.geometry && model.source.layout !== 'long_list';
  const list = exports.data ?? [];
  const shown = list.find((e) => e.export_id === shownId) ?? list[0] ?? null;

  return (
    <section aria-label="Export to Excel" className="mt-3 flex flex-col gap-2 border-t border-line pt-3">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-fg"><FileSpreadsheet size={14} aria-hidden="true" /> Export to Excel</h3>
      <p className="text-[11px] text-fg-subtle">Always a new file in the project&apos;s export folder; your workbooks are never overwritten. A copy of an imported workbook is checked before writing: if a save would lose anything, the copy is not written until you accept the listed losses.</p>
      <div className="flex flex-wrap items-end gap-2">
        <div className="w-56">
          <Select label="Result" value={resultKey} onChange={setResultKey}
            options={[{ value: 'baseline', label: 'Baseline' }, ...run.scenarios.map((s) => ({ value: s.scenario_id, label: `Scenario: ${s.name}` }))]} />
        </div>
        {busy ? (
          <AnalyzeProgress name="export" state={state!} onCancel={() => void jobs.cancel(KEY)} testId="export-progress" />
        ) : (
          <>
            <Button variant="secondary" disabled={!ready} onClick={() => start({ mode: 'new_workbook' })}>New workbook</Button>
            {canWriteBack && (
              <Button variant="secondary" disabled={!ready} onClick={() => start({ mode: 'write_back', model_id: model!.id })}>
                Copy of {model!.source!.file_name}
              </Button>
            )}
          </>
        )}
      </div>
      {model?.source && !canWriteBack && <p className="text-[11px] text-fg-muted">Writing into a copy of {model.source.file_name} needs a model imported with this version (grid layouts only). Import the workbook again to enable it.</p>}
      {!model?.source && <p className="text-[11px] text-fg-muted">Open a model imported from Excel to also write the schedule into a copy of that workbook.</p>}
      {state?.error && !busy && <ErrorState compact title={state.error.title} code={state.error.code} message={state.error.message} status={state.error.status} />}
      {shown && (
        <RecordView key={shown.export_id} projectId={projectId} rec={shown}
          onAccept={shown.status === 'blocked' && shown.mode === 'write_back' && shown.model_id ? () => {
            request.current = { run_id: run.id, result: shown.result, mode: 'write_back', model_id: shown.model_id, accept_losses: true, blocked_export_id: shown.export_id };
            void jobs.start(KEY);
          } : undefined} />
      )}
      {list.length > 1 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-fg-muted">Earlier exports of this run ({list.length - 1})</summary>
          <ul className="mt-1 flex flex-col gap-1">
            {list.filter((e) => e !== shown).map((e) => (
              <li key={e.export_id}><button type="button" className="text-left underline" onClick={() => setShownId(e.export_id)}>{e.export_id} · {e.mode === 'new_workbook' ? 'new workbook' : 'copy'} · {e.status}</button></li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
