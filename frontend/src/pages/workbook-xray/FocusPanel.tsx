/**
 * Focused analysis: cell-level upstream / downstream, unknown values and inputs for chosen sheets or ranges, answered
 * from the stored dependency index (no re-analysis, no budget). Runs as a job with progress and cancel; every
 * finished unit is saved, so a cancelled run resumes where it stopped. Coverage keeps analysed, approximate and not
 * analysed cells apart.
 */
import { useCallback, useEffect, useState } from 'react';

import type { WorkbookXRay } from '@/api/types';
import { xrayApi } from '@/api/xrayApi';
import type { FocusDirection, FocusUnit, XRayFocusRecord, XRayFocusRequest } from '@/api/xrayTypes';
import { Badge, Button, Checkbox, ProgressBar, Select, Table, Textarea, type Column } from '@/components/ui';
import { useJobRun } from '@/pages/graph-studio/useJobRun';

const DIRECTIONS = [
  { value: 'both' as const, label: 'Upstream and downstream' },
  { value: 'upstream' as const, label: 'Upstream only' },
  { value: 'downstream' as const, label: 'Downstream only' },
];

export function splitTargets(text: string): string[] {
  return text.split(/[\n;]+/).map((t) => t.trim()).filter(Boolean);
}

function CoverageBar({ rec }: { rec: XRayFocusRecord }) {
  const c = rec.coverage;
  const total = Math.max(c.target_formula_cells, 1);
  const seg = (n: number, cls: string, label: string) =>
    n > 0 ? <div className={cls} style={{ width: `${(100 * n) / total}%` }} title={`${label}: ${n.toLocaleString()}`} /> : null;
  return (
    <div className="flex flex-col gap-1" data-testid="focus-coverage">
      <div className="flex h-2 w-full overflow-hidden rounded bg-surface-3" aria-hidden>
        {seg(c.analysed, 'bg-success', 'Analysed')}
        {seg(c.approximate, 'bg-warning', 'Approximate')}
        {seg(c.not_analysed, 'bg-line', 'Not analysed')}
      </div>
      <p className="text-xs text-fg-muted">
        <span className="text-fg">{c.analysed.toLocaleString()}</span> analysed ·{' '}
        <span className="text-fg">{c.approximate.toLocaleString()}</span> approximate ·{' '}
        <span className="text-fg">{c.not_analysed.toLocaleString()}</span> not analysed, of {c.target_formula_cells.toLocaleString()} formula
        cells in the targets ({c.units_done} of {c.units_total} units). {c.explanation}
      </p>
    </div>
  );
}

const unitCols: ReadonlyArray<Column<FocusUnit>> = [
  { key: 'area', header: 'Area', render: (u) => <span className="break-all font-mono text-xs">{u.area}</span> },
  { key: 'cells', header: 'Formula cells', align: 'right', render: (u) => u.formula_cells.toLocaleString() },
  { key: 'approx', header: 'Approximate', align: 'right', render: (u) => u.approximate_cells.toLocaleString() },
  { key: 'missing', header: 'No cached value', align: 'right', render: (u) => u.missing_cache_cells.toLocaleString() },
  { key: 'dep', header: 'Read an unknown value (all)', align: 'right', render: (u) => u.depends_on_unknown_cells.toLocaleString() },
  { key: 'dep_cached', header: 'Of those with a cached value (may be stale)', align: 'right', render: (u) => (u.depends_on_unknown_with_cache ?? 0).toLocaleString() },
  { key: 'up', header: 'Upstream formulas', align: 'right', render: (u) => (u.upstream_formulas === null ? '—' : u.upstream_formulas.toLocaleString()) },
  { key: 'down', header: 'Downstream formulas', align: 'right', render: (u) => (u.downstream_formulas === null ? '—' : u.downstream_formulas.toLocaleString()) },
  {
    key: 'inputs', header: 'Direct inputs', render: (u) => (
      <span className="text-xs text-fg-muted">
        {u.inputs.constant_cells.toLocaleString()} constant, {u.inputs.empty_cells.toLocaleString()} empty, {u.inputs.formula_cells.toLocaleString()} formula
        cells ({u.inputs.ranges_read.toLocaleString()} ranges)
      </span>
    ),
  },
];

