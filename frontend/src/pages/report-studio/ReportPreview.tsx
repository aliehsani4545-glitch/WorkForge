import { AlertTriangle } from 'lucide-react';

import type { FindingGroup, ResolvedMethodologySection, ResolvedProvenance, ResolvedReport, ResolvedResultSection, ResolvedResultsTableSection } from '@/api/reportsTypes';
import { Badge } from '@/components/ui';

import { CLASS_TONES } from './reportModel';

/** All text below is rendered as React text (never as HTML): report text and finding statements stay plain text. */

function MissingBlock({ resultId, reason }: { resultId: string; reason: string | null }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-danger bg-danger-soft p-2 text-xs text-danger" data-testid="missing-result">
      <AlertTriangle size={14} aria-hidden="true" className="mt-0.5 shrink-0" />
      <p>
        <span className="font-semibold">Missing result {resultId}.</span> {reason}
      </p>
    </div>
  );
}

function ProvenanceTable({ p }: { p: ResolvedProvenance }) {
  const rows: [string, string][] = [
    ['Engine', `${p.engine} ${p.engine_version}`],
    ['Deterministic', p.deterministic ? 'yes' : 'no'],
    ['Seed', p.seed === null ? 'none' : String(p.seed)],
    ['Input fingerprint', p.input_fingerprint],
    ['Parameters', p.parameters_text],
    ...p.inputs.map((i, n): [string, string] => [`Input ${n + 1}`, `${i.kind}: ${i.ref}${i.label ? ` (${i.label})` : ''}${i.fingerprint ? `; ${i.fingerprint}` : '; no fingerprint recorded'}`]),
  ];
  return (
    <table className="w-full table-fixed border-collapse text-xs" aria-label="Provenance">
      <tbody>
        {rows.map(([k, v]) => (
          <tr key={k} className="border-b border-line">
            <th scope="row" className="w-36 py-1 pr-2 text-left font-medium text-fg-muted align-top">
              {k}
            </th>
            <td className="py-1 font-mono break-all text-fg">{v}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FindingGroups({ groups }: { groups: FindingGroup[] }) {
  if (groups.length === 0) return <p className="text-xs text-fg-subtle">This result records no findings.</p>;
  return (
    <div className="flex flex-col gap-2">
      {groups.map((g) => (
        <section key={g.finding_class} aria-label={`${g.label} findings`} data-testid={`finding-group-${g.finding_class}`} className="rounded-md border border-line p-2">
          <div className="flex items-center gap-2">
            <Badge tone={CLASS_TONES[g.finding_class]}>{g.label}</Badge>
            <span className="text-xs text-fg-subtle">{g.description}</span>
          </div>
          <ul className="mt-1 list-disc pl-5 text-xs text-fg">
            {g.findings.map((f) => (
              <li key={f.id}>
                <span className="text-fg-subtle">[{f.severity}]</span> {f.statement}
                {f.evidence.length > 0 && <span className="text-fg-subtle"> Evidence: {f.evidence.join('; ')}</span>}
              </li>
            ))}
          </ul>
          {g.omitted > 0 && <p className="text-xs text-fg-subtle">{g.omitted} more omitted.</p>}
        </section>
      ))}
    </div>
  );
}

function ResultBlock({ s }: { s: ResolvedResultSection }) {
  if (s.missing || !s.result) return <MissingBlock resultId={s.result_id} reason={s.missing_reason} />;
  const r = s.result;
  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-fg-muted">
        {r.id} · {r.module} / {r.kind} · <Badge tone={r.status === 'completed' ? 'success' : 'warning'}>{r.status}</Badge>
        {r.quality && <> · {r.quality}</>}
        {r.status_explanation && <> · {r.status_explanation}</>}
      </p>
      {r.summary && <p className="text-xs text-fg">{r.summary}</p>}
      {s.include_metrics && (
        <table className="w-full border-collapse text-xs" aria-label={`Metrics of ${r.id}`}>
          <thead>
            <tr className="border-b border-line-strong text-left text-fg-muted">
              <th className="py-1 pr-2 font-medium">Metric</th>
              <th className="py-1 pr-2 font-medium">Value</th>
              <th className="py-1 pr-2 font-medium">Unit</th>
              <th className="py-1 pr-2 font-medium">Basis</th>
            </tr>
          </thead>
          <tbody>
            {s.metrics.map((m) => (
              <tr key={m.key} className="border-b border-line">
                <td className="py-1 pr-2">{m.label}</td>
                <td className="py-1 pr-2 tabular-nums">{m.computable ? m.display : <span className="text-warning">not computable: {m.not_computable_reason}</span>}</td>
                <td className="py-1 pr-2">{m.unit ?? 'no unit'}</td>
                <td className="py-1 pr-2">{m.basis}</td>
              </tr>
            ))}
            {s.metrics.length === 0 && (
              <tr>
                <td colSpan={4} className="py-1 text-fg-subtle">
                  No metrics.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      )}
      {s.metrics_omitted > 0 && <p className="text-xs text-fg-subtle">{s.metrics_omitted} more rows omitted.</p>}
      {s.include_findings && <FindingGroups groups={s.finding_groups} />}
      {s.include_provenance && s.provenance && <ProvenanceTable p={s.provenance} />}
    </div>
  );
}

function ComparisonBlock({ s }: { s: ResolvedResultsTableSection }) {
  const shown = s.rows.filter((r) => r.comparable);
  const notShown = s.rows.filter((r) => !r.comparable);
  return (
    <div className="flex flex-col gap-2 text-xs">
      {shown.length > 0 && (
        <table className="w-full border-collapse" aria-label="Results side by side">
          <thead>
            <tr className="border-b border-line-strong text-left text-fg-muted">
              <th className="py-1 pr-2 font-medium">Metric</th>
              <th className="py-1 pr-2 font-medium">Unit</th>
              <th className="py-1 pr-2 font-medium">Basis</th>
              {s.columns.map((c) => (
                <th key={c.result_id} className="py-1 pr-2 font-medium" title={c.result_id}>
                  {c.title ?? `${c.result_id} (missing)`}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.key} className="border-b border-line">
                <td className="py-1 pr-2">{r.label}</td>
                <td className="py-1 pr-2">{r.unit ?? 'no unit'}</td>
                <td className="py-1 pr-2">{r.basis}</td>
                {r.cells.map((c, i) => (
                  <td key={i} className="py-1 pr-2 tabular-nums">
                    {c.display}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {notShown.length > 0 && (
        <div data-testid="not-compared">
          <p className="font-medium text-fg-muted">Not shown side by side</p>
          <ul className="list-disc pl-5">
            {notShown.map((r) => (
              <li key={r.key}>
                {r.label} ({r.key}): {r.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
      {s.rows_omitted > 0 && <p className="text-fg-subtle">{s.rows_omitted} more rows omitted.</p>}
      {s.notes.map((n) => (
        <p key={n} className="rounded-md border border-warning bg-warning-soft p-2 text-warning">
          {n}
        </p>
      ))}
    </div>
  );
}

function MethodologyBlock({ s }: { s: ResolvedMethodologySection }) {
  return (
    <div className="flex flex-col gap-2 text-xs">
      {s.entries.map((e) => (
        <div key={e.result_id} className="rounded-md border border-line p-2">
          <p className="font-medium text-fg">
            {e.title} <span className="font-mono text-fg-subtle">{e.result_id}</span>
          </p>
          <p className="text-fg-muted">
            {e.module} / {e.kind} · {e.status} · {new Date(e.created_at).toLocaleString()}
          </p>
          <ProvenanceTable p={e.provenance} />
        </div>
      ))}
      {s.missing_result_ids.map((id) => (
        <MissingBlock key={id} resultId={id} reason="No methodology can be given for it." />
      ))}
      {s.notes.map((n) => (
        <p key={n} className="text-fg-subtle">
          {n}
        </p>
      ))}
    </div>
  );
}

export function ReportPreview({ report }: { report: ResolvedReport }) {
  return (
    <article className="flex flex-col gap-3" aria-label="Report preview" data-testid="report-preview">
      <header>
        <h3 className="text-base font-semibold text-fg">{report.report.title}</h3>
        {report.report.description && <p className="text-xs whitespace-pre-wrap text-fg">{report.report.description}</p>}
        <p className="text-xs text-fg-subtle">
          {report.project_name} · audience: {report.report.audience || 'not stated'} · version {report.report.version} · {report.included_result_ids.length} result(s)
          {report.missing_result_ids.length > 0 && `, ${report.missing_result_ids.length} missing`}
        </p>
        {report.notes.map((n) => (
          <p key={n} className="mt-1 rounded-md border border-warning bg-warning-soft p-2 text-xs text-warning">
            {n}
          </p>
        ))}
      </header>
      {report.sections.length === 0 && <p className="text-xs text-fg-subtle">This report has no sections yet.</p>}
      {report.sections.map((s) => (
        <section key={s.id} aria-label={s.heading} className="flex flex-col gap-1.5 border-t border-line pt-2">
          <h4 className="text-sm font-semibold text-fg">{s.heading}</h4>
          {s.type === 'text' && <p className="text-xs whitespace-pre-wrap text-fg">{s.body || '(empty)'}</p>}
          {s.type === 'result' && <ResultBlock s={s} />}
          {s.type === 'results_table' && <ComparisonBlock s={s} />}
          {s.type === 'methodology' && <MethodologyBlock s={s} />}
        </section>
      ))}
    </article>
  );
}
