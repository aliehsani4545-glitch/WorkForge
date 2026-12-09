/**
 * Engine 2.0 X-Ray panels: how the analysis ran (Fast/Deep, completeness), how complete the dependency graph is,
 * which cached values are zero, empty, missing or unknown (never estimated), and the architecture view.
 * Records from an earlier engine have none of these; each panel says so instead of showing guesses.
 */
import type { SheetArchitecture, WorkbookXRay } from '@/api/types';
import { Badge, EmptyState, KeyValueList, Table, type Column } from '@/components/ui';

import { Mono } from './CappedTable';
import { VALUE_STATE_LABEL } from './explorerModel';

const OLD = 'This X-Ray was made by an earlier engine version. Re-analyse the workbook to see this.';

export const ROLE_LABEL: Record<string, string> = {
  input: 'Input',
  configuration: 'Configuration',
  central_calculation: 'Central calculation',
  intermediate_calculation: 'Intermediate calculation',
  output: 'Output',
  log_history: 'Log / history',
  documentation: 'Documentation',
  isolated: 'Isolated',
  hidden_support: 'Hidden support (older record)',
};

const CONFIDENCE_TONE = { high: 'success', medium: 'neutral', low: 'warning' } as const;

function countRows(counts: Record<string, number>): Array<{ state: string; n: number }> {
  return Object.entries(counts).filter(([, n]) => n > 0).map(([state, n]) => ({ state, n }));
}

