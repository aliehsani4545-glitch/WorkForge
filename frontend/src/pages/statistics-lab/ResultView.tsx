/** Renders one stored statistics result: envelope (results index) + StatisticsReport payload. */
import { AlertTriangle, Info } from 'lucide-react';

import type { AnalysisResult } from '@/api/resultsTypes';
import type { AssumptionStatus, QualityContext, ReportFinding, ResultTable, StatisticsReport, TestResult } from '@/api/statisticsTypes';
import { Badge, Panel, type BadgeTone } from '@/components/ui';

import { StatChart } from './StatCharts';
import { fmt, fmtCell, fmtP } from './statsModel';

const STATUS_TONE: Record<string, BadgeTone> = { completed: 'success', partial: 'warning', not_computable: 'danger' };
const ASSUMPTION_TONE: Record<AssumptionStatus, BadgeTone> = { met: 'success', violated: 'danger', questionable: 'warning', not_checked: 'neutral' };
const CLASS_ORDER: ReportFinding['finding_class'][] = ['limitation', 'inference', 'calculation', 'fact', 'assumption'];
const CLASS_LABEL: Record<ReportFinding['finding_class'], string> = {
  fact: 'Facts',
  calculation: 'Calculations',
  inference: 'Inferences',
  assumption: 'Assumptions',
  limitation: 'Limitations and warnings',
};
const SEV_TONE: Record<string, BadgeTone> = { critical: 'danger', high: 'danger', medium: 'warning', low: 'neutral', info: 'info' };

