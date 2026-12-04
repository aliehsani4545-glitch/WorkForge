import { Eye, Plus, Send, Trash2 } from 'lucide-react';
import { useState } from 'react';

import type { ApiResult } from '@shared/contracts/bridge';

import { useBackendApi, useBackendStatus } from '@/api/backendStatus';
import { caseApi } from '@/api/caseApi';
import { endpoints } from '@/api/endpoints';
import { optimizationApi } from '@/api/optimizationApi';
import { resultsApi } from '@/api/resultsApi';
import {
  REVIEW_EXPORT_BOUNDS,
  type ExportFormat,
  type ExportMode,
  type InspectionRecord,
  type ProjectFile,
  type ReviewExportPreview,
  type ReviewExportRequest,
} from '@/api/types';
import { Button, Checkbox, EmptyState, ErrorState, Input, LoadingState, Panel, Select, Textarea } from '@/components/ui';
import { isKeyedJobActive } from '@/hooks/useKeyedJobs';
import { formatBytes } from '@/lib/format';

import { EXPORT_KEY, useReviewCenter } from './ReviewCenterProjectView';
import { DATA_MODES, EXPORT_FORMATS, EXPORT_MODES, splitList } from './reviewModel';
import { JobProgress, SectionHeading, StringList, type ApiError } from './shared';

interface FormState {
  fileIds: string[];
  mode: ExportMode;
  sheets: string[];
  tables: string[];
  maxRows: string;
  anonymize: string;
  questions: string[];
  format: ExportFormat;
  scheduleModelIds: string[];
  resultIds: string[];
  caseId: string;
  optimizationModelIds: string[];
}

/** Modes in which optimization models cannot be included (set members can hold names; not pseudonymised). */
const NO_MODEL_MODES: readonly ExportMode[] = ['anonymized', 'findings_only'];

const INITIAL: FormState = { fileIds: [], mode: 'metadata_only', sheets: [], tables: [], maxRows: '200', anonymize: '', questions: [], format: 'zip', scheduleModelIds: [], resultIds: [], caseId: '', optimizationModelIds: [] };

function toggle(list: string[], value: string, on: boolean): string[] {
  return on ? (list.includes(value) ? list : [...list, value]) : list.filter((v) => v !== value);
}

function buildRequest(f: FormState): ReviewExportRequest {
  return {
    mode: f.mode,
    format: f.format,
    project_file_ids: f.fileIds,
    include_sheets: f.mode === 'selected_worksheets' ? f.sheets : [],
    include_tables: f.mode === 'selected_tables' ? f.tables : [],
    max_rows_per_table: Number(f.maxRows),
    anonymize_columns: f.mode === 'anonymized' ? splitList(f.anonymize) : [],
    questions: f.questions.map((q) => q.trim()).filter(Boolean),
    ...(f.scheduleModelIds.length > 0 ? { schedule_model_ids: f.scheduleModelIds } : {}),
    ...(f.resultIds.length > 0 ? { result_ids: f.resultIds } : {}),
    ...(f.caseId ? { case_id: f.caseId } : {}),
    ...(f.optimizationModelIds.length > 0 && !NO_MODEL_MODES.includes(f.mode) ? { optimization_model_ids: f.optimizationModelIds } : {}),
    user_confirmed_contents: false,
  };
}

function maxRowsError(text: string): string | null {
  const n = Number(text);
  const { min, max } = REVIEW_EXPORT_BOUNDS.max_rows_per_table;
  if (text.trim() === '' || !Number.isInteger(n) || n < min || n > max) return `Whole number from ${min} to ${max.toLocaleString()}`;
  return null;
}

/** Inspections of the selected files, used to offer worksheet and table choices. */
async function loadInspections(projectId: string, fileIds: readonly string[]): Promise<ApiResult<InspectionRecord[]>> {
  const results = await Promise.all(fileIds.map((id) => endpoints.getInspection(projectId, id)));
  const failed = results.find((r) => !r.ok);
  if (failed && !failed.ok) return failed;
  return { ok: true, status: 200, data: results.flatMap((r) => (r.ok ? [r.data] : [])) };
}