function seconds(s: Record<string, number>): string {
  return Object.entries(s).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v.toFixed(2)} s`).join(' · ') || '—';
}

export function AnalysisInfoPanel({ xray }: { xray: WorkbookXRay }) {
  const a = xray.analysis;
  if (!a) return <EmptyState compact title="Analysis details unavailable" description={OLD} />;
  return (
    <div className="flex flex-col gap-2" data-testid="analysis-info">
      <KeyValueList items={[
        { label: 'Mode', value: a.mode === 'deep' ? 'Deep (full expansion budget, cell-level unknown propagation)' : 'Fast (smaller expansion budget, no unknown propagation; marked incomplete)' },
        { label: 'Status', value: a.complete ? <Badge tone="success">complete</Badge> : <Badge tone="danger">INCOMPLETE</Badge> },
        { label: 'Range expansion', value: `ranges up to ${a.range_expansion_limit.toLocaleString()} cells; ${a.expanded_cells_used.toLocaleString()} of ${a.max_expanded_cells.toLocaleString()} expanded cells used${a.budget_exhausted ? ' (budget exhausted)' : ''}` },
        { label: 'Priority ranges', value: a.priority_ranges.length ? `${a.priority_ranges.length} requested · ${a.priority_ranges_expanded.length} expanded · ${a.priority_ranges_not_referenced.length} not referenced by any formula` : 'none' },
        { label: 'Cached values', value: a.cached_values_read ? 'read from the file (never recalculated)' : 'not read' },
        { label: 'Unknown propagation', value: a.unknown_propagation === 'cell_level' ? 'cell level' : 'not run' },
        { label: 'Step times', value: seconds(a.step_seconds), mono: true },
      ]} />
      {a.incomplete_reasons.length > 0 && (
        <ul className="list-disc pl-5 text-xs text-warning" aria-label="Why the analysis is incomplete">{a.incomplete_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
      )}
    </div>
  );
}

export function GraphCoveragePanel({ xray }: { xray: WorkbookXRay }) {
  const c = xray.graph_coverage;
  if (!c) return <EmptyState compact title="Graph coverage unavailable" description={OLD} />;
  type R = (typeof c.range_nodes)[number];
  const columns: ReadonlyArray<Column<R>> = [
    { key: 'range', header: 'Range node', render: (r) => <Mono>{r.node}</Mono> },
    { key: 'cells', header: 'Cells', align: 'right', render: (r) => r.cell_count.toLocaleString() },
    { key: 'reason', header: 'Not expanded because', render: (r) => r.reason.replace(/_/g, ' ') },
    { key: 'refs', header: 'Referencing formulas', align: 'right', render: (r) => r.referencing_formulas.toLocaleString() },
    { key: 'inside', header: 'Formula cells inside', align: 'right', render: (r) => r.formula_cells_inside.toLocaleString() },
  ];
  return (
    <div className="flex flex-col gap-2" data-testid="graph-coverage">
      <p className="text-xs text-fg-muted">{c.explanation}</p>
      <div className="flex flex-wrap gap-2 text-xs">
        {c.formula_dependencies_complete ? <Badge tone="success">formula dependencies complete</Badge> : <Badge tone="warning">formula dependencies incomplete</Badge>}
        {c.cell_listing_complete ? <Badge tone="success">cell listing complete</Badge> : <Badge tone="warning">large ranges kept as range nodes</Badge>}
        <span className="text-fg-muted">{c.range_nodes_total.toLocaleString()} range node(s)</span>
      </div>
      {c.formula_dependency_gaps.length > 0 && <ul className="list-disc pl-5 text-xs text-warning">{c.formula_dependency_gaps.map((g) => <li key={g}>{g}</li>)}</ul>}
      {c.range_nodes.length > 0 && (
        <div className="max-h-[360px] overflow-auto rounded-md border border-line">
          <Table caption="Range nodes not expanded into cells" columns={columns} rows={c.range_nodes} rowKey={(r) => r.node} />
        </div>
      )}
      {c.range_nodes_truncated && <p className="text-xs text-fg-muted">Showing the largest {c.range_nodes.length.toLocaleString()} of {c.range_nodes_total.toLocaleString()} range nodes; the export lists them too.</p>}
    </div>
  );
}

export function ValueStatesPanel({ xray }: { xray: WorkbookXRay }) {
  const v = xray.value_states;
  if (!v) return <EmptyState compact title="Value states unavailable" description={OLD} />;
  const columns: ReadonlyArray<Column<{ state: string; n: number }>> = [
    { key: 'state', header: 'State', render: (r) => <span className={r.state === 'missing_cache' ? 'text-warning' : ''}>{VALUE_STATE_LABEL[r.state] ?? r.state}</span> },
    { key: 'n', header: 'Cells', align: 'right', render: (r) => r.n.toLocaleString() },
  ];
  return (
    <div className="flex flex-col gap-2" data-testid="value-states">
      <p className="text-xs text-fg-muted">{v.explanation}</p>
      <div className="grid gap-3 md:grid-cols-2">
        <Table caption="Formula cells by cached value" columns={columns} rows={countRows(v.formula_cells)} rowKey={(r) => r.state} />
        <Table caption="Constant cells by kind" columns={columns} rows={countRows(v.constant_cells)} rowKey={(r) => r.state} />
      </div>
      <KeyValueList items={[
        { label: 'Formulas without a cached value', value: `${v.missing_cache_total.toLocaleString()} (unknown, never treated as 0)` },
        { label: 'Formulas returning empty text', value: `${(v.formula_cells.cached_empty_text ?? 0).toLocaleString()} (a known value, not missing)` },
        { label: 'Cached values that may be stale (the formula reads a formula without a cached value)', value: v.propagation_complete ? v.depends_on_unknown.toLocaleString() : `${v.depends_on_unknown.toLocaleString()} (propagation not complete: Fast mode or limits)` },
        { label: 'Empty cells read by formulas', value: v.referenced_empty_cells.toLocaleString() },
      ]} />
      {v.missing_cache_cells.length > 0 && (
        <p className="text-xs text-fg-muted">Without a cached value, e.g.: {v.missing_cache_cells.slice(0, 20).join(', ')}{v.missing_cache_total > 20 ? ' …' : ''} The export lists every one.</p>
      )}
      {(v.depends_on_unknown_cells?.length ?? 0) > 0 && (
        <p className="text-xs text-fg-muted" data-testid="depends-on-unknown-cells">Possibly stale: {v.depends_on_unknown_cells!.slice(0, 20).join(', ')}{v.depends_on_unknown > 20 ? ' …' : ''}</p>
      )}
    </div>
  );
}

export function ArchitecturePanel({ xray }: { xray: WorkbookXRay }) {
  const a = xray.architecture;
  if (!a) return <EmptyState compact title="Architecture view unavailable" description={OLD} />;
  const sheetCols: ReadonlyArray<Column<SheetArchitecture>> = [
    { key: 'layer', header: 'Layer', align: 'right', render: (s) => s.layer },
    { key: 'name', header: 'Sheet', render: (s) => <span className="break-all">{s.name}{s.state !== 'visible' && <Badge tone="warning">{s.state}</Badge>}</span> },
    {
      key: 'role', header: 'Role', render: (s) => (
        <span className="flex flex-wrap items-center gap-1">
          {ROLE_LABEL[s.role] ?? s.role}
          {s.confidence && <Badge tone={CONFIDENCE_TONE[s.confidence]}>{s.confidence} confidence</Badge>}
          {s.hidden_support && <Badge tone="warning">hidden support</Badge>}
          {(s.alternatives?.length ?? 0) > 0 && <span className="text-[11px] text-fg-subtle">also fits: {s.alternatives!.join(', ')}</span>}
        </span>
      ),
    },
    { key: 'evidence', header: 'Evidence', render: (s) => <span className="text-xs text-fg-muted">{s.evidence.join('; ')}</span> },
    { key: 'formulas', header: 'Formulas', align: 'right', render: (s) => s.formula_count.toLocaleString() },
    { key: 'reads', header: 'Reads from', align: 'right', render: (s) => s.precedent_sheets.length },
    { key: 'readby', header: 'Read by', align: 'right', render: (s) => s.dependent_sheets.length },
    { key: 'betweenness', header: 'Betweenness', align: 'right', render: (s) => s.betweenness.toFixed(3) },
    { key: 'ap', header: 'Cut point', render: (s) => (s.articulation_point ? <Badge tone="warning">yes</Badge> : '—') },
  ];
  type B = (typeof a.bottlenecks)[number];
  const bCols: ReadonlyArray<Column<B>> = [
    { key: 'kind', header: 'Kind', render: (b) => b.kind },
    { key: 'ref', header: 'Where', render: (b) => <Mono>{b.ref}</Mono> },
    { key: 'metric', header: 'Metric', render: (b) => b.metric.replace(/_/g, ' ') },
    { key: 'value', header: 'Value', align: 'right', render: (b) => b.value.toLocaleString() },
    { key: 'why', header: 'Why it matters', render: (b) => <span className="text-xs text-fg-muted">{b.explanation}</span> },
  ];
  return (
    <div className="flex flex-col gap-3" data-testid="architecture">
      <p role="note" className="rounded-md border border-line bg-surface-2 px-3 py-2 text-xs text-fg-muted">{a.disclaimer}</p>
      {a.method
        ? <details className="text-xs text-fg-muted"><summary className="cursor-pointer">How roles and confidence are derived</summary><p className="mt-1">{a.method}</p></details>
        : <p role="note" data-testid="architecture-legacy" className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">This X-Ray was made before roles had a confidence and before visibility was kept apart from the role. Re-analyse the workbook for the current classification.</p>}
      <div className="max-h-[420px] overflow-auto rounded-md border border-line">
        <Table caption="Sheet roles" columns={sheetCols} rows={a.sheets} rowKey={(s) => s.name} />
      </div>
      {a.bottlenecks.length > 0 && (
        <div className="max-h-[360px] overflow-auto rounded-md border border-line">
          <Table caption="Bottlenecks" columns={bCols} rows={a.bottlenecks} rowKey={(b) => `${b.kind}:${b.ref}:${b.metric}`} />
        </div>
      )}
      {a.sheet_cycles.length > 0 && (
        <div className="text-xs">
          <p className="font-semibold text-fg">Sheet-level cycles</p>
          <ul className="list-disc pl-5 text-warning">{a.sheet_cycles.map((c) => <li key={c.join('>')}>{c.join(' → ')}</li>)}</ul>
        </div>
      )}
    </div>
  );
}
