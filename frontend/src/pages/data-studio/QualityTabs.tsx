import { TriangleAlert } from 'lucide-react';
import { useState } from 'react';

import type {
  CategoryVariantGroup,
  ColumnOutliers,
  ColumnQuality,
  CorrelationMatrix,
  CorrelationMethod,
  DataQualityReport,
  DuplicateGroup,
  MissingPattern,
} from '@/api/types';
import { Badge, Button, EmptyState, KeyValueList, Table, Tabs, type Column } from '@/components/ui';
import { DiagnosticsPanel } from '@/pages/file-explorer/DiagnosticsPanel';

import { FindingsTable } from './FindingsTable';
import { CorrelationHeatmap, Histogram } from './QualityCharts';
import { OUTLIER_CAVEAT, fmtNum, fmtPct, fmtValue, outlierMethodLabel } from './qualityModel';

type TabId = 'findings' | 'columns' | 'missing' | 'duplicates' | 'outliers' | 'correlations' | 'variants' | 'thresholds' | 'diagnostics';

function IndexList({ indices, truncated, max = 20 }: { indices: readonly number[]; truncated?: boolean; max?: number }) {
  const shown = indices.slice(0, max);
  const more = indices.length - shown.length;
  return (
    <span className="font-mono text-xs text-fg-muted">
      {shown.join(', ')}
      {more > 0 && ` … +${more.toLocaleString()}`}
      {truncated && ' (list truncated)'}
    </span>
  );
}

export function ColumnsTab({ columns }: { columns: readonly ColumnQuality[] }) {
  const cols: ReadonlyArray<Column<ColumnQuality>> = [
    { key: 'name', header: 'Column', render: (c) => <span className="font-medium text-fg">{c.name}</span> },
    { key: 'type', header: 'Type', render: (c) => <Badge>{c.inferred_type}</Badge> },
    {
      key: 'nulls',
      header: 'Nulls',
      align: 'right',
      render: (c) => (
        <span title={`${c.null_count.toLocaleString()} of ${c.row_count.toLocaleString()} rows`}>{fmtPct(c.null_fraction)}</span>
      ),
    },
    { key: 'distinct', header: 'Distinct', align: 'right', render: (c) => c.distinct_count.toLocaleString() },
    { key: 'unique', header: 'Unique', align: 'right', render: (c) => fmtPct(c.unique_fraction) },
    {
      key: 'summary',
      header: 'Summary',
      render: (c) => {
        if (c.numeric) {
          const n = c.numeric;
          return (
            <span className="text-xs text-fg-muted tabular" title={`count ${n.count} · p25 ${fmtNum(n.p25)} · p75 ${fmtNum(n.p75)} · skew ${fmtNum(n.skewness)} · excess kurtosis ${fmtNum(n.kurtosis)} · zeros ${n.zero_count} · negatives ${n.negative_count} · non-finite ${n.non_finite_count}`}>
              mean {fmtNum(n.mean)} · sd {fmtNum(n.std)}
              <br />
              min {fmtNum(n.min)} · median {fmtNum(n.median)} · max {fmtNum(n.max)}
            </span>
          );
        }
        if (c.date_min || c.date_max)
          return (
            <span className="text-xs text-fg-muted">
              {c.date_min ?? '?'} → {c.date_max ?? '?'}
            </span>
          );
        if (c.min_length !== null && c.min_length !== undefined)
          return (
            <span className="text-xs text-fg-muted">
              length {c.min_length}–{c.max_length ?? '?'}
            </span>
          );
        return <span className="text-fg-subtle">—</span>;
      },
    },
    {
      key: 'histogram',
      header: 'Distribution',
      render: (c) => (c.histogram && c.histogram.length > 0 ? <Histogram column={c.name} bins={c.histogram} /> : <span className="text-fg-subtle">—</span>),
    },
    {
      key: 'top',
      header: 'Top values',
      render: (c) =>
        c.top_values && c.top_values.length > 0 ? (
          <span className="text-xs text-fg-muted" title={c.top_values.map((t) => `${t.value}: ${t.count}`).join('\n')}>
            {c.top_values
              .slice(0, 5)
              .map((t) => `${t.value} (${t.count.toLocaleString()})`)
              .join(' · ')}
            {c.top_values.length > 5 && ` · +${c.top_values.length - 5} more`}
          </span>
        ) : (
          <span className="text-fg-subtle">—</span>
        ),
    },
  ];
  return <Table columns={cols} rows={columns} rowKey={(c) => c.name} caption="Column quality" />;
}