function SelectionChoices({ projectId, form, files, onToggle }: {
  projectId: string;
  form: FormState;
  files: readonly ProjectFile[];
  onToggle: (kind: 'sheets' | 'tables', value: string, on: boolean) => void;
}) {
  const wanted = form.mode === 'selected_worksheets' || form.mode === 'selected_tables';
  const key = form.fileIds.join(',');
  const insp = useBackendApi(() => loadInspections(projectId, form.fileIds), [projectId, key], { enabled: wanted && form.fileIds.length > 0 });
  if (!wanted) return null;
  const isSheets = form.mode === 'selected_worksheets';
  const title = isSheets ? 'Worksheets to include' : 'Tables to include';
  if (form.fileIds.length === 0) return <p className="text-xs text-fg-subtle">{title}: select files first.</p>;
  if (insp.error) return <ErrorState compact title="Could not load file inspections" code={insp.error.code} message={insp.error.message} status={insp.errorStatus} onRetry={insp.refetch} />;
  if (!insp.data) return <LoadingState label="Loading worksheets and tables…" />;
  const name = (fid: string) => files.find((f) => f.id === fid)?.name ?? fid;
  const options: Array<{ value: string; label: string }> = [];
  for (const rec of insp.data) {
    if (isSheets) {
      for (const s of rec.inspection.workbook?.sheet_names ?? []) if (!options.some((o) => o.value === s)) options.push({ value: s, label: s });
    } else {
      for (const t of rec.inspection.tables) options.push({ value: t.table_id, label: `${t.table_id} (${name(rec.file_id)})` });
    }
  }
  const selected = isSheets ? form.sheets : form.tables;
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="mb-1 text-xs font-medium text-fg-muted">{title} (required)</legend>
      {options.length === 0 ? (
        <p className="text-xs text-fg-subtle">{isSheets ? 'The selected files have no worksheets.' : 'The selected files have no tables.'}</p>
      ) : (
        options.map((o) => (
          <Checkbox key={o.value + o.label} label={o.label} checked={selected.includes(o.value)} onChange={(on) => onToggle(isSheets ? 'sheets' : 'tables', o.value, on)} />
        ))
      )}
    </fieldset>
  );
}

function QuestionsEditor({ questions, onChange }: { questions: string[]; onChange: (q: string[]) => void }) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-xs font-medium text-fg-muted">Questions for the reviewer (optional)</legend>
      {questions.length === 0 && <p className="text-xs text-fg-subtle">No questions. The reviewer follows the standard instructions.</p>}
      {questions.map((q, i) => (
        <div key={i} className="flex items-start gap-2">
          <div className="flex-1">
            <Textarea label={`Question ${i + 1}`} rows={2} value={q} onChange={(e) => onChange(questions.map((x, j) => (j === i ? e.target.value : x)))} />
          </div>
          <Button size="icon" variant="ghost" aria-label={`Remove question ${i + 1}`} onClick={() => onChange(questions.filter((_, j) => j !== i))} className="mt-5">
            <Trash2 size={14} aria-hidden="true" />
          </Button>
        </div>
      ))}
      <div>
        <Button
          size="sm"
          variant="secondary"
          icon={<Plus size={13} aria-hidden="true" />}
          onClick={() => onChange([...questions, ''])}
          disabled={questions.length >= REVIEW_EXPORT_BOUNDS.questions.max}
        >
          Add question
        </Button>
      </div>
    </fieldset>
  );
}

function PreviewPanel({ preview }: { preview: ReviewExportPreview }) {
  return (
    <div className="flex flex-col gap-3" data-testid="export-preview">
      <div role="note" aria-label="Privacy notice" className="rounded-md border-2 border-warning bg-warning-soft p-3">
        <p className="mb-1 text-xs font-semibold tracking-wide text-warning uppercase">Privacy notice - read before exporting</p>
        <p className="text-[13px] whitespace-pre-wrap text-fg" data-testid="privacy-notice">
          {preview.privacy_notice}
        </p>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="flex flex-col gap-1">
          <SectionHeading>Included</SectionHeading>
          <StringList items={preview.included} />
        </div>
        <div className="flex flex-col gap-1">
          <SectionHeading>Excluded</SectionHeading>
          <StringList items={preview.excluded} />
        </div>
      </div>
      <p className="text-xs text-fg-muted">Estimated size: {formatBytes(preview.estimated_size_bytes)}</p>
    </div>
  );
}