function FocusResult({ rec, onResume, busy }: { rec: XRayFocusRecord; onResume: (r: XRayFocusRequest) => void; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const tone = rec.status === 'complete' ? 'success' : 'warning';
  return (
    <div className="flex flex-col gap-2 rounded-md border border-line p-3" data-testid="focus-result">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={tone}>{rec.status === 'complete' ? 'complete' : rec.status === 'partial' ? 'partial (cancelled)' : 'running or interrupted'}</Badge>
        {rec.stale && <Badge tone="warning">older X-Ray</Badge>}
        <span className="break-all text-fg">{rec.targets_resolved.join(', ')}</span>
        <span className="text-xs text-fg-subtle">{new Date(rec.updated_at).toLocaleString()}</span>
        <span className="ml-auto flex gap-2">
          {rec.status !== 'complete' && !rec.stale && (
            <Button size="sm" variant="primary" disabled={busy} onClick={() => onResume(rec.request)}>Resume ({rec.pending_units.length} units left)</Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setOpen((v) => !v)}>{open ? 'Hide units' : `Show units (${rec.units.length})`}</Button>
        </span>
      </div>
      {rec.stale && <p className="text-xs text-warning">This result belongs to an older X-Ray of the workbook. It can be read but not resumed; run it again for the latest X-Ray.</p>}
      <CoverageBar rec={rec} />
      <p className="text-xs text-fg-muted">
        Whole workbook (exact, from the index): {rec.workbook_depends_on_unknown.toLocaleString()} formula cells depend on a formula without a cached value;
        {' '}{rec.workbook_depends_on_unknown_with_cache.toLocaleString()} of them have a cached value that may be stale. Unknown values are never treated as 0.
      </p>
      {open && (
        <div className="max-h-[420px] overflow-auto rounded-md border border-line">
          <Table caption="Units" columns={unitCols} rows={rec.units} rowKey={(u) => u.unit_id} />
        </div>
      )}
      <details className="text-xs text-fg-muted"><summary className="cursor-pointer">Method</summary><p className="mt-1">{rec.method}</p></details>
    </div>
  );
}

export function FocusPanel({ projectId, fileId, xray }: { projectId: string; fileId: string; xray: WorkbookXRay }) {
  const [sheets, setSheets] = useState<string[]>([]);
  const [ranges, setRanges] = useState('');
  const [direction, setDirection] = useState<FocusDirection>('both');
  const [records, setRecords] = useState<XRayFocusRecord[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const job = useJobRun();

  const load = useCallback(async () => {
    const r = await xrayApi.listFocus(projectId, fileId);
    if (r.ok) {
      setRecords(r.data);
      setLoadError(null);
    } else setLoadError(r.error.message);
  }, [projectId, fileId]);
  useEffect(() => {
    void load();
  }, [load]);

  const start = async (body: XRayFocusRequest) => {
    await job.run(() => xrayApi.startFocus(projectId, fileId, body));
    await load();
  };
  const targets = [...sheets, ...splitTargets(ranges)];
  const withFormulas = xray.sheets.filter((s) => s.formula_count > 0);

  return (
    <div className="flex flex-col gap-3" data-testid="focus-panel">
      <p className="text-xs text-fg-muted">
        Analyse chosen sheets or ranges cell by cell, from the dependency index stored with this X-Ray: every upstream and downstream formula, which
        cells depend on an unknown (missing) cached value, and the constant and empty cells they read. Nothing is re-analysed and the workbook is only
        hashed to check that it has not changed. Cancelled runs keep their finished units and can be resumed.
      </p>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-xs font-semibold text-fg">Sheets</legend>
        <div className="grid max-h-40 grid-cols-2 gap-1 overflow-auto md:grid-cols-3">
          {withFormulas.map((s) => (
            <Checkbox key={s.name} checked={sheets.includes(s.name)} disabled={job.running}
              onChange={(on) => setSheets((cur) => (on ? [...cur, s.name] : cur.filter((n) => n !== s.name)))}
              label={<span className="break-all text-xs">{s.name} <span className="text-fg-subtle">({s.formula_count.toLocaleString()})</span></span>} />
          ))}
        </div>
      </fieldset>
      <Textarea label="Ranges (one per line, e.g. Calc!A1:H500)" rows={2} value={ranges} disabled={job.running}
        onChange={(e) => setRanges(e.target.value)} />
      <div className="flex flex-wrap items-end gap-2">
        <Select label="Direction" value={direction} options={DIRECTIONS} onChange={setDirection} disabled={job.running} />
        <Button variant="primary" disabled={job.running || targets.length === 0} onClick={() => void start({ targets, direction })}>
          Analyse {targets.length ? `${targets.length} target${targets.length === 1 ? '' : 's'}` : ''}
        </Button>
        {job.running && <Button variant="danger" onClick={() => void job.cancel()}>Cancel</Button>}
      </div>
      {job.running && <ProgressBar value={job.job?.progress ?? null} label={job.job?.message ?? 'Starting'} />}
      {job.running && job.job?.message && <p className="text-xs text-fg-muted" role="status">{job.job.message}</p>}
      {job.error && <p role="alert" className="text-xs text-danger">{job.error.message}</p>}
      {loadError && <p role="alert" className="text-xs text-danger">{loadError}</p>}
      {records && records.length === 0 && <p className="text-xs text-fg-subtle">No focused analysis yet.</p>}
      {records?.map((rec) => <FocusResult key={rec.focus_id} rec={rec} busy={job.running} onResume={(r) => void start(r)} />)}
    </div>
  );
}