function MissingTab({ patterns, rowCount }: { patterns: readonly MissingPattern[]; rowCount: number }) {
  if (patterns.length === 0) return <EmptyState compact title="No missing-value patterns" />;
  const cols: ReadonlyArray<Column<MissingPattern>> = [
    {
      key: 'cols',
      header: 'Columns missing together',
      render: (p) =>
        p.columns_missing.length === 0 ? <span className="text-fg-subtle">none (complete rows)</span> : <span className="font-mono text-xs">{p.columns_missing.join(', ')}</span>,
    },
    { key: 'rows', header: 'Rows', align: 'right', render: (p) => p.row_count.toLocaleString() },
    { key: 'pct', header: '% of rows', align: 'right', render: (p) => (rowCount > 0 ? fmtPct(p.row_count / rowCount) : 'n/a') },
  ];
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">Most frequent combinations of missing columns (max 20).</p>
      <Table columns={cols} rows={patterns} rowKey={(p) => p.columns_missing.join('\u0000') || '(complete)'} caption="Missing-value patterns" />
    </div>
  );
}

function DuplicatesTab({ report }: { report: DataQualityReport['duplicates'] }) {
  const cols: ReadonlyArray<Column<DuplicateGroup>> = [
    {
      key: 'key',
      header: 'Key',
      render: (g) => (
        <span className="font-mono text-xs">
          {Object.entries(g.key)
            .map(([k, v]) => `${k}=${fmtValue(v)}`)
            .join(', ')}
        </span>
      ),
    },
    { key: 'count', header: 'Rows', align: 'right', render: (g) => g.count.toLocaleString() },
    { key: 'rows', header: 'Row indices (0-based)', render: (g) => <IndexList indices={g.row_indices} truncated={g.row_indices.length < g.count} /> },
  ];
  return (
    <div className="flex flex-col gap-2">
      <KeyValueList
        items={[
          { label: 'Key columns', value: report.key_columns.length === 0 ? 'all columns (whole-row exact duplicates)' : report.key_columns.join(', ') },
          { label: 'Duplicate rows', value: `${report.duplicate_row_count.toLocaleString()} (rows beyond the first occurrence)` },
          { label: 'Groups', value: report.group_count.toLocaleString() },
        ]}
      />
      {report.groups.length === 0 ? (
        <EmptyState compact title="No duplicate groups" />
      ) : (
        <Table columns={cols} rows={report.groups} rowKey={(g) => JSON.stringify(g.key)} caption="Duplicate groups" />
      )}
      {report.groups_truncated && <p className="text-xs text-fg-muted">Only the largest 100 groups are listed.</p>}
    </div>
  );
}

function OutliersTab({ outliers }: { outliers: readonly ColumnOutliers[] }) {
  const cols: ReadonlyArray<Column<ColumnOutliers>> = [
    { key: 'column', header: 'Column', render: (o) => <span className="font-medium text-fg">{o.column}</span> },
    { key: 'method', header: 'Method', render: (o) => <span className="text-xs text-fg-muted">{outlierMethodLabel(o.method.method, o.method.threshold)}</span> },
    {
      key: 'bounds',
      header: 'Bounds',
      render: (o) => (
        <span className="font-mono text-xs">
          [{fmtNum(o.lower_bound)}, {fmtNum(o.upper_bound)}]
        </span>
      ),
    },
    { key: 'count', header: 'Outliers', align: 'right', render: (o) => o.outlier_count.toLocaleString() },
    { key: 'examples', header: 'Example values', render: (o) => <span className="font-mono text-xs">{o.example_values.map((v) => fmtNum(v)).join(', ') || '—'}</span> },
    { key: 'rows', header: 'Row indices', render: (o) => <IndexList indices={o.outlier_row_indices} truncated={o.indices_truncated} /> },
  ];
  return (
    <div className="flex flex-col gap-2">
      <p className="flex items-center gap-1.5 rounded-md border border-warning/40 bg-warning-soft px-2.5 py-1.5 text-xs text-fg" data-testid="outlier-caveat">
        <TriangleAlert size={13} className="shrink-0 text-warning" aria-hidden="true" />
        {OUTLIER_CAVEAT}
      </p>
      {outliers.length === 0 ? (
        <EmptyState compact title="No numeric columns checked" />
      ) : (
        <Table columns={cols} rows={outliers} rowKey={(o) => o.column} caption="Outliers (statistical, not proof of error)" />
      )}
    </div>
  );
}