export function ExportForm({ files }: { files: readonly ProjectFile[] }) {
  const ctx = useReviewCenter();
  const ready = useBackendStatus().state === 'ready';
  const [form, setForm] = useState<FormState>(INITIAL);
  const [preview, setPreview] = useState<{ preview: ReviewExportPreview; request: ReviewExportRequest } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<ApiError | null>(null);

  const models = useBackendApi(() => endpoints.listScheduleModels(ctx.project.id), [ctx.project.id]);
  const results = useBackendApi(() => resultsApi.list(ctx.project.id, { limit: 50 }), [ctx.project.id]);
  const cases = useBackendApi(() => caseApi.list(ctx.project.id), [ctx.project.id]);
  const optModels = useBackendApi(() => optimizationApi.listModels(ctx.project.id), [ctx.project.id]);
  const noModels = NO_MODEL_MODES.includes(form.mode);
  const jobState = ctx.exportJobs.get(EXPORT_KEY);
  const running = isKeyedJobActive(jobState);

  /** Every edit invalidates the preview and the confirmation: the user must confirm what is exported. */
  const edit = (patch: Partial<FormState>) => {
    setForm((f) => ({ ...f, ...patch }));
    setPreview(null);
    setConfirmed(false);
    setPreviewError(null);
  };

  const rowsErr = DATA_MODES.has(form.mode) ? maxRowsError(form.maxRows) : null;
  const selectionMissing =
    (form.mode === 'selected_worksheets' && form.sheets.length === 0) || (form.mode === 'selected_tables' && form.tables.length === 0);
  const anonMissing = form.mode === 'anonymized' && form.fileIds.length > 0 && splitList(form.anonymize).length === 0;
  const canPreview = ready && !rowsErr && !selectionMissing && !anonMissing && !previewing && !running;

  const doPreview = async () => {
    const request = buildRequest({ ...form, maxRows: DATA_MODES.has(form.mode) ? form.maxRows : '200' });
    setPreviewing(true);
    setPreviewError(null);
    const r = await endpoints.previewReviewExport(ctx.project.id, request);
    setPreviewing(false);
    if (r.ok) setPreview({ preview: r.data, request });
    else setPreviewError({ ...r.error, status: r.status });
  };

  const doExport = () => {
    if (!preview || !confirmed) return;
    ctx.startExport({ ...preview.request, user_confirmed_contents: true });
  };

  const modeDef = EXPORT_MODES.find((m) => m.value === form.mode)!;

  return (
    <Panel title="Export for external review" subtitle="Claude, other AI, or human - you hand over the file yourself">
      <div className="flex flex-col gap-4">
        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-xs font-medium text-fg-muted">Files to include (none are selected by default; no selection means no source files)</legend>
          {files.length === 0 ? (
            <EmptyState compact title="No files attached" description="Attach and inspect files in File Explorer to describe them in a review package." />
          ) : (
            files.map((f) => {
              const inspected = f.latest_inspection_id != null || f.status === 'inspected';
              return (
                <div key={f.id} className="flex items-center gap-2">
                  <Checkbox
                    label={f.name}
                    checked={form.fileIds.includes(f.id)}
                    disabled={!inspected}
                    onChange={(on) => edit({ fileIds: toggle(form.fileIds, f.id, on) })}
                  />
                  {!inspected && <span className="text-[11px] text-fg-subtle">Not inspected yet - inspect it in File Explorer first</span>}
                </div>
              );
            })
          )}
        </fieldset>

        {(models.data ?? []).length > 0 && (
          <fieldset className="flex flex-col gap-1">
            <legend className="mb-1 text-xs font-medium text-fg-muted">Scheduling models to include (findings of the latest run and impact analysis of each model&apos;s current version; employee names are withheld)</legend>
            {(models.data ?? []).map((m) => (
              <Checkbox key={m.id} label={`${m.name} (${m.employees} staff, v${m.version})`} checked={form.scheduleModelIds.includes(m.id)}
                onChange={(on) => edit({ scheduleModelIds: toggle(form.scheduleModelIds, m.id, on) })} />
            ))}
          </fieldset>
        )}

        {(cases.data ?? []).length > 0 && (
          <div className="max-w-md">
            <Select label="Case (pins its current version; its results are included)" value={form.caseId}
              onChange={(caseId) => edit({ caseId })}
              options={[{ value: '', label: 'No case' }, ...(cases.data ?? []).map((c) => ({ value: c.id, label: `${c.name} (v${c.latest_version})` }))]} />
          </div>
        )}

        {(results.data ?? []).length > 0 && (
          <fieldset className="flex flex-col gap-1" data-testid="export-results">
            <legend className="mb-1 text-xs font-medium text-fg-muted">Stored results to include (provenance, metrics and findings; outside the row-level modes text values and finding statements are withheld)</legend>
            {(results.data ?? []).map((r) => (
              <Checkbox key={r.id} label={`${r.title} (${r.module} · ${r.kind})`} checked={form.resultIds.includes(r.id)}
                onChange={(on) => edit({ resultIds: toggle(form.resultIds, r.id, on) })} />
            ))}
          </fieldset>
        )}

        {(optModels.data ?? []).length > 0 && (
          <fieldset className="flex flex-col gap-1" data-testid="export-optimization-models">
            <legend className="mb-1 text-xs font-medium text-fg-muted">Optimization models to include in full, so the reviewer can propose a scenario{noModels ? ' (not available in this mode: models can hold names)' : ''}</legend>
            {(optModels.data ?? []).map((m) => (
              <Checkbox key={m.id} label={`${m.name} (v${m.version})`} disabled={noModels}
                checked={!noModels && form.optimizationModelIds.includes(m.id)}
                onChange={(on) => edit({ optimizationModelIds: toggle(form.optimizationModelIds, m.id, on) })} />
            ))}
          </fieldset>
        )}

        <div className="grid gap-3 md:grid-cols-2">
          <div className="flex flex-col gap-1">
            <Select label="Mode" value={form.mode} onChange={(mode) => edit({ mode })} options={EXPORT_MODES.map((m) => ({ value: m.value, label: m.label }))} />
            <p className="text-xs text-fg-muted" data-testid="mode-explanation">
              {modeDef.explanation}
            </p>
          </div>
          <Select label="Format" value={form.format} onChange={(format) => edit({ format })} options={EXPORT_FORMATS} />
        </div>

        <SelectionChoices
          projectId={ctx.project.id}
          form={form}
          files={files}
          onToggle={(kind, value, on) => edit(kind === 'sheets' ? { sheets: toggle(form.sheets, value, on) } : { tables: toggle(form.tables, value, on) })}
        />

        <div className="grid gap-3 md:grid-cols-2">
          <Input
            label="Max rows per table"
            type="number"
            min={REVIEW_EXPORT_BOUNDS.max_rows_per_table.min}
            max={REVIEW_EXPORT_BOUNDS.max_rows_per_table.max}
            value={form.maxRows}
            disabled={!DATA_MODES.has(form.mode)}
            error={rowsErr}
            hint={DATA_MODES.has(form.mode) ? 'Rows of each table copied into the data extracts.' : 'This mode contains no data extracts.'}
            onChange={(e) => edit({ maxRows: e.target.value })}
          />
          <Input
            label="Columns to anonymise"
            placeholder="Comma-separated column names"
            value={form.anonymize}
            disabled={form.mode !== 'anonymized'}
            error={anonMissing ? 'Anonymised mode needs at least one column' : null}
            hint={form.mode === 'anonymized' ? 'Values of these columns are replaced by pseudonyms. Anonymisation does not guarantee privacy.' : 'Only available in Anonymised mode.'}
            onChange={(e) => edit({ anonymize: e.target.value })}
          />
        </div>

        <QuestionsEditor questions={form.questions} onChange={(questions) => edit({ questions })} />

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" icon={<Eye size={14} aria-hidden="true" />} onClick={() => void doPreview()} loading={previewing} disabled={!canPreview}>
            Preview contents
          </Button>
          {selectionMissing && <span className="text-xs text-fg-subtle">Choose at least one {form.mode === 'selected_worksheets' ? 'worksheet' : 'table'}.</span>}
        </div>
        {previewError && <ErrorState compact title="Could not preview the export" code={previewError.code} message={previewError.message} status={previewError.status} />}

        {preview && <PreviewPanel preview={preview.preview} />}

        <div className="flex flex-col gap-2 border-t border-line pt-3">
          <Checkbox label="I have reviewed what will be included" checked={confirmed} disabled={!preview || running} onChange={setConfirmed} />
          {!preview && <p className="text-xs text-fg-subtle">Preview the contents first. Changing any option clears the preview.</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" icon={<Send size={14} aria-hidden="true" />} onClick={doExport} disabled={!ready || !preview || !confirmed || running}>
              Export
            </Button>
            <JobProgress label="Review package export" state={jobState} onCancel={() => void ctx.exportJobs.cancel(EXPORT_KEY)} testId="export-progress" />
          </div>
        </div>
      </div>
    </Panel>
  );
}