export function DataTable({ table }: { table: ResultTable }) {
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-xs font-semibold text-fg">{table.title}</h3>
      {table.rows.length === 0 ? (
        <p className="text-xs text-fg-subtle">No rows.</p>
      ) : (
        <div className="max-h-96 overflow-auto rounded border border-line">
          <table className="w-full border-collapse text-[12px]" aria-label={table.title}>
            <thead className="sticky top-0 bg-surface-2">
              <tr>
                {table.columns.map((c) => (
                  <th key={c.key} scope="col" className={`border-b border-line px-2 py-1 font-semibold text-fg-subtle ${c.kind === 'text' ? 'text-left' : 'text-right'}`}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i} className="border-b border-line/60 last:border-0">
                  {table.columns.map((c) => (
                    <td key={c.key} className={`px-2 py-1 ${c.kind === 'text' ? 'text-left text-fg' : 'text-right font-mono tabular-nums text-fg'}`}>
                      {fmtCell(r[c.key], c.kind)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {table.note && <p className="text-[11px] text-fg-subtle">{table.note}</p>}
    </div>
  );
}

export function TestCard({ test }: { test: TestResult }) {
  const p = test.p_adjusted ?? test.p_value;
  return (
    <article className="flex flex-col gap-2 rounded-md border border-line p-3" data-testid="test-card" aria-label={test.name}>
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-[13px] font-semibold text-fg">{test.name}</h3>
        {test.recommended && <Badge tone="accent">recommended</Badge>}
        <Badge tone={test.significant === null ? 'neutral' : test.significant ? 'warning' : 'neutral'}>
          {test.significant === null ? 'p not computable' : test.significant ? `significant at α = ${test.alpha}` : `not significant at α = ${test.alpha}`}
        </Badge>
      </header>
      <p className="text-xs text-fg-muted">H0: {test.null_hypothesis}</p>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-subtle">{test.statistic_name}</dt>
          <dd className="font-mono text-fg">{fmt(test.statistic)}{test.df !== null ? ` (df ${fmt(test.df, 4)}${test.df2 !== null ? `, ${fmt(test.df2, 4)}` : ''})` : ''}</dd>
        </div>
        <div>
          <dt className="text-fg-subtle">{test.p_adjusted !== null ? `p (adjusted, ${test.adjustment})` : 'p-value'}</dt>
          <dd className="font-mono text-fg" data-testid="test-p">{fmtP(p)}</dd>
        </div>
        {test.estimate_name && (
          <div>
            <dt className="text-fg-subtle">{test.estimate_name}</dt>
            <dd className="font-mono text-fg">
              {fmt(test.estimate)}
              {test.ci_low !== null && ` [${fmt(test.ci_low)}, ${fmt(test.ci_high)}]`}
            </dd>
          </div>
        )}
        {test.effect_size_name && (
          <div>
            <dt className="text-fg-subtle">{test.effect_size_name}</dt>
            <dd className="font-mono text-fg">
              {fmt(test.effect_size, 3)}
              {test.effect_size_magnitude && <span className="ml-1 font-sans text-fg-muted">({test.effect_size_magnitude})</span>}
            </dd>
          </div>
        )}
      </dl>
      <p className="text-xs text-fg">{test.interpretation}</p>
      {test.assumptions.length > 0 && (
        <ul className="flex flex-col gap-1" aria-label={`Assumptions of ${test.name}`}>
          {test.assumptions.map((a, i) => (
            <li key={i} className="flex items-start gap-2 text-xs" data-testid="assumption">
              <Badge tone={ASSUMPTION_TONE[a.status]}>{a.status.replace('_', ' ')}</Badge>
              <span className="text-fg-muted">
                <span className="font-medium text-fg">{a.assumption}.</span> {a.detail}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-[11px] text-fg-subtle">Method: {test.method} · n = {test.n}</p>
    </article>
  );
}

export function QualityContextNote({ qc }: { qc: QualityContext }) {
  const warn = qc.available && (qc.stale || qc.relevant_findings.some((f) => f.severity !== 'low'));
  return (
    <div className={`flex flex-col gap-1 rounded-md border p-2 text-xs ${warn ? 'border-warning bg-warning-soft' : 'border-line bg-surface-2'}`} data-testid="result-quality-context">
      <p className="flex items-center gap-1.5 font-medium text-fg">
        {warn ? <AlertTriangle size={13} aria-hidden="true" className="text-warning" /> : <Info size={13} aria-hidden="true" className="text-info" />}
        Data quality context {qc.quality_id ? `(${qc.quality_id})` : ''}
      </p>
      <p className="text-fg-muted">{qc.note}</p>
      {qc.relevant_findings.length > 0 && (
        <ul className="list-disc pl-5 text-fg-muted">
          {qc.relevant_findings.slice(0, 8).map((f, i) => (
            <li key={i}>
              <span className="font-medium">{f.severity}</span> · {f.claim}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Findings({ findings }: { findings: ReportFinding[] }) {
  return (
    <div className="flex flex-col gap-3" data-testid="findings">
      {CLASS_ORDER.map((cls) => {
        const list = findings.filter((f) => f.finding_class === cls);
        if (list.length === 0) return null;
        return (
          <section key={cls} className="flex flex-col gap-1" aria-label={CLASS_LABEL[cls]}>
            <h3 className="text-xs font-semibold text-fg">{CLASS_LABEL[cls]}</h3>
            <ul className="flex flex-col gap-1">
              {list.map((f) => (
                <li key={f.id} className="flex items-start gap-2 text-xs" data-testid={`finding-${cls}`}>
                  <Badge tone={SEV_TONE[f.severity] ?? 'neutral'}>{f.severity}</Badge>
                  <span className="text-fg">{f.statement}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

export function ResultView({ result, report }: { result: AnalysisResult; report: StatisticsReport }) {
  const prov = result.provenance;
  return (
    <div className="flex flex-col gap-3" data-testid="statistics-result">
      <Panel
        title={report.title}
        subtitle={`${report.file_name} · ${report.table_id} · ${report.row_count.toLocaleString()} rows · ${new Date(result.created_at).toLocaleString()}`}
        actions={<Badge tone={STATUS_TONE[report.status] ?? 'neutral'}>{report.status.replace('_', ' ')}</Badge>}
      >
        <div className="flex flex-col gap-2">
          <p className="text-[13px] text-fg" data-testid="result-summary">{report.summary}</p>
          {report.status_explanation && <p className="text-xs text-warning">{report.status_explanation}</p>}
          <QualityContextNote qc={report.quality_context} />
          {report.variables.length > 0 && (
            <p className="text-xs text-fg-muted" data-testid="variables-used">
              {report.variables
                .map((v) => `${v.name} (${v.role}): ${v.used} of ${v.total} used${v.missing ? `, ${v.missing} missing` : ''}${v.non_numeric ? `, ${v.non_numeric} non-numeric` : ''}${v.non_finite ? `, ${v.non_finite} NaN/inf` : ''}`)
                .join(' · ')}
            </p>
          )}
          <p className="text-[11px] text-fg-subtle">
            Result {result.id} · engine {prov.engine} {prov.engine_version} · deterministic · file SHA-256 {report.sha256.slice(0, 12)}… · input fingerprint{' '}
            {prov.input_fingerprint.slice(0, 12)}…
          </p>
        </div>
      </Panel>

      {report.tests.length > 0 && (
        <Panel title="Tests" subtitle="Each test lists its assumptions and whether they were checked">
          <div className="grid gap-2 xl:grid-cols-2">
            {report.tests.map((t) => (
              <TestCard key={t.id} test={t} />
            ))}
          </div>
        </Panel>
      )}

      {report.charts.length > 0 && (
        <Panel title="Charts" subtitle="Drawn from the analysed data">
          <div className="grid gap-4 xl:grid-cols-2">
            {report.charts.map((c) => (
              <StatChart key={c.id} chart={c} />
            ))}
          </div>
        </Panel>
      )}

      {report.tables.length > 0 && (
        <Panel title="Tables">
          <div className="flex flex-col gap-4">
            {report.tables.map((t) => (
              <DataTable key={t.id} table={t} />
            ))}
          </div>
        </Panel>
      )}

      <Panel title="Interpretation and limitations" subtitle="Findings classed as fact, calculation, inference, assumption or limitation">
        <Findings findings={report.findings} />
      </Panel>

      <Panel title="Methodology">
        <ul className="list-disc pl-5 text-xs text-fg-muted" data-testid="methodology">
          {report.methodology.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      </Panel>

      {result.metrics.length > 0 && (
        <Panel title={`Metrics (${result.metrics.length})`} subtitle="Stable keys for Comparison Studio">
          <details>
            <summary className="cursor-pointer text-xs text-fg-muted">Show metric keys and values</summary>
            <div className="mt-2 max-h-80 overflow-auto">
              <table className="w-full text-[12px]" aria-label="Metrics">
                <tbody>
                  {result.metrics.map((m) => (
                    <tr key={m.key} className="border-b border-line/60">
                      <td className="px-2 py-0.5 font-mono text-fg-muted">{m.key}</td>
                      <td className="px-2 py-0.5 text-fg">{m.label}</td>
                      <td className="px-2 py-0.5 text-right font-mono text-fg">{fmt(m.value)}</td>
                      <td className="px-2 py-0.5 text-fg-subtle">{m.basis}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </Panel>
      )}
    </div>
  );
}
