import type { Finding, InternalFinding } from '@/api/types';
import { Badge, Table, type BadgeTone, type Column } from '@/components/ui';

import { locationText } from './reviewModel';
import { StatusBadge } from './shared';

function clip(text: string, n = 140): string {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text;
}

const EXTERNAL_COLUMNS: ReadonlyArray<Column<Finding>> = [
  { key: 'id', header: 'Finding', render: (f) => <span className="font-mono text-xs">{f.finding_id}</span> },
  { key: 'status', header: 'Status', render: (f) => <StatusBadge status={f.current_status} /> },
  { key: 'severity', header: 'Severity', render: (f) => f.severity ?? '—' },
  { key: 'category', header: 'Category', render: (f) => f.category ?? '—' },
  { key: 'provider', header: 'Reviewer', render: (f) => f.reviewer_provider ?? '—' },
  { key: 'round', header: 'Round', render: (f) => f.round, align: 'right' },
  { key: 'claim', header: 'Claim (reviewer wording)', render: (f) => <span className="block max-w-md text-xs break-words text-fg-muted">{clip(f.claim)}</span> },
];

export function ExternalFindingsTable({ findings, selectedKey, onSelect }: { findings: readonly Finding[]; selectedKey: string | null; onSelect: (f: Finding) => void }) {
  return <Table caption="External reviewer findings" columns={EXTERNAL_COLUMNS} rows={findings} rowKey={(f) => f.id} onRowClick={onSelect} selectedKey={selectedKey} />;
}

const CLASS_TONES: Record<string, BadgeTone> = { confirmed: 'danger', potential_problem: 'warning', heuristic: 'neutral' };
const CLASS_LABELS: Record<string, string> = { confirmed: 'Confirmed problem', potential_problem: 'Potential problem', heuristic: 'Heuristic' };

export function FindingClassBadge({ cls }: { cls: string }) {
  return <Badge tone={CLASS_TONES[cls] ?? 'neutral'}>{CLASS_LABELS[cls] ?? cls}</Badge>;
}

const INTERNAL_COLUMNS: ReadonlyArray<Column<InternalFinding>> = [
  { key: 'id', header: 'Finding', render: (f) => <span className="font-mono text-xs">{f.finding_id}</span> },
  { key: 'class', header: 'Class', render: (f) => <FindingClassBadge cls={f.finding_class} /> },
  { key: 'engine', header: 'Engine', render: (f) => f.engine },
  { key: 'severity', header: 'Severity', render: (f) => f.severity },
  { key: 'category', header: 'Category', render: (f) => f.category },
  { key: 'location', header: 'Location', render: (f) => <span className="text-xs">{locationText(f.location)}</span> },
  { key: 'claim', header: 'Claim', render: (f) => <span className="block max-w-md text-xs break-words text-fg-muted">{clip(f.claim)}</span> },
];

export function InternalFindingsTable({ findings }: { findings: readonly InternalFinding[] }) {
  return <Table caption="WorkForge internal findings" columns={INTERNAL_COLUMNS} rows={findings} rowKey={(f) => `${f.source_id ?? ''}:${f.finding_id}`} />;
}