export function CorrelationsTab({ matrices }: { matrices: readonly CorrelationMatrix[] }) {
  const methods = matrices.map((m) => m.method);
  const [method, setMethod] = useState<CorrelationMethod | undefined>(methods[0]);
  const current = matrices.find((m) => m.method === method) ?? matrices[0];
  if (!current) return <EmptyState compact title="No correlations computed" description="No correlation method was requested." />;
  if (current.columns.length < 2)
    return <EmptyState compact title="Not enough numeric columns" description="Correlations need at least two numeric columns." />;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Correlation method">
        {matrices.map((m) => (
          <Button key={m.method} size="sm" variant={m.method === current.method ? 'primary' : 'secondary'} aria-pressed={m.method === current.method} onClick={() => setMethod(m.method)}>
            {m.method === 'pearson' ? 'Pearson' : 'Spearman'}
          </Button>
        ))}
        <span className="text-xs text-fg-muted">
          Blue = positive, red = negative, intensity = |coefficient|. n/a = undefined (constant column or fewer than 3 pairs). Hover a cell for the number of
          pairwise-complete pairs. Correlation is not causation.
        </span>
      </div>
      <div className="overflow-auto">
        <CorrelationHeatmap matrix={current} />
      </div>
    </div>
  );
}

function VariantsTab({ groups }: { groups: readonly CategoryVariantGroup[] }) {
  if (groups.length === 0) return <EmptyState compact title="No category variants" description="No values differ only by case or whitespace." />;
  const cols: ReadonlyArray<Column<CategoryVariantGroup>> = [
    { key: 'column', header: 'Column', render: (g) => <span className="font-medium text-fg">{g.column}</span> },
    { key: 'normalized', header: 'Normalised', render: (g) => <span className="font-mono text-xs">{g.normalized}</span> },
    {
      key: 'variants',
      header: 'Variants (count)',
      render: (g) => (
        <span className="font-mono text-xs">
          {g.variants.map((v) => `"${v.value}" (${v.count.toLocaleString()})`).join(' · ')}
        </span>
      ),
    },
  ];
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">Values that become identical after case-folding and whitespace normalisation (heuristic; may be intentional).</p>
      <Table columns={cols} rows={groups} rowKey={(g) => `${g.column}\u0000${g.normalized}`} caption="Category variants" />
    </div>
  );
}

function ThresholdsTab({ thresholds }: { thresholds: Record<string, unknown> }) {
  const entries = Object.entries(thresholds);
  if (entries.length === 0) return <EmptyState compact title="No thresholds reported" />;
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">All thresholds used by this analysis, for reproducibility.</p>
      <KeyValueList items={entries.map(([k, v]) => ({ label: k, value: typeof v === 'string' ? v : JSON.stringify(v), mono: true }))} />
    </div>
  );
}

export function QualityTabs({ report }: { report: DataQualityReport }) {
  const [tab, setTab] = useState<TabId>('findings');
  const items: ReadonlyArray<{ value: TabId; label: string }> = [
    { value: 'findings', label: `Findings (${report.findings.length})` },
    { value: 'columns', label: `Columns (${report.columns.length})` },
    { value: 'missing', label: 'Missing patterns' },
    { value: 'duplicates', label: `Duplicates (${report.duplicates.duplicate_row_count})` },
    { value: 'outliers', label: 'Outliers' },
    { value: 'correlations', label: 'Correlations' },
    { value: 'variants', label: `Category variants (${report.category_variants.length})` },
    { value: 'thresholds', label: 'Thresholds used' },
    { value: 'diagnostics', label: `Diagnostics (${report.diagnostics.length})` },
  ];
  return (
    <Tabs items={items} value={tab} onChange={setTab} label="Data quality report">
      {tab === 'findings' && <FindingsTable findings={report.findings} />}
      {tab === 'columns' && <ColumnsTab columns={report.columns} />}
      {tab === 'missing' && <MissingTab patterns={report.missing_patterns} rowCount={report.row_count} />}
      {tab === 'duplicates' && <DuplicatesTab report={report.duplicates} />}
      {tab === 'outliers' && <OutliersTab outliers={report.outliers} />}
      {tab === 'correlations' && <CorrelationsTab matrices={report.correlations} />}
      {tab === 'variants' && <VariantsTab groups={report.category_variants} />}
      {tab === 'thresholds' && <ThresholdsTab thresholds={report.thresholds} />}
      {tab === 'diagnostics' && <DiagnosticsPanel diagnostics={report.diagnostics} emptyDescription="The analysis reported no errors, warnings or notes." />}
    </Tabs>
  );
}
