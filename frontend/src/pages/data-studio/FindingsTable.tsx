import { useMemo, useState } from 'react';

import type { QualityFinding, Severity } from '@/api/types';
import { Badge, EmptyState, Select, Table, type Column } from '@/components/ui';

import { CLASS_META, SEVERITIES, SEVERITY_TONE, humanize, sortFindings } from './qualityModel';

export function SeverityBadge({ severity }: { severity: string }) {
  const tone = SEVERITY_TONE[severity as Severity] ?? 'neutral';
  return <Badge tone={tone}>{severity}</Badge>;
}

/**
 * Findings sorted by severity. The method text is always visible: every claim
 * is shown next to how it was computed.
 */
export function FindingsTable({ findings, caption = 'Data quality findings' }: { findings: readonly QualityFinding[]; caption?: string }) {
  const [severity, setSeverity] = useState<'all' | Severity>('all');
  const rows = useMemo(() => sortFindings(findings).filter((f) => severity === 'all' || f.severity === severity), [findings, severity]);

  if (findings.length === 0) return <EmptyState compact title="No findings" description="No check produced a finding with the thresholds used." />;

  const columns: ReadonlyArray<Column<QualityFinding>> = [
    { key: 'category', header: 'Category', render: (f) => <span className="whitespace-nowrap text-fg">{humanize(f.category)}</span> },
    { key: 'severity', header: 'Severity', render: (f) => <SeverityBadge severity={f.severity} /> },
    {
      key: 'class',
      header: 'Class',
      render: (f) => {
        const m = CLASS_META[f.finding_class];
        return (
          <span title={m.description} data-testid="finding-class">
            <Badge tone={m.tone}>{m.label}</Badge>
          </span>
        );
      },
    },
    {
      key: 'columns',
      header: 'Columns',
      render: (f) => (f.columns.length === 0 ? <span className="text-fg-subtle">table</span> : <span className="font-mono text-xs">{f.columns.join(', ')}</span>),
    },
    { key: 'claim', header: 'Claim', render: (f) => <span className="text-fg">{f.claim}</span>, className: 'min-w-[16rem]' },
    {
      key: 'method',
      header: 'Method',
      render: (f) => (
        <span className="text-xs text-fg-muted" data-testid="finding-method">
          {f.method}
        </span>
      ),
      className: 'min-w-[16rem]',
    },
  ];

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-44">
          <Select
            label="Severity"
            value={severity}
            onChange={setSeverity}
            options={[{ value: 'all', label: `All (${findings.length})` }, ...SEVERITIES.map((s) => ({ value: s, label: s }))]}
          />
        </div>
        <p className="pb-1.5 text-xs text-fg-muted">
          <strong>confirmed</strong> = exact fact · <strong>potential problem</strong> = needs judgement · <strong>heuristic</strong> = not proof of an
          error.
        </p>
      </div>
      <Table columns={columns} rows={rows} rowKey={(f) => f.finding_id} caption={caption} />
    </div>
  );
}
