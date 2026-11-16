import { GitCompare, TriangleAlert } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';

import { useBackendStatus } from '@/api/backendStatus';
import { endpoints } from '@/api/endpoints';
import type { ColumnDrift, DatasetComparison, ProjectFile, TableRef } from '@/api/types';
import { Badge, Button, EmptyState, ErrorState, Input, KeyValueList, Panel, Table, type Column } from '@/components/ui';
import { isKeyedJobActive, useKeyedJobs, type JobTitles } from '@/hooks/useKeyedJobs';
import { DiagnosticsPanel } from '@/pages/file-explorer/DiagnosticsPanel';
import { AnalyzeProgress } from '@/pages/workbook-xray/WorkbookFileList';

import { FileTablePicker } from './FileTablePicker';
import { FindingsTable } from './FindingsTable';
import { DRIFT_CAVEAT, comparisonFromJob, fmtNum } from './qualityModel';

const KEY = 'compare';
const TITLES: JobTitles = {
  lost: 'Lost track of the comparison job',
  failed: 'Comparison failed',
  startFailed: 'Could not start the comparison',
  cancelFailed: 'Cancel request failed',
};
const noop = () => undefined;

export function parseAlpha(raw: string): number | null {
  const n = Number(raw.trim());
  return raw.trim() !== '' && Number.isFinite(n) && n > 0 && n < 1 ? n : null;
}

export function ComparisonView({ comparison: c }: { comparison: DatasetComparison }) {
  const cols: ReadonlyArray<Column<ColumnDrift>> = [
    { key: 'column', header: 'Column', render: (d) => <span className="font-medium text-fg">{d.column}</span> },
    { key: 'kind', header: 'Kind', render: (d) => d.kind },
    { key: 'test', header: 'Test', render: (d) => <span className="font-mono text-xs">{d.test}</span> },
    { key: 'statistic', header: 'Statistic', align: 'right', render: (d) => fmtNum(d.statistic) },
    { key: 'p', header: 'p-value', align: 'right', render: (d) => fmtNum(d.p_value, 4) },
    {
      key: 'sig',
      header: `p < α (${c.alpha})`,
      render: (d) =>
        d.p_value === null ? <span className="text-fg-subtle">n/a</span> : d.p_value < c.alpha ? <Badge tone="warning">significant</Badge> : <Badge>not significant</Badge>,
    },
    { key: 'psi', header: 'PSI', align: 'right', render: (d) => fmtNum(d.psi ?? null) },
    { key: 'note', header: 'Note', render: (d) => <span className="text-xs text-fg-muted">{d.note ?? ''}</span> },
  ];
  const noSchemaChange = c.columns_added.length === 0 && c.columns_removed.length === 0 && c.type_changes.length === 0;
  return (
    <div className="flex flex-col gap-3" data-testid="comparison-view">
      <KeyValueList
        items={[
          { label: 'Baseline', value: `${c.baseline_table} · ${c.baseline_rows.toLocaleString()} rows`, mono: true },
          { label: 'Current', value: `${c.current_table} · ${c.current_rows.toLocaleString()} rows`, mono: true },
          { label: 'Significance level α', value: String(c.alpha), mono: true },
        ]}
      />
      <section aria-label="Schema changes" className="flex flex-col gap-1">
        <h3 className="text-xs font-semibold tracking-wide text-fg uppercase">Schema changes</h3>
        {noSchemaChange ? (
          <p className="text-xs text-fg-muted">Same columns and types.</p>
        ) : (
          <KeyValueList
            items={[
              { label: 'Columns added', value: c.columns_added.join(', ') || '—', mono: true },
              { label: 'Columns removed', value: c.columns_removed.join(', ') || '—', mono: true },
              {
                label: 'Type changes',
                value:
                  c.type_changes.length === 0
                    ? '—'
                    : c.type_changes.map((t, i) => (
                        <span key={i} className="block">
                          {Object.entries(t)
                            .map(([k, v]) => `${k}: ${v}`)
                            .join(' · ')}
                        </span>
                      )),
                mono: true,
              },
            ]}
          />
        )}
      </section>
      <section aria-label="Drift" className="flex flex-col gap-2">
        <h3 className="text-xs font-semibold tracking-wide text-fg uppercase">Drift</h3>
        <p className="flex items-start gap-1.5 rounded-md border border-warning/40 bg-warning-soft px-2.5 py-1.5 text-xs text-fg" data-testid="drift-caveat">
          <TriangleAlert size={13} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
          {DRIFT_CAVEAT}
        </p>
        {c.drift.length === 0 ? (
          <EmptyState compact title="No shared columns tested" />
        ) : (
          <Table columns={cols} rows={c.drift} rowKey={(d) => d.column} caption="Column drift" />
        )}
      </section>
      <section aria-label="Comparison findings" className="flex flex-col gap-2">
        <h3 className="text-xs font-semibold tracking-wide text-fg uppercase">Findings</h3>
        <FindingsTable findings={c.findings} caption="Comparison findings" />
      </section>
      {c.diagnostics.length > 0 && <DiagnosticsPanel diagnostics={c.diagnostics} />}
    </div>
  );
}

