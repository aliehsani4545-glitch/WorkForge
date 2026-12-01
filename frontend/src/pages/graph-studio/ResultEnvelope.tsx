import type { AnalysisResult, Severity } from '@/api/resultsTypes';
import { Badge, type BadgeTone } from '@/components/ui';

import { formatValue } from './graphModel';

const SEV: Record<Severity, BadgeTone> = { critical: 'danger', high: 'danger', medium: 'warning', low: 'info', info: 'neutral' };

/** Status, metrics and findings of one stored result (results index envelope). */
export function ResultEnvelope({ result, compact }: { result: AnalysisResult; compact?: boolean }) {
  const metrics = result.metrics.filter((m) => !m.group);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-semibold">{result.title}</span>
        <Badge tone={result.status === 'completed' ? 'success' : result.status === 'partial' ? 'warning' : 'danger'}>{result.status.replace('_', ' ')}</Badge>
        <span className="font-mono text-fg-subtle">{result.id}</span>
      </div>
      {result.status_explanation && <p className="text-xs text-warning">{result.status_explanation}</p>}
      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-label="Metrics">
        {metrics.slice(0, compact ? 8 : 24).map((m) => (
          <div key={m.key} className="flex gap-1" data-testid={`metric-${m.key}`} title={m.note ?? m.key}>
            <dt className="text-fg-muted">{m.label}:</dt>
            <dd className="font-mono">{formatValue(m.value)}</dd>
            {m.basis === 'estimated' && <Badge tone="warning">estimate</Badge>}
          </div>
        ))}
      </dl>
      {result.findings.length > 0 && (
        <ul className="flex flex-col gap-1" aria-label="Findings">
          {result.findings.slice(0, compact ? 5 : 50).map((f) => (
            <li key={f.id} className="flex items-start gap-2 text-xs" data-testid="graph-finding">
              <Badge tone={SEV[f.severity]}>{f.severity}</Badge>
              <Badge>{f.finding_class}</Badge>
              <span className="min-w-0 break-words">{f.statement}</span>
            </li>
          ))}
          {result.findings.length > (compact ? 5 : 50) && <li className="text-xs text-fg-subtle">{result.findings.length - (compact ? 5 : 50)} more findings stored.</li>}
        </ul>
      )}
    </div>
  );
}
