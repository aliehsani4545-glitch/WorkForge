/**
 * One export flow for every module: Export → mode (full report / current view) → format → background job with
 * progress and cancel → native Save dialog in the main process → confirmation.
 *
 * The renderer never handles the file: the backend writes it into the project's export folder and the desktop main
 * process saves a copy where the user chooses (files.saveAnalysisExport). "Current view" sends the declarative view
 * the screen uses for its own rows (see lib/exportView.ts), so the file holds exactly what is on screen.
 */
import { Download, FileDown } from 'lucide-react';
import { useCallback, useId, useRef, useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { exportApi } from '@/api/exportApi';
import type { AnalysisExportRecord, ExportFormat, ExportMode, ExportModule, ExportSource, ExportView } from '@/api/exportTypes';
import type { Job } from '@/api/types';
import { Badge, Button, Dialog, ErrorState } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

export const EXPORT_FORMATS: ReadonlyArray<{ format: ExportFormat; label: string; hint: string; chart: boolean }> = [
  { format: 'pdf', label: 'PDF report', hint: 'Contents, page numbers, charts and warnings; very long tables are capped (other formats hold every row).', chart: false },
  { format: 'xlsx', label: 'Excel (XLSX)', hint: 'One sheet per table with typed columns, a report sheet and a column dictionary.', chart: false },
  { format: 'csv', label: 'CSV (ZIP)', hint: 'UTF-8 CSV files with metadata.json and README.txt (status, warnings, filters).', chart: false },
  { format: 'json', label: 'JSON', hint: 'The complete engine result, exact values, plus the report structure.', chart: false },
  { format: 'html', label: 'HTML', hint: 'A self-contained page with charts; opens in any browser, offline.', chart: false },
  { format: 'png', label: 'PNG charts', hint: 'Charts as images (several charts are zipped).', chart: true },
  { format: 'svg', label: 'SVG charts', hint: 'Charts as vector images (several charts are zipped).', chart: true },
];

const KEY = 'analysis-export';
const TITLES: JobTitles = {
  lost: 'Lost track of the export',
  failed: 'Export failed',
  startFailed: 'Could not start the export',
  cancelFailed: 'Cancel request failed',
};

export interface ExportButtonProps {
  projectId: string;
  module: ExportModule;
  /** What to export; null disables the button (nothing stored yet). */
  source: ExportSource | null;
  /** The current on-screen view of the main table; omit when the page has no filterable table. */
  getView?: () => ExportView | null;
  label?: string;
  disabledReason?: string;
}

type Outcome =
  | { kind: 'saved'; record: AnalysisExportRecord; fileName: string }
  | { kind: 'not_saved'; record: AnalysisExportRecord }
  | { kind: 'save_failed'; record: AnalysisExportRecord; message: string };

function exportIdOf(job: Job): string | null {
  const r = job.result as { export_id?: unknown } | null | undefined;
  return r && typeof r.export_id === 'string' ? r.export_id : null;
}

function RadioRow<T extends string>({ name, value, current, onChange, label, hint, disabled }: {
  name: string; value: T; current: T; onChange: (v: T) => void; label: string; hint: string; disabled?: boolean;
}) {
  const id = useId();
  return (
    <label htmlFor={id} className={`flex cursor-pointer gap-2 rounded-md border px-2.5 py-2 text-xs ${current === value ? 'border-accent bg-surface-2' : 'border-line'} ${disabled ? 'opacity-50' : ''}`}>
      <input id={id} type="radio" name={name} value={value} checked={current === value} disabled={disabled} onChange={() => onChange(value)} className="mt-0.5" />
      <span className="flex flex-col">
        <span className="font-medium text-fg">{label}</span>
        <span className="text-fg-muted">{hint}</span>
      </span>
    </label>
  );
}

function Confirmation({ outcome, onSaveAgain }: { outcome: Outcome; onSaveAgain: () => void }) {
  const rec = outcome.record;
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="export-confirmation">
      {outcome.kind === 'saved' && <p className="text-success" role="status">Saved as <strong>{outcome.fileName}</strong>.</p>}
      {outcome.kind === 'not_saved' && <p className="text-fg-muted" role="status">The export was made but not saved (the Save dialog was cancelled).</p>}
      {outcome.kind === 'save_failed' && <p className="text-danger" role="alert">Could not save the file: {outcome.message}</p>}
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="neutral">{rec.format.toUpperCase()}</Badge>
        <Badge tone={rec.mode === 'view' ? 'warning' : 'neutral'}>{rec.mode === 'view' ? 'Current view (filtered)' : 'Full report'}</Badge>
        {rec.analysis_complete ? <Badge tone="success">analysis complete</Badge> : <Badge tone="danger">INCOMPLETE analysis (labelled in the file)</Badge>}
        <span className="font-mono text-fg-muted">{rec.id}</span>
      </div>
      {rec.mode === 'view' && rec.rows_exported !== null && rec.rows_total !== null && (
        <p className="text-fg-muted">{rec.rows_exported.toLocaleString()} of {rec.rows_total.toLocaleString()} rows.</p>
      )}
      <p className="text-fg-muted">{rec.source_label} · {(rec.size_bytes / 1024).toFixed(1)} KiB · {rec.warnings} warning(s) kept in the file. Recorded in this project&apos;s export history.</p>
      {rec.notes.length > 0 && (
        <ul className="list-disc pl-5 text-warning" aria-label="Rendering notes">{rec.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      )}
      {outcome.kind !== 'saved' && (
        <div><Button size="sm" variant="secondary" icon={<Download size={13} aria-hidden="true" />} onClick={onSaveAgain}>Save as…</Button></div>
      )}
    </div>
  );
}

export function ExportButton({ projectId, module, source, getView, label = 'Export', disabledReason }: ExportButtonProps) {
  const ready = useBackendStatus().state === 'ready';
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<ExportMode>('full');
  const [format, setFormat] = useState<ExportFormat>('pdf');
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [viewError, setViewError] = useState<string | null>(null);
  const request = useRef<{ view: ExportView | null } | null>(null);

  const finishWithSave = useCallback(async (record: AnalysisExportRecord) => {
    const saved = await exportApi.save(projectId, record.id);
    if (!saved.ok) setOutcome({ kind: 'save_failed', record, message: saved.error.message });
    else if (saved.data.saved) setOutcome({ kind: 'saved', record, fileName: saved.data.file_name ?? record.suggested_file_name });
    else setOutcome({ kind: 'not_saved', record });
  }, [projectId]);

  const onFinished = useCallback((_k: string, job: Job) => {
    if (job.status !== 'succeeded') return;
    const id = exportIdOf(job);
    if (!id) return;
    void exportApi.get(projectId, id).then((r) => {
      if (r.ok) void finishWithSave(r.data);
      else setViewError(`The export ${id} was made but could not be read back: ${r.error.message}`);
    });
  }, [projectId, finishWithSave]);

  const startJob = useCallback(() => exportApi.start(projectId, {
    module, source: source!, mode, format, view: mode === 'view' ? request.current?.view ?? null : null,
  }), [projectId, module, source, mode, format]);
  const jobs = useKeyedJobs(startJob, onFinished, TITLES);
  const state = jobs.get(KEY);
  const busy = isKeyedJobActive(state);

  const begin = () => {
    setOutcome(null);
    setViewError(null);
    let view: ExportView | null = null;
    if (mode === 'view') {
      view = getView ? getView() : null;
      if (!view) {
        setViewError('This page has no current view to export; choose Full report.');
        return;
      }
    }
    request.current = { view };
    jobs.clear(KEY);
    void jobs.start(KEY);
  };

  const chooseMode = (m: ExportMode) => {
    setMode(m);
    if (m === 'view' && EXPORT_FORMATS.find((f) => f.format === format)?.chart) setFormat('pdf');
  };

  const disabled = !ready || source === null;
  return (
    <>
      <Button size="sm" variant="secondary" icon={<FileDown size={13} aria-hidden="true" />} disabled={disabled}
        title={source === null ? (disabledReason ?? 'Nothing to export yet') : undefined}
        onClick={() => { setOpen(true); setOutcome(null); }} data-testid={`export-button-${module}`}>
        {label}
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} dismissible={!busy} size="lg" title="Export analysis"
        description="Exports read the stored result; nothing is re-run and nothing leaves this computer.">
        <div className="flex flex-col gap-3" data-testid="export-dialog">
          <fieldset className="flex flex-col gap-1.5" disabled={busy}>
            <legend className="mb-1 text-xs font-semibold text-fg">What to export</legend>
            <RadioRow name="export-mode" value="full" current={mode} onChange={chooseMode} label="Full report"
              hint="Everything the engine produced: all tables, charts, diagnostics, limitations and parameters." />
            {getView && (
              <RadioRow name="export-mode" value="view" current={mode} onChange={chooseMode} label="Current view"
                hint="The table as filtered, sorted and selected on screen. The file says that it is filtered." />
            )}
          </fieldset>
          <fieldset className="grid gap-1.5 sm:grid-cols-2" disabled={busy}>
            <legend className="mb-1 text-xs font-semibold text-fg">Format</legend>
            {EXPORT_FORMATS.filter((f) => !(mode === 'view' && f.chart)).map((f) => (
              <RadioRow key={f.format} name="export-format" value={f.format} current={format} onChange={setFormat} label={f.label} hint={f.hint} />
            ))}
          </fieldset>
          {viewError && <p role="alert" className="text-xs text-danger">{viewError}</p>}
          <div className="flex flex-wrap items-center gap-2">
            {busy ? (
              <AnalyzeProgress name="export" state={state!} onCancel={() => void jobs.cancel(KEY)} testId="export-progress" />
            ) : (
              <Button variant="primary" icon={<FileDown size={14} aria-hidden="true" />} disabled={!ready || source === null} onClick={begin} data-testid="export-start">
                Export and save…
              </Button>
            )}
          </div>
          {state?.job?.status === 'cancelled' && !busy && <p className="text-xs text-fg-muted" role="status">Export cancelled; nothing was recorded.</p>}
          {state?.error && !busy && <ErrorState compact title={state.error.title} code={state.error.code} message={state.error.message} status={state.error.status} />}
          {outcome && <Confirmation outcome={outcome} onSaveAgain={() => void finishWithSave(outcome.record)} />}
        </div>
      </Dialog>
    </>
  );
}

/** The export button aligned to the right of a result, for pages that show one stored result at a time. */
export function ExportBar(props: ExportButtonProps) {
  return (
    <div className="flex justify-end" data-testid={`export-bar-${props.module}`}>
      <ExportButton {...props} />
    </div>
  );
}
