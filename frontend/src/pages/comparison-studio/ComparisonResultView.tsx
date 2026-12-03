import { useState } from 'react';

import type { ComparisonReport, FindingsDiff, GraphDiff, MetricComparison, ModelDiff, WorkbookComparisonDetail } from '@/api/comparisonTypes';
import type { AnalysisResult, Finding } from '@/api/resultsTypes';
import type { DatasetComparison, ReviewComparison } from '@/api/types';
import { Badge, Checkbox, Panel } from '@/components/ui';

import {
  FINDING_CLASS_LABELS,
  FINDING_CLASS_ORDER,
  VERDICT_LABELS,
  fmtDiff,
  fmtNumber,
  fmtRel,
  fmtValue,
  verdictTone,
} from './comparisonModel';

const th = 'px-2 py-1 text-left font-medium text-fg-muted';
const td = 'px-2 py-1 align-top';

function yesNoUnknown(v: boolean | null, yes: string, no: string, unknown: string) {
  if (v === null) return <Badge tone="warning">{unknown}</Badge>;
  return v ? <Badge tone="success">{yes}</Badge> : <Badge tone="warning">{no}</Badge>;
}

function ProvenanceChecks({ m }: { m: MetricComparison }) {
  const p = m.provenance;
  return (
    <section aria-label="Comparability checks" className="flex flex-col gap-2 text-xs">
      <div className="flex flex-wrap gap-2" data-testid="provenance-flags">
        {yesNoUnknown(p.data_identical, 'Same input data', 'Different input data', 'Input data identity unknown')}
        {p.runs_identical ? <Badge tone="info">Identical inputs, parameters and seed</Badge> : <Badge tone="neutral">Different runs</Badge>}
        {(p.engines_differ || p.engine_versions_differ) && <Badge tone="warning">Engines or versions differ</Badge>}
        {p.seeds_differ && <Badge tone={p.simulated_metrics ? 'danger' : 'warning'}>Seeds differ{p.simulated_metrics ? ' (simulated metrics)' : ''}</Badge>}
        {p.non_deterministic_sides.length > 0 && <Badge tone="warning">Not deterministic: side {p.non_deterministic_sides.join(', ')}</Badge>}
        {(p.modules_differ || p.kinds_differ) && <Badge tone="warning">Different kinds of analysis</Badge>}
        {p.statuses_differ && <Badge tone="warning">Statuses differ</Badge>}
        {p.qualities_differ && <Badge tone="warning">Quality labels differ</Badge>}
      </div>
      {p.parameter_differences.length > 0 && (
        <table className="w-full text-xs" aria-label="Parameter differences">
          <thead>
            <tr className="border-b border-line">
              <th className={th}>Parameter</th>
              {m.sides.map((s) => (
                <th key={s.index} className={th}>
                  {s.index === 0 ? 'Baseline' : `Side ${s.index}`}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.parameter_differences.map((d) => (
              <tr key={d.path} className="border-b border-line/50">
                <td className={`${td} font-mono`}>{d.path}</td>
                {d.values.map((v, i) => (
                  <td key={i} className={`${td} font-mono`}>
                    {v ?? 'not set'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {p.parameter_differences_truncated && <p className="text-fg-subtle">More parameters differ than are listed.</p>}
    </section>
  );
}

function MetricsTable({ m }: { m: MetricComparison }) {
  const [onlyDiffs, setOnlyDiffs] = useState(false);
  const rows = onlyDiffs ? m.rows.filter((r) => r.deltas.some((d) => d.verdict !== 'same')) : m.rows;
  const others = m.sides.slice(1);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3 text-xs text-fg-muted">
        <span data-testid="metric-counts">
          {m.counts.metrics ?? 0} metrics · {m.counts.better ?? 0} better · {m.counts.worse ?? 0} worse · {m.counts.same ?? 0} same · {m.counts.changed ?? 0} changed ·{' '}
          {m.counts.not_comparable ?? 0} not comparable · {m.counts.not_computable ?? 0} not computable
        </span>
        <Checkbox checked={onlyDiffs} onChange={setOnlyDiffs} label="Only differences" />
      </div>
      <div className="max-h-[32rem] overflow-auto">
        <table className="w-full text-xs" aria-label="Metric comparison">
          <thead className="sticky top-0 bg-surface">
            <tr className="border-b border-line">
              <th className={th}>Metric</th>
              <th className={th}>Unit · basis</th>
              <th className={th}>Baseline</th>
              {others.map((s) => (
                <th key={s.index} className={th} colSpan={4}>
                  Side {s.index}: {s.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} className="border-b border-line/50" data-testid={`metric-row-${r.key}`}>
                <td className={td}>
                  <span className="text-fg">{r.label}</span>
                  <span className="block font-mono text-[11px] text-fg-subtle">{r.key}</span>
                </td>
                <td className={`${td} text-fg-muted`}>
                  {r.unit ?? 'no unit'} · {r.basis ?? '–'}
                  {r.direction !== 'neutral' && <span className="block text-fg-subtle">{r.direction === 'higher_is_better' ? 'higher is better' : 'lower is better'}</span>}
                </td>
                <td className={`${td} tabular-nums`}>{fmtValue(r.values[0] ?? null, r.present[0])}</td>
                {r.deltas.map((d) => (
                  <DeltaCells key={d.side} value={fmtValue(r.values[d.side] ?? null, r.present[d.side])} d={d} />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="text-xs text-fg-subtle">No metric differs from the baseline.</p>}
      {m.rows_truncated && <p className="text-xs text-warning">Only the first {m.rows.length} metric keys were compared.</p>}
      <p className="text-[11px] text-fg-subtle">Numbers are equal under {m.tolerance}. The relative difference is relative to the absolute baseline value.</p>
    </div>
  );
}

function DeltaCells({ value, d }: { value: string; d: MetricComparison['rows'][number]['deltas'][number] }) {
  return (
    <>
      <td className={`${td} tabular-nums`}>{value}</td>
      <td className={`${td} tabular-nums`}>{fmtDiff(d.abs_diff)}</td>
      <td className={`${td} tabular-nums`}>{fmtRel(d.rel_diff)}</td>
      <td className={td}>
        <Badge tone={verdictTone(d.verdict)}>{VERDICT_LABELS[d.verdict]}</Badge>
        {d.reason && <span className="mt-0.5 block max-w-xs text-[11px] text-fg-subtle">{d.reason}</span>}
      </td>
    </>
  );
}

function DatasetDetail({ d }: { d: DatasetComparison }) {
  return (
    <section aria-label="Dataset differences" className="flex flex-col gap-2 text-xs">
      <p>
        Columns added: {d.columns_added.length ? d.columns_added.join(', ') : 'none'} · removed: {d.columns_removed.length ? d.columns_removed.join(', ') : 'none'} · type changes:{' '}
        {d.type_changes.length ? d.type_changes.map((t) => `${t.column} (${t.baseline_type} → ${t.current_type})`).join(', ') : 'none'}
      </p>
      <table className="w-full" aria-label="Distribution tests">
        <thead>
          <tr className="border-b border-line">
            <th className={th}>Column</th>
            <th className={th}>Test</th>
            <th className={th}>Statistic</th>
            <th className={th}>p</th>
            <th className={th}>PSI</th>
            <th className={th}>Note</th>
          </tr>
        </thead>
        <tbody>
          {d.drift.map((x) => (
            <tr key={x.column} className="border-b border-line/50">
              <td className={td}>{x.column}</td>
              <td className={td}>{x.test}</td>
              <td className={`${td} tabular-nums`}>{x.statistic === null ? '–' : fmtNumber(x.statistic)}</td>
              <td className={`${td} tabular-nums`}>
                {x.p_value === null ? '–' : fmtNumber(x.p_value)}
                {x.p_value !== null && x.p_value < d.alpha && <Badge tone="warning">p &lt; {d.alpha}</Badge>}
              </td>
              <td className={`${td} tabular-nums`}>{x.psi == null ? '–' : fmtNumber(x.psi)}</td>
              <td className={`${td} text-fg-subtle`}>{x.note ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function WorkbookDetail({ w }: { w: WorkbookComparisonDetail }) {
  const c = w.cells;
  const f = w.formula_diff;
  return (
    <section aria-label="Workbook differences" className="flex flex-col gap-3 text-xs">
      <p data-testid="formula-diff-summary">
        Workbook X-Ray formula diff: {f.formulas_added} added, {f.formulas_removed} removed, {f.formulas_changed} changed · sheets added {f.sheets_added.join(', ') || 'none'}, removed{' '}
        {f.sheets_removed.join(', ') || 'none'}
      </p>
      <table className="w-full" aria-label="Sheets">
        <thead>
          <tr className="border-b border-line">
            {['Sheet', 'Cells', 'Values changed', 'Formulas changed', 'Added', 'Removed', 'Type changed', 'Unknown values', 'Truncated'].map((h) => (
              <th key={h} className={th}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {c.sheets.map((s) => (
            <tr key={s.sheet} className="border-b border-line/50">
              <td className={td}>
                {s.sheet}
                {!s.in_left && ' (new)'}
                {!s.in_right && ' (removed)'}
              </td>
              <td className={td}>{s.cells_compared}</td>
              <td className={td}>{s.values_changed}</td>
              <td className={td}>{s.formulas_changed}</td>
              <td className={td}>{s.added}</td>
              <td className={td}>{s.removed}</td>
              <td className={td}>{s.type_changed}</td>
              <td className={td}>{s.unknown}</td>
              <td className={td}>{s.left_truncated || s.right_truncated ? 'yes' : 'no'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {c.sheets.filter((s) => s.row_alignment?.computed && (s.row_alignment.inserted_rows.length || s.row_alignment.deleted_rows.length || s.row_alignment.moved_rows.length)).map((s) => {
        const al = s.row_alignment!;
        return (
          <p key={`al-${s.sheet}`} data-testid="row-alignment">
            {s.sheet}: rows inserted {al.inserted_rows.join(', ') || 'none'} · deleted {al.deleted_rows.join(', ') || 'none'} · moved{' '}
            {al.moved_rows.map((m) => `${m.left_row}→${m.right_row}`).join(', ') || 'none'} · {al.shifted_rows} row(s) only shifted ({al.cells_explained_by_shift} cell changes explained)
            {al.ambiguous_rows ? ` · ${al.ambiguous_rows} repeated row(s) not placed` : ''}
          </p>
        );
      })}
      <div className="max-h-96 overflow-auto">
        <table className="w-full" aria-label="Cell changes">
          <thead className="sticky top-0 bg-surface">
            <tr className="border-b border-line">
              {['Sheet', 'Cell', 'Change', 'Baseline value', 'Baseline formula', 'Current value', 'Current formula', 'Difference'].map((h) => (
                <th key={h} className={th}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {c.changes.map((x) => (
              <tr key={`${x.sheet}!${x.cell}`} className="border-b border-line/50">
                <td className={td}>{x.sheet}</td>
                <td className={`${td} font-mono`}>{x.cell}</td>
                <td className={td}>{x.change.replace(/_/g, ' ')}</td>
                <td className={td}>{x.left.value_known ? (x.left.value ?? 'empty') : 'unknown'}</td>
                <td className={`${td} font-mono`}>{x.left.formula ?? ''}</td>
                <td className={td}>{x.right.value_known ? (x.right.value ?? 'empty') : 'unknown'}</td>
                <td className={`${td} font-mono`}>{x.right.formula ?? ''}</td>
                <td className={`${td} tabular-nums`}>{fmtDiff(x.numeric_diff)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {c.changes_truncated && (
        <p className="text-warning">
          {c.changes_total} changed cells; the first {c.changes.length} are listed.
        </p>
      )}
      <ul className="list-disc pl-5 text-fg-subtle">
        {c.diagnostics.map((d) => (
          <li key={d.code}>{d.message}</li>
        ))}
      </ul>
    </section>
  );
}

function ReviewsDetail({ r }: { r: ReviewComparison }) {
  return (
    <section aria-label="Review pairs" className="flex flex-col gap-2 text-xs">
      <p className="text-fg-subtle">Reviewer claims are shown as plain, unverified text.</p>
      <table className="w-full">
        <thead>
          <tr className="border-b border-line">
            {['Review A claim', 'Review B claim', 'Basis', 'Status'].map((h) => (
              <th key={h} className={th}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {r.pairs.map((p) => (
            <tr key={`${p.a.key}:${p.b.key}`} className="border-b border-line/50">
              <td className={td}>{p.a.claim}</td>
              <td className={td}>{p.b.claim}</td>
              <td className={td}>{p.basis.replace(/_/g, ' ')}</td>
              <td className={td}>{p.status.replace(/_/g, ' ')}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Only in A: {r.only_in_a.length} · only in B: {r.only_in_b.length}
      </p>
    </section>
  );
}

function FindingsDiffView({ diffs }: { diffs: FindingsDiff[] }) {
  return (
    <div className="flex flex-col gap-3 text-xs" data-testid="findings-diff">
      {diffs.map((d) => (
        <div key={d.side_index} className="flex flex-col gap-1">
          <p className="font-medium text-fg">
            Side {d.side_index}: {d.counts.new} new ({d.counts.new_high} high or critical), {d.counts.removed} no longer reported, {d.counts.severity_changed} severity changed, {d.counts.persisting} unchanged
          </p>
          <ul className="list-disc pl-5">
            {d.new.map((c) => <li key={`n-${c.current!.id}`} className="text-warning">new · {c.current!.severity} · {c.current!.id}: {c.current!.statement}</li>)}
            {d.removed.map((c) => <li key={`r-${c.baseline!.id}`} className="text-fg-muted">removed · {c.baseline!.severity} · {c.baseline!.id}: {c.baseline!.statement}</li>)}
            {d.severity_changed.map((c) => <li key={`s-${c.current!.id}`}>{c.change.replace('_', ' ')} · {c.baseline!.severity} → {c.current!.severity} · {c.current!.id} (paired by {c.basis.replace(/_/g, ' ')})</li>)}
          </ul>
        </div>
      ))}
    </div>
  );
}

function GraphDiffView({ g }: { g: GraphDiff }) {
  if (!g.comparable) return <p className="text-xs text-warning" data-testid="graph-diff">{g.reason}</p>;
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="graph-diff">
      <p>{g.counts.edges_added} edge(s) added, {g.counts.edges_removed} removed, {g.counts.edges_changed} changed · {g.counts.nodes_added} node(s) added, {g.counts.nodes_removed} removed</p>
      {g.reason && <p className="text-warning">{g.reason}</p>}
      <table className="w-full" aria-label="Relationship changes">
        <thead><tr className="border-b border-line">{['Change', 'From', 'To', 'Kind', 'Weight', 'Count'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
        <tbody>
          {g.edges.slice(0, 500).map((e) => (
            <tr key={`${e.source}->${e.target}`} className="border-b border-line/50">
              <td className={td}>{e.change}</td><td className={`${td} font-mono`}>{e.source}</td><td className={`${td} font-mono`}>{e.target}</td>
              <td className={td}>{e.change === 'changed' && e.kind_before !== e.kind_after ? `${e.kind_before} → ${e.kind_after}` : (e.kind_after ?? e.kind_before)}</td>
              <td className={td}>{e.change === 'changed' ? `${e.weight_before ?? '—'} → ${e.weight_after ?? '—'}` : (e.weight_after ?? e.weight_before ?? '—')}</td>
              <td className={td}>{e.change === 'changed' ? `${e.count_before} → ${e.count_after}` : (e.count_after ?? e.count_before)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModelDiffView({ d }: { d: ModelDiff }) {
  if (!d.comparable) return <p className="text-xs text-warning" data-testid="model-diff">{d.reason}</p>;
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="model-diff">
      <p>{d.change_count} difference(s){Object.keys(d.sections).length ? `: ${Object.entries(d.sections).map(([k, v]) => `${k} ${v}`).join(', ')}` : ''}</p>
      <table className="w-full" aria-label="Model changes">
        <thead><tr className="border-b border-line">{['Part', 'Change', 'Before', 'After'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
        <tbody>
          {d.changes.slice(0, 500).map((c) => (
            <tr key={c.path} className="border-b border-line/50">
              <td className={`${td} font-mono`}>{c.path}</td><td className={td}>{c.change}</td>
              <td className={`${td} font-mono`}>{c.before ?? ''}</td><td className={`${td} font-mono`}>{c.after ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FindingsByClass({ findings }: { findings: Finding[] }) {
  const groups = FINDING_CLASS_ORDER.map((cls) => ({ cls, items: findings.filter((f) => f.finding_class === cls) })).filter((g) => g.items.length > 0);
  return (
    <div className="flex flex-col gap-3">
      {groups.map((g) => (
        <section key={g.cls} aria-label={FINDING_CLASS_LABELS[g.cls]} className="flex flex-col gap-1">
          <h4 className="text-xs font-semibold text-fg">{FINDING_CLASS_LABELS[g.cls]}</h4>
          <ul className="flex flex-col gap-1 text-xs">
            {g.items.map((f) => (
              <li key={f.id} className="flex gap-2">
                <Badge tone={f.severity === 'high' || f.severity === 'critical' ? 'danger' : f.severity === 'medium' ? 'warning' : 'neutral'}>{f.severity}</Badge>
                <span className="text-fg-muted">{f.statement}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function ComparisonResultView({ result, report }: { result: AnalysisResult; report: ComparisonReport }) {
  const m = report.metrics;
  return (
    <div className="flex flex-col gap-3" data-testid="comparison-result">
      <Panel title={report.title} subtitle={`${result.id} · ${new Date(result.created_at).toLocaleString()}`} actions={<Badge tone={result.status === 'completed' ? 'success' : 'warning'}>{result.status}</Badge>}>
        <div className="flex flex-col gap-3">
          <p className="text-sm text-fg" data-testid="comparison-summary">
            {report.summary}
          </p>
          {m && (
            <ol className="flex flex-col gap-0.5 text-xs text-fg-muted" aria-label="Compared sides">
              {m.sides.map((s) => (
                <li key={s.index}>
                  <span className="font-medium text-fg">{s.index === 0 ? 'Baseline' : `Side ${s.index}`}:</span> {s.label} · {s.module}/{s.kind} · {s.status}
                  {s.quality ? ` · ${s.quality}` : ''} · {s.engine} {s.engine_version}
                  {s.seed !== null ? ` · seed ${s.seed}` : ''}
                </li>
              ))}
            </ol>
          )}
          {m && <ProvenanceChecks m={m} />}
        </div>
      </Panel>
      {m && (
        <Panel title="Metrics side by side" subtitle="Each side against the baseline; mismatches say why they are not comparable">
          <MetricsTable m={m} />
        </Panel>
      )}
      {report.dataset && (
        <Panel title="Schema and distributions">
          <DatasetDetail d={report.dataset} />
        </Panel>
      )}
      {report.workbook && (
        <Panel title="Cells and formulas">
          <WorkbookDetail w={report.workbook} />
        </Panel>
      )}
      {report.graph && (
        <Panel title="Relationship changes" subtitle="Nodes matched by id; edges by their two ends">
          <GraphDiffView g={report.graph} />
        </Panel>
      )}
      {report.model && (
        <Panel title="Model differences" subtitle="List items matched by id or name; names, descriptions and versions are not compared">
          <ModelDiffView d={report.model} />
        </Panel>
      )}
      {report.findings_diff && report.findings_diff.some((d) => d.counts.new || d.counts.removed || d.counts.severity_changed) && (
        <Panel title="New and removed findings" subtitle="Paired by finding id, else by class and evidence; never by wording">
          <FindingsDiffView diffs={report.findings_diff} />
        </Panel>
      )}
      {report.reviews && (
        <Panel title="Review finding pairs">
          <ReviewsDetail r={report.reviews} />
        </Panel>
      )}
      <Panel title="Findings" subtitle="Grouped by class">
        <FindingsByClass findings={result.findings} />
      </Panel>
      <Panel title="Provenance">
        <div className="flex flex-col gap-1 text-xs text-fg-muted">
          <p>
            Engine {result.provenance.engine} {result.provenance.engine_version} · deterministic: {result.provenance.deterministic ? 'yes' : 'no'}
          </p>
          <ul className="list-disc pl-5" aria-label="Compared inputs">
            {result.provenance.inputs.map((i) => (
              <li key={`${i.kind}:${i.ref}`}>
                {i.kind} <span className="font-mono">{i.ref}</span>
                {i.label ? ` · ${i.label}` : ''}
                {i.fingerprint ? <span className="font-mono text-fg-subtle"> · {i.fingerprint.slice(0, 16)}…</span> : ' · no fingerprint'}
              </li>
            ))}
          </ul>
          {report.notes.map((n) => (
            <p key={n} className="text-fg-subtle">
              {n}
            </p>
          ))}
        </div>
      </Panel>
    </div>
  );
}
