import { ShieldAlert } from 'lucide-react';
import { useState } from 'react';

import { useBackendApi } from '@/api/backendStatus';
import { riskRegisterApi } from '@/api/riskRegisterApi';
import type { RiskBasis, RiskEntry, RiskSeverity, RiskSource } from '@/api/riskRegisterTypes';
import { QueryView } from '@/components/QueryView';
import { Badge, EmptyState, Select, Table, type BadgeTone, type Column } from '@/components/ui';

const SEVERITY_TONE: Record<RiskSeverity, BadgeTone> = {
  critical: 'danger', high: 'danger', medium: 'warning', low: 'info', info: 'neutral',
};
const BASIS_TONE: Record<RiskBasis, BadgeTone> = { confirmed: 'accent', potential: 'warning', information: 'neutral' };
export const SOURCE_LABEL: Record<RiskSource, string> = {
  workbook_structure: 'Workbook structure',
  data_quality: 'Data quality',
  scheduling: 'Scheduling',
  review: 'Review',
  analysis_results: 'Analysis results',
};

type SevFilter = 'all' | RiskSeverity;
type SrcFilter = 'all' | RiskSource;

const COLUMNS: ReadonlyArray<Column<RiskEntry>> = [
  { key: 'sev', header: 'Severity', render: (e) => <Badge tone={SEVERITY_TONE[e.severity]}>{e.severity}</Badge> },
  { key: 'basis', header: 'Basis', render: (e) => <Badge tone={BASIS_TONE[e.basis]}>{e.basis}</Badge> },
  { key: 'source', header: 'Source', render: (e) => <span className="text-xs whitespace-nowrap">{SOURCE_LABEL[e.source]}</span> },
  {
    key: 'title',
    header: 'Risk',
    render: (e) => (
      <div className="flex flex-col gap-1 text-xs">
        <span>{e.title}</span>
        {e.consequence && <span className="text-fg-muted">Consequence: {e.consequence}</span>}
        {e.evidence.length > 0 && <span className="text-fg-subtle">Evidence: {e.evidence.slice(0, 3).join('; ')}</span>}
        {e.affected.length > 0 && <span className="font-mono text-[11px] text-fg-subtle">{e.affected.slice(0, 6).join(', ')}</span>}
        {e.next_step && <span className="text-fg-muted">Suggested check: {e.next_step}</span>}
      </div>
    ),
  },
];

/**
 * The project's risk register: risks every module already found, with the source's own severity and basis,
 * evidence, and coverage of what was never analysed. Read-only; no probabilities are shown because none exist.
 */
export function RiskRegisterPanel({ projectId }: { projectId: string }) {
  const [severity, setSeverity] = useState<SevFilter>('all');
  const [source, setSource] = useState<SrcFilter>('all');
  const state = useBackendApi(
    () => riskRegisterApi.get(projectId, {
      minSeverity: severity === 'all' ? undefined : severity,
      source: source === 'all' ? undefined : source,
    }),
    [projectId, severity, source],
  );

  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">
        Collected from the latest stored analyses. Severity and basis are each module&apos;s own; &quot;confirmed&quot; means the
        module established it, &quot;potential&quot; that it is a risk or an unverified claim. No likelihoods are estimated.
      </p>
      <div className="flex flex-wrap gap-3">
        <Select<SevFilter>
          label="Minimum severity"
          value={severity}
          onChange={setSeverity}
          options={[{ value: 'all', label: 'All' }, ...(['critical', 'high', 'medium', 'low'] as const).map((s) => ({ value: s, label: s }))]}
        />
        <Select<SrcFilter>
          label="Source"
          value={source}
          onChange={setSource}
          options={[{ value: 'all', label: 'All sources' }, ...(Object.keys(SOURCE_LABEL) as RiskSource[]).map((s) => ({ value: s, label: SOURCE_LABEL[s] }))]}
        />
      </div>
      <QueryView state={state} resource="risk register" compact>
        {(reg) => (
          <div className="flex flex-col gap-3">
            {reg.entries.length === 0 ? (
              <EmptyState compact icon={ShieldAlert} title="No risks recorded"
                description="Nothing was found by the analyses that ran. Check the coverage below: inputs that were never analysed are not covered." />
            ) : (
              <Table caption="Project risk register" columns={COLUMNS} rows={reg.entries} rowKey={(e) => e.key} />
            )}
            <section aria-label="Coverage" className="flex flex-col gap-1 text-xs">
              <h3 className="font-medium text-fg-muted">Coverage</h3>
              <ul className="flex flex-col gap-1">
                {reg.coverage.map((c) => (
                  <li key={c.source}>
                    <span className="font-medium">{SOURCE_LABEL[c.source]}</span>: {c.analysed} analysed
                    {c.not_analysed.length > 0 && <span className="text-warning"> · not analysed: {c.not_analysed.join(', ')}</span>}
                    {c.note && <span className="text-fg-subtle"> · {c.note}</span>}
                  </li>
                ))}
              </ul>
            </section>
          </div>
        )}
      </QueryView>
    </div>
  );
}
