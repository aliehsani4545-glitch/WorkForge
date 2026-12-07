/**
 * Formula anomalies (engine 2.0): inconsistencies and run breaks with their class, why each was flagged and why it
 * got its class. Every finding stays listed; approving one as intentional marks it, it never hides it.
 *
 * The filters, search, sort and selection are a declarative view (anomalyModel.anomalyView) applied with the same
 * rules the export uses, so "Export → Current view" writes exactly these rows.
 */
import { CheckCheck, ChevronDown, ChevronRight, ShieldCheck, Trash2 } from 'lucide-react';
import { Fragment, useMemo, useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import type { AnomalyClass, FindingKind, FormulaInconsistency, WorkbookXRay } from '@/api/types';
import { xrayApi } from '@/api/xrayApi';
import type { XRayException } from '@/api/xrayTypes';
import { Badge, Button, Checkbox, Dialog, EmptyState, ErrorState, Input, Select, Table, Textarea, type Column, type SortState } from '@/components/ui';
import { formatDateTime } from '@/lib/format';

import {
  CLASS_LABEL, CLASS_ORDER, CLASS_TONE, countByClass, KIND_LABEL, orderedFindings, visibleFindings, type AnomalyColumn,
  type AnomalyViewState,
} from './anomalyModel';
import { Mono } from './CappedTable';
import { ROW_PAGE } from './xrayModel';

export interface AnomaliesPanelProps {
  projectId: string;
  fileId: string;
  xray: WorkbookXRay;
  minNeighbors: number;
  view: AnomalyViewState;
  onViewChange: (v: AnomalyViewState) => void;
}

const KIND_OPTIONS: ReadonlyArray<{ value: FindingKind | 'all'; label: string }> = [
  { value: 'all', label: 'All kinds' },
  ...(Object.keys(KIND_LABEL) as FindingKind[]).map((k) => ({ value: k, label: KIND_LABEL[k] })),
];

function ClassBadge({ c }: { c: AnomalyClass | null | undefined }) {
  if (!c) return <Badge tone="neutral">unclassified</Badge>;
  return <Badge tone={CLASS_TONE[c]}>{CLASS_LABEL[c]}</Badge>;
}

function FindingDetails({ f, exception }: { f: FormulaInconsistency; exception: XRayException | undefined }) {
  return (
    <div className="grid gap-2 py-1 text-xs md:grid-cols-2" data-testid="finding-details">
      <div>
        <p className="font-semibold text-fg">Why it was flagged</p>
        <p className="text-fg-muted">{f.explanation}</p>
        <p className="mt-1 text-fg-muted">
          Expected pattern, e.g. <Mono>{f.expected_example_cell}</Mono>: <Mono>{f.expected_example_formula}</Mono> · run <Mono>{f.region}</Mono> ·{' '}
          {f.matching_neighbors.toLocaleString()} matching / {f.differing_neighbors.toLocaleString()} differing (including the cell)
        </p>
      </div>
      <div>
        <p className="font-semibold text-fg">Why this class</p>
        <p className="text-fg-muted">{f.class_reason ?? 'Not classified: this X-Ray was made by an earlier engine version. Re-analyse to classify.'}</p>
        {f.signals && f.signals.length > 0 && (
          <ul className="mt-1 flex flex-wrap gap-1" aria-label="Signals">
            {f.signals.map((s) => <li key={s}><Badge tone="neutral">{s}</Badge></li>)}
          </ul>
        )}
        {exception && (
          <p className="mt-1 text-success">
            Approved as intentional{exception.note ? `: ${exception.note}` : ''} ({formatDateTime(exception.created_at)}).
          </p>
        )}
      </div>
    </div>
  );
}

function ExceptionsList({ items, onRemove, busy }: { items: readonly XRayException[]; onRemove: (e: XRayException) => void; busy: boolean }) {
  const columns: ReadonlyArray<Column<XRayException>> = [
    { key: 'status', header: 'Status', render: (e) => (e.status === 'matched' ? <Badge tone="success">matched</Badge> : <Badge tone="warning">stale</Badge>) },
    { key: 'cell', header: 'Cell', render: (e) => <span className="break-all">{e.sheet}!{e.cell}</span> },
    { key: 'class', header: 'Class when approved', render: (e) => (e.anomaly_class ? CLASS_LABEL[e.anomaly_class as AnomalyClass] ?? e.anomaly_class : '—') },
    { key: 'note', header: 'Note', render: (e) => <span className="text-xs">{e.note || '—'}</span> },
    { key: 'at', header: 'Approved', render: (e) => formatDateTime(e.created_at) },
    {
      key: 'remove', header: '', render: (e) => (
        <Button size="sm" variant="ghost" icon={<Trash2 size={12} aria-hidden="true" />} disabled={busy} onClick={() => onRemove(e)} aria-label={`Remove the approval for ${e.sheet}!${e.cell}`}>
          Remove
        </Button>
      ),
    },
  ];
  return (
    <div className="flex flex-col gap-1.5" data-testid="xray-exceptions">
      <p className="text-xs text-fg-muted">
        Approved exceptions are stored in this project. <strong>stale</strong> means the formula changed or the finding is no longer flagged, so
        the approval no longer applies to anything.
      </p>
      <div className="max-h-[320px] overflow-auto rounded-md border border-line">
        <Table caption="Approved exceptions" columns={columns} rows={items} rowKey={(e) => e.id} />
      </div>
    </div>
  );
}

export function AnomaliesPanel({ projectId, fileId, xray, minNeighbors, view, onViewChange }: AnomaliesPanelProps) {
  const findings = useMemo(() => orderedFindings(xray), [xray]);
  const counts = useMemo(() => countByClass(findings), [findings]);
  const shown = useMemo(() => visibleFindings(findings, view), [findings, view]);
  const exceptions = useBackendApi(() => xrayApi.exceptions(projectId, fileId), [projectId, fileId]);
  const approved = useMemo(() => new Map((exceptions.data ?? []).filter((e) => e.status === 'matched').map((e) => [e.finding_key, e])), [exceptions.data]);
  const [limit, setLimit] = useState(ROW_PAGE);
  const [open, setOpen] = useState<string | null>(null);
  const [approveOpen, setApproveOpen] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const classified = findings.some((f) => f.finding_key);
  const selected = useMemo(() => new Set(view.selected), [view.selected]);
  // Filters, search and sort start again at the first page; ticking rows keeps the rows already shown.
  const set = (patch: Partial<AnomalyViewState>) => {
    if (Object.keys(patch).some((k) => k !== 'selected')) setLimit(ROW_PAGE);
    onViewChange({ ...view, ...patch });
  };

  if (findings.length === 0) {
    return <EmptyState compact title="No formula anomalies found" description="No formula differed from its run, and no constant or empty cell interrupted a formula run." />;
  }

  const toggleClass = (c: AnomalyClass) => set({ classes: view.classes.includes(c) ? view.classes.filter((x) => x !== c) : [...view.classes, c] });
  const toggleRow = (key: string) => set({ selected: selected.has(key) ? view.selected.filter((k) => k !== key) : [...view.selected, key] });
  const selectShown = () => set({ selected: Array.from(new Set([...view.selected, ...shown.map((f) => f.finding_key).filter((k): k is string => Boolean(k))])) });
  const sortState: SortState<string> | undefined = view.sort ? { key: view.sort.column, direction: view.sort.desc ? 'desc' : 'asc' } : undefined;

  const approve = async () => {
    setBusy(true);
    setActionError(null);
    const res = await xrayApi.addExceptions(projectId, fileId, { finding_keys: view.selected.slice(0, 5000), note: note.trim() });
    setBusy(false);
    if (!res.ok) { setActionError(res.error.message); return; }
    setApproveOpen(false);
    setNote('');
    set({ selected: [], onlySelected: false });
    exceptions.refetch();
  };
  const remove = async (e: XRayException) => {
    setBusy(true);
    setActionError(null);
    const res = await xrayApi.deleteException(projectId, fileId, e.id);
    setBusy(false);
    if (!res.ok) setActionError(res.error.message);
    exceptions.refetch();
  };

  const columns: ReadonlyArray<Column<FormulaInconsistency>> = [
    {
      key: 'select', header: '', render: (f) => (f.finding_key ? (
        <input type="checkbox" checked={selected.has(f.finding_key)} onChange={() => toggleRow(f.finding_key!)} aria-label={`Select ${f.sheet}!${f.cell} (${f.direction})`} />
      ) : null),
    },
    { key: 'class', header: 'Class', sortable: true, render: (f) => <ClassBadge c={f.anomaly_class} /> },
    { key: 'sheet', header: 'Sheet', sortable: true, render: (f) => <span className="break-all">{f.sheet}</span> },
    { key: 'cell', header: 'Cell', sortable: true, render: (f) => <Mono>{f.cell}</Mono> },
    { key: 'kind', header: 'Kind', sortable: true, render: (f) => (f.kind ? KIND_LABEL[f.kind] : 'Formula differs') },
    { key: 'difference', header: 'Difference', sortable: true, render: (f) => <span className="text-xs">{f.difference ?? '—'}</span> },
    { key: 'position', header: 'Position', sortable: true, render: (f) => f.position ?? '—' },
    { key: 'direction', header: 'Along', sortable: true, render: (f) => f.direction },
    {
      key: 'content', header: 'Formula / value', render: (f) => (f.formula ? <Mono title={f.normalized}>{f.formula}</Mono>
        : f.value_text !== null && f.value_text !== undefined ? <span className="text-xs">constant <Mono>{f.value_text}</Mono></span>
          : <span className="text-xs text-fg-muted">empty</span>),
    },
    {
      key: 'exception', header: 'Exception', render: (f) => (f.finding_key && approved.has(f.finding_key) ? (
        <Badge tone="success"><ShieldCheck size={11} aria-hidden="true" />approved</Badge>
      ) : null),
    },
    {
      key: 'why', header: '', render: (f) => {
        const k = `${f.sheet}!${f.cell}:${f.direction}`;
        return (
          <Button size="sm" variant="ghost" aria-expanded={open === k} onClick={() => setOpen(open === k ? null : k)}
            icon={open === k ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" />}>
            Why
          </Button>
        );
      },
    },
  ];
  const page = shown.slice(0, limit);
  const openFinding = page.find((f) => `${f.sheet}!${f.cell}:${f.direction}` === open);

  return (
    <div className="flex flex-col gap-3" data-testid="anomalies-panel">
      <p className="text-xs text-fg-muted">
        Every candidate is listed; none is hidden. A finding is a <strong>potential problem, not proof of an error</strong>: the class is a structural
        heuristic (relative R1C1 form, reference offsets, the cell&apos;s own run in the other direction, run boundaries, summary formulas, repeating
        patterns). Formulas must differ from at least {minNeighbors} neighbour{minNeighbors === 1 ? '' : 's'} to be flagged.
        {xray.anomaly_summary?.note ? ` ${xray.anomaly_summary.note}` : ''}
      </p>
      {!classified && (
        <p role="note" className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
          This X-Ray was made by an earlier engine version: findings have no class and cannot be approved. Re-analyse the workbook to classify them.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by class">
        {CLASS_ORDER.map((c) => (
          <button key={c} type="button" aria-pressed={view.classes.includes(c)} onClick={() => toggleClass(c)}
            className={`rounded-full border px-2.5 py-1 text-xs ${view.classes.includes(c) ? 'border-accent bg-surface-2 text-fg' : 'border-line text-fg-muted'}`}
            data-testid={`class-filter-${c}`}>
            {CLASS_LABEL[c]} <span className="font-mono">{counts[c].toLocaleString()}</span>
          </button>
        ))}
        {counts.unclassified > 0 && <span className="text-xs text-fg-muted">unclassified {counts.unclassified.toLocaleString()}</span>}
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-56"><Select label="Kind" value={view.kind} options={KIND_OPTIONS} onChange={(k) => set({ kind: k })} /></div>
        <div className="w-64"><Input label="Search sheet, cell or difference" value={view.search} onChange={(e) => set({ search: e.target.value })} /></div>
        <Checkbox checked={view.onlySelected} onChange={(v) => set({ onlySelected: v })} label={`Only selected (${view.selected.length})`} disabled={!view.onlySelected && view.selected.length === 0} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-fg-muted" data-testid="anomalies-count">{shown.length.toLocaleString()} of {findings.length.toLocaleString()} findings shown</span>
        <Button size="sm" variant="ghost" icon={<CheckCheck size={12} aria-hidden="true" />} onClick={selectShown} disabled={!classified || shown.length === 0}>Select shown</Button>
        <Button size="sm" variant="ghost" onClick={() => set({ selected: [], onlySelected: false })} disabled={view.selected.length === 0}>Clear selection</Button>
        <Button size="sm" variant="secondary" icon={<ShieldCheck size={12} aria-hidden="true" />} onClick={() => setApproveOpen(true)} disabled={view.selected.length === 0 || busy}
          data-testid="approve-exceptions">
          Approve {view.selected.length.toLocaleString()} as intentional…
        </Button>
      </div>
      {actionError && <p role="alert" className="text-xs text-danger">{actionError}</p>}
      <div className="max-h-[560px] overflow-auto rounded-md border border-line" data-testid="anomalies-table">
        <Table caption="Formula anomalies" columns={columns} rows={page} rowKey={(f) => `${f.sheet}!${f.cell}:${f.direction}`}
          sort={sortState} onSortChange={(s) => set({ sort: { column: s.key as AnomalyColumn, desc: s.direction === 'desc' } })} />
      </div>
      {openFinding && <FindingDetails f={openFinding} exception={openFinding.finding_key ? approved.get(openFinding.finding_key) : undefined} />}
      {shown.length > page.length && (
        <div className="flex items-center justify-between gap-2 text-xs text-fg-muted">
          <span>Showing {page.length.toLocaleString()} of {shown.length.toLocaleString()}</span>
          <Button size="sm" variant="secondary" onClick={() => setLimit((l) => l + ROW_PAGE)}>Show {Math.min(ROW_PAGE, shown.length - page.length).toLocaleString()} more</Button>
        </div>
      )}
      {view.sort && <div><Button size="sm" variant="ghost" onClick={() => set({ sort: null })}>Default order</Button></div>}
      {exceptions.error ? (
        <ErrorState compact title="Could not load approved exceptions" code={exceptions.error.code} message={exceptions.error.message} status={exceptions.errorStatus} onRetry={exceptions.refetch} />
      ) : exceptions.data && exceptions.data.length > 0 ? (
        <ExceptionsList items={exceptions.data} onRemove={(e) => void remove(e)} busy={busy} />
      ) : null}
      <Dialog open={approveOpen} onClose={() => setApproveOpen(false)} title="Approve as intentional"
        description="The findings stay listed and are marked approved, here and in exports. If a formula changes, its approval becomes stale."
        footer={(
          <Fragment>
            <Button variant="ghost" onClick={() => setApproveOpen(false)} disabled={busy}>Cancel</Button>
            <Button variant="primary" onClick={() => void approve()} loading={busy} data-testid="approve-confirm">Approve {view.selected.length.toLocaleString()}</Button>
          </Fragment>
        )}>
        <Textarea label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3}
          hint="Why these are intentional, e.g. a totals row. Stored in this project only." />
      </Dialog>
    </div>
  );
}