/** Pick a baseline and a current table, run the comparison job, show schema changes and drift. */
export function CompareDatasets({ projectId, files }: { projectId: string; files: readonly ProjectFile[] }) {
  const ready = useBackendStatus().state === 'ready';
  const [baseline, setBaseline] = useState<TableRef>({ file_id: files[0]?.id ?? '', table_id: '' });
  const [current, setCurrent] = useState<TableRef>({ file_id: files[1]?.id ?? files[0]?.id ?? '', table_id: '' });
  const [alphaRaw, setAlphaRaw] = useState('0.05');
  const alpha = parseAlpha(alphaRaw);
  const params = useRef({ baseline, current, alpha });
  params.current = { baseline, current, alpha };

  const startJob = useCallback(
    () => endpoints.compareDatasets(projectId, { baseline: params.current.baseline, current: params.current.current, alpha: params.current.alpha ?? 0.05 }),
    [projectId],
  );
  const jobs = useKeyedJobs(startJob, noop, TITLES);
  const s = jobs.get(KEY);
  const active = isKeyedJobActive(s);
  const comparison = s?.job?.status === 'succeeded' ? comparisonFromJob(s.job) : null;
  const badShape = s?.job?.status === 'succeeded' && comparison === null;

  if (files.length === 0) return null;

  const complete = baseline.file_id && baseline.table_id && current.file_id && current.table_id;
  const same = complete && baseline.file_id === current.file_id && baseline.table_id === current.table_id;

  return (
    <Panel title="Compare datasets" subtitle="Schema changes and distribution drift between a baseline and a current table">
      <div className="flex flex-col gap-3">
        <FileTablePicker projectId={projectId} files={files} value={baseline} onChange={setBaseline} label="Baseline" disabled={active} />
        <FileTablePicker projectId={projectId} files={files} value={current} onChange={setCurrent} label="Current" disabled={active} />
        <div className="flex flex-wrap items-start gap-3">
          <div className="w-40">
            <Input
              label="Significance level α"
              inputMode="decimal"
              value={alphaRaw}
              onChange={(e) => setAlphaRaw(e.target.value)}
              error={alpha === null ? 'Must be between 0 and 1 (exclusive).' : undefined}
            />
          </div>
          <div className="pt-5">
            {active ? (
              <AnalyzeProgress name="comparison" state={s!} onCancel={() => void jobs.cancel(KEY)} testId="compare-progress" />
            ) : (
              <Button
                variant="primary"
                icon={<GitCompare size={14} aria-hidden="true" />}
                onClick={() => void jobs.start(KEY)}
                disabled={!ready || !complete || !!same || alpha === null}
              >
                Compare
              </Button>
            )}
          </div>
        </div>
        {same && <p className="text-xs text-fg-muted">Choose two different tables.</p>}
        {s?.error && !active && <ErrorState compact title={s.error.title} code={s.error.code} message={s.error.message} status={s.error.status} />}
        {s?.job?.status === 'cancelled' && !s.error && <p className="text-xs text-warning">Comparison cancelled.</p>}
        {badShape && <ErrorState compact title="Unexpected comparison result" code="unexpected_result" message="The job succeeded but its result is not a dataset comparison." />}
        {comparison && <ComparisonView comparison={comparison} />}
      </div>
    </Panel>
  );
}
